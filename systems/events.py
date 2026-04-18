"""Events - Dynamic event generation and context injection system.

Fabricates life events and daily activities for the character,
introduces them into conversation context, and can trigger
proactive messages based on time and state.

Features:
- Life event generation: Creates fictional daily activities and events
- Context injection: Adds event descriptions to conversation context
- Time-aware triggering: Events vary by time of day
- State-based events: Events can be influenced by relationship value and mood
- Proactive event messaging: Can trigger event-driven messages
"""

from __future__ import annotations

import json
import os
import time
import random
import logging
import typing
from datetime import datetime, timedelta

from cells.generator import Generator

if typing.TYPE_CHECKING:
    from organs.memories import Memory
    from cells.cards import Cards

logger = logging.getLogger("Waifu.events")

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# Time period definitions
TIME_PERIODS = {
    "early_morning": {"range": (5, 8), "cn": "清晨", "activities": [
        "刚起床", "在洗漱", "准备早餐", "晨练", "看日出",
    ]},
    "morning": {"range": (8, 12), "cn": "上午", "activities": [
        "在学习", "在工作", "在看书", "在做家务", "出门逛街",
        "在咖啡店", "在整理房间",
    ]},
    "noon": {"range": (12, 14), "cn": "中午", "activities": [
        "在吃午饭", "午休", "和朋友聊天", "在看手机",
        "点了外卖", "自己做饭",
    ]},
    "afternoon": {"range": (14, 18), "cn": "下午", "activities": [
        "在午睡后醒来", "在看电影", "在散步", "在喝下午茶",
        "在画画", "在听音乐", "在逛公园",
    ]},
    "evening": {"range": (18, 21), "cn": "傍晚", "activities": [
        "在做晚饭", "在吃晚餐", "在看夕阳", "在运动",
        "在追剧", "在玩游戏",
    ]},
    "night": {"range": (21, 24), "cn": "夜晚", "activities": [
        "在看书", "准备睡觉", "在追剧", "在听音乐放松",
        "在写日记", "在思考人生", "在看星星",
    ]},
    "late_night": {"range": (0, 5), "cn": "深夜", "activities": [
        "失眠了", "在熬夜", "睡不着在发呆", "在刷手机",
        "在听雨声", "醒来喝水",
    ]},
}

# Special event templates (low probability, higher interest)
SPECIAL_EVENTS = [
    {"type": "discovery", "template": "今天{character}发现了一件有趣的事：{detail}"},
    {"type": "memory", "template": "刚才{character}突然想起了{detail}"},
    {"type": "mood", "template": "{character}现在{detail}"},
    {"type": "wish", "template": "{character}忽然很想{detail}"},
    {"type": "dream", "template": "昨晚{character}做了一个梦，{detail}"},
    {"type": "thought", "template": "{character}刚才在想{detail}"},
    {"type": "encounter", "template": "{character}刚刚{detail}"},
]


class EventRecord:
    """Record of a generated event."""

    def __init__(self, event_type: str, content: str, timestamp: float = 0.0):
        self.event_type = event_type
        self.content = content
        self.timestamp = timestamp or time.time()
        self.used = False

    def to_dict(self) -> dict:
        return {
            "event_type": self.event_type,
            "content": self.content,
            "timestamp": self.timestamp,
            "used": self.used,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "EventRecord":
        record = cls(
            event_type=data.get("event_type", ""),
            content=data.get("content", ""),
            timestamp=data.get("timestamp", time.time()),
        )
        record.used = data.get("used", False)
        return record


class EventManager:
    """Generates and manages life events for the character.

    Creates fictional daily activities and life events to make the character
    feel more alive and engaged. Events can be injected into conversation
    context to provide natural talking points.
    """

    def __init__(self, plugin_ref, launcher_id: str):
        self._plugin_ref = plugin_ref
        self._generator = Generator(plugin_ref)
        self._launcher_id = launcher_id
        self._enabled = True
        self._event_probability = 0.3  # Probability of triggering an event check
        self._special_event_probability = 0.15  # Probability of a special event
        self._min_event_interval = 1800  # Minimum seconds between events (30 min)
        self._last_event_time: float = 0.0
        self._recent_events: list[EventRecord] = []
        self._event_file = os.path.join(
            _PLUGIN_DIR, f"data/events_{launcher_id}.json"
        )
        self._display_events = False
        self._custom_activities: list[str] = []
        self._load_events()

    def _load_events(self):
        """Load persisted event records from file."""
        try:
            if os.path.exists(self._event_file):
                with open(self._event_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._last_event_time = data.get("last_event_time", 0.0)
                    self._recent_events = [
                        EventRecord.from_dict(e) for e in data.get("events", [])
                    ]
                    logger.info(f"Loaded {len(self._recent_events)} events for {self._launcher_id}")
        except Exception as e:
            logger.warning(f"Failed to load events: {e}")

    def _save_events(self):
        """Persist event records to file."""
        try:
            os.makedirs(os.path.dirname(self._event_file), exist_ok=True)
            with open(self._event_file, "w", encoding="utf-8") as f:
                json.dump({
                    "last_event_time": self._last_event_time,
                    "events": [e.to_dict() for e in self._recent_events[-20:]],
                }, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save events: {e}")

    async def load_config(self, enabled: bool = True, display_events: bool = False,
                          event_probability: float = 0.3, special_event_probability: float = 0.15,
                          min_event_interval: int = 1800):
        """Load configuration for event system."""
        self._enabled = enabled
        self._display_events = display_events
        self._event_probability = event_probability
        self._special_event_probability = special_event_probability
        self._min_event_interval = min_event_interval
        await self._generator._initialize_model_config()

    def should_trigger_event(self) -> bool:
        """Determine whether an event should be triggered based on probability and timing."""
        if not self._enabled:
            return False

        now = time.time()
        if now - self._last_event_time < self._min_event_interval:
            return False

        return random.random() < self._event_probability

    def _get_current_time_period(self) -> tuple[str, dict]:
        """Get the current time period and its metadata."""
        hour = datetime.now().hour
        for period_name, period_data in TIME_PERIODS.items():
            start, end = period_data["range"]
            if start <= hour < end:
                return period_name, period_data
        return "late_night", TIME_PERIODS["late_night"]

    def _generate_simple_event(self, character_name: str) -> EventRecord:
        """Generate a simple time-based activity event without LLM."""
        _, period_data = self._get_current_time_period()
        activities = period_data["activities"] + self._custom_activities
        activity = random.choice(activities)

        content = f"{character_name}{activity}"
        return EventRecord(event_type="activity", content=content)

    async def generate_event(self, memory: "Memory", cards: "Cards") -> str:
        """Generate a life event for the character.

        Uses a mix of simple template-based events and LLM-generated
        richer events to create natural-feeling life moments.

        Args:
            memory: Current memory context
            cards: Character card for personality reference

        Returns:
            Event description string, or empty string if no event triggered.
        """
        if not self._enabled or not self.should_trigger_event():
            return ""

        character_name = memory.assistant_name
        is_special = random.random() < self._special_event_probability

        if is_special:
            event = await self._generate_special_event(memory, cards, character_name)
        else:
            event = self._generate_simple_event(character_name)

        self._last_event_time = time.time()
        self._recent_events.append(event)
        self._save_events()

        logger.info(f"Generated event for {self._launcher_id}: {event.content}")
        return event.content

    async def _generate_special_event(self, memory: "Memory", cards: "Cards",
                                      character_name: str) -> EventRecord:
        """Generate a special (LLM-enriched) event."""
        _, period_data = self._get_current_time_period()
        time_cn = period_data["cn"]

        profile = memory.to_custom_names(cards.get_profile())
        background = memory.to_custom_names(cards.get_background())

        # Pick a random template type
        template_info = random.choice(SPECIAL_EVENTS)
        event_type = template_info["type"]

        # Get recent conversation context for relevance
        recent_str = ""
        if memory.short_term_memory:
            conversations = memory.short_term_memory[-3:]
            _, recent_str = memory.get_conversations_str_for_person(conversations)

        prompt = (
            f"You are generating a brief life event for a character named {character_name}.\n"
            f"Character profile: {profile}\n"
            f"Character background: {background}\n"
            f"Current time period: {time_cn}\n"
        )
        if recent_str:
            prompt += f"Recent conversation: \"{recent_str}\"\n"

        prompt += (
            f"\nGenerate a brief, natural event detail (in Chinese, max 30 characters) "
            f"that fits the event type: \"{event_type}\". "
            f"The detail should feel natural and create an interesting talking point. "
            f"It should be consistent with {character_name}'s personality. "
            f"Return ONLY the detail text, no other formatting or explanation."
        )

        try:
            detail = await self._generator.return_string(prompt)
            detail = detail.strip().strip('"').strip("'")
            content = template_info["template"].format(
                character=character_name,
                detail=detail,
            )
            return EventRecord(event_type=event_type, content=content)
        except Exception as e:
            logger.warning(f"Failed to generate special event, falling back to simple: {e}")
            return self._generate_simple_event(character_name)

    def get_event_context(self) -> str:
        """Get recent event context for prompt injection.

        Returns a string describing recent events that can be added
        to the conversation context.
        """
        if not self._enabled:
            return ""

        # Get unused recent events
        unused_events = [e for e in self._recent_events if not e.used]
        if not unused_events:
            return ""

        # Only include events from the last few hours
        cutoff_time = time.time() - 3600 * 6  # 6 hours
        relevant_events = [e for e in unused_events if e.timestamp > cutoff_time]
        if not relevant_events:
            return ""

        # Mark events as used
        for event in relevant_events:
            event.used = True
        self._save_events()

        event_descriptions = [e.content for e in relevant_events[-3:]]
        context = "[Recent Events] " + "。".join(event_descriptions) + "。"
        return context

    def get_event_for_proactive(self, character_name: str) -> str:
        """Generate an event specifically for proactive messaging.

        Creates a light, conversational event that can serve as
        a conversation starter for proactive messages.

        Returns:
            A natural event description suitable for starting a conversation.
        """
        if not self._enabled:
            return ""

        _, period_data = self._get_current_time_period()
        activity = random.choice(period_data["activities"])
        time_cn = period_data["cn"]

        starters = [
            f"{time_cn}了，{character_name}{activity}，突然想起你了。",
            f"{character_name}正在{activity[1:] if activity.startswith('在') else activity}呢，你在干嘛呀？",
            f"{time_cn}好啊，{character_name}{activity}。你呢？",
            f"嘿，{character_name}刚才{activity}，想跟你分享一下。",
        ]

        return random.choice(starters)

    def get_display_event(self) -> str:
        """Get event string for display if display is enabled."""
        if not self._display_events or not self._enabled:
            return ""
        # Only show the latest event
        if self._recent_events:
            last_event = self._recent_events[-1]
            if not last_event.used:
                return f"【事件：{last_event.content}】"
        return ""

    def get_daily_summary(self) -> str:
        """Get a summary of today's events."""
        if not self._enabled or not self._recent_events:
            return ""

        today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        today_events = [e for e in self._recent_events if e.timestamp > today_start]

        if not today_events:
            return ""

        summary_parts = [e.content for e in today_events[-5:]]
        return "今天发生的事：" + "。".join(summary_parts) + "。"

    def clear_events(self):
        """Clear all event records."""
        self._recent_events = []
        self._last_event_time = 0.0
        self._save_events()

    def set_jail_break(self, type: str, user_name: str):
        """Set jail break mode for the underlying generator."""
        self._generator.set_jail_break(type, user_name)
