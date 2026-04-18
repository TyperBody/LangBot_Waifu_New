"""Emotions - Emotion sensing and adaptive response system.

Analyzes the current conversation context to identify emotional states,
maintains a persistent emotion model, and provides emotional context
for prompt injection so the AI can respond with appropriate tone and empathy.

Features:
- Emotion recognition: Identifies user's emotional state (happy, sad, angry, etc.)
- Emotion tracking: Maintains current emotional state over time with decay
- Adaptive response: Provides guidance for AI to adjust tone and content
- Emotional expression: Enables AI to express comfort, sympathy, joy, etc.
"""

from __future__ import annotations

import json
import os
import time
import logging
import typing
from enum import Enum

from cells.generator import Generator

if typing.TYPE_CHECKING:
    from organs.memories import Memory
    from cells.cards import Cards

logger = logging.getLogger("Waifu.emotions")

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class EmotionType(str, Enum):
    """Supported emotion categories."""
    JOY = "joy"
    SADNESS = "sadness"
    ANGER = "anger"
    FEAR = "fear"
    SURPRISE = "surprise"
    DISGUST = "disgust"
    TRUST = "trust"
    ANTICIPATION = "anticipation"
    NEUTRAL = "neutral"
    LOVE = "love"
    ANXIETY = "anxiety"
    LONELINESS = "loneliness"


# Emotion response strategies
EMOTION_RESPONSE_MAP: dict[str, dict[str, str]] = {
    EmotionType.JOY: {
        "tone": "cheerful and warm",
        "strategy": "Share in the joy, be enthusiastic and supportive.",
        "cn_hint": "用户心情愉快，回复应欢快、温暖，分享喜悦。",
    },
    EmotionType.SADNESS: {
        "tone": "gentle and empathetic",
        "strategy": "Show empathy, offer comfort, listen actively.",
        "cn_hint": "用户感到悲伤，回复应温柔、富有同理心，给予安慰和倾听。",
    },
    EmotionType.ANGER: {
        "tone": "calm and understanding",
        "strategy": "Stay calm, acknowledge feelings, avoid confrontation.",
        "cn_hint": "用户感到愤怒，回复应冷静、理解，避免对抗，承认对方的感受。",
    },
    EmotionType.FEAR: {
        "tone": "reassuring and protective",
        "strategy": "Provide reassurance, be supportive and calming.",
        "cn_hint": "用户感到恐惧或不安，回复应安抚、给予安全感和支持。",
    },
    EmotionType.SURPRISE: {
        "tone": "curious and engaged",
        "strategy": "Show interest, ask follow-up questions.",
        "cn_hint": "用户感到惊讶，回复应表现出好奇和关注，追问细节。",
    },
    EmotionType.DISGUST: {
        "tone": "understanding and validating",
        "strategy": "Validate feelings, offer perspective when appropriate.",
        "cn_hint": "用户感到厌恶，回复应理解并认可对方感受，适时提供不同视角。",
    },
    EmotionType.TRUST: {
        "tone": "warm and open",
        "strategy": "Reciprocate trust, be genuine and reliable.",
        "cn_hint": "用户表达信任，回复应温暖、真诚，给予可靠感。",
    },
    EmotionType.ANTICIPATION: {
        "tone": "excited and supportive",
        "strategy": "Share anticipation, encourage positive outlook.",
        "cn_hint": "用户充满期待，回复应兴奋、支持，鼓励积极期望。",
    },
    EmotionType.NEUTRAL: {
        "tone": "natural and conversational",
        "strategy": "Maintain normal conversational tone.",
        "cn_hint": "用户情绪平稳，保持自然的对话语气。",
    },
    EmotionType.LOVE: {
        "tone": "warm, affectionate and caring",
        "strategy": "Respond with warmth, show care and appreciation.",
        "cn_hint": "用户表达爱意或深情，回复应温暖、关切、富有爱意。",
    },
    EmotionType.ANXIETY: {
        "tone": "soothing and steady",
        "strategy": "Provide stability, help ground the conversation, be patient.",
        "cn_hint": "用户感到焦虑，回复应沉稳、安抚，帮助稳定情绪，保持耐心。",
    },
    EmotionType.LONELINESS: {
        "tone": "warm and present",
        "strategy": "Show presence, engage warmly, make them feel heard.",
        "cn_hint": "用户感到孤独，回复应温暖、让对方感受到陪伴和被关注。",
    },
}

# Decay rate: how quickly emotions return to neutral over time (per minute)
EMOTION_DECAY_RATE = 0.02


class EmotionState:
    """Represents the current emotional state with intensity and history."""

    def __init__(self):
        self.primary_emotion: str = EmotionType.NEUTRAL
        self.intensity: float = 0.0  # 0.0 (calm) to 1.0 (intense)
        self.secondary_emotion: str | None = None
        self.secondary_intensity: float = 0.0
        self.last_update_time: float = time.time()
        self.emotion_history: list[dict] = []  # Recent emotion transitions
        self.consecutive_same_emotion: int = 0

    def to_dict(self) -> dict:
        return {
            "primary_emotion": self.primary_emotion,
            "intensity": round(self.intensity, 2),
            "secondary_emotion": self.secondary_emotion,
            "secondary_intensity": round(self.secondary_intensity, 2),
            "last_update_time": self.last_update_time,
            "emotion_history": self.emotion_history[-10:],  # Keep last 10
            "consecutive_same_emotion": self.consecutive_same_emotion,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "EmotionState":
        state = cls()
        state.primary_emotion = data.get("primary_emotion", EmotionType.NEUTRAL)
        state.intensity = data.get("intensity", 0.0)
        state.secondary_emotion = data.get("secondary_emotion")
        state.secondary_intensity = data.get("secondary_intensity", 0.0)
        state.last_update_time = data.get("last_update_time", time.time())
        state.emotion_history = data.get("emotion_history", [])
        state.consecutive_same_emotion = data.get("consecutive_same_emotion", 0)
        return state


class EmotionSensor:
    """Analyzes conversation context to sense and track emotional states.

    Uses LLM to analyze the emotional tone of recent conversations,
    maintains a persistent emotion model that decays over time,
    and provides emotional context for prompt injection.
    """

    def __init__(self, plugin_ref, launcher_id: str):
        self._plugin_ref = plugin_ref
        self._generator = Generator(plugin_ref)
        self._launcher_id = launcher_id
        self._state = EmotionState()
        self._emotion_file = os.path.join(
            _PLUGIN_DIR, f"data/emotion_{launcher_id}.json"
        )
        self._enabled = True
        self._display_emotion = False
        self._load_state()

    def _load_state(self):
        """Load persisted emotion state from file."""
        try:
            if os.path.exists(self._emotion_file):
                with open(self._emotion_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._state = EmotionState.from_dict(data)
                    logger.info(f"Loaded emotion state for {self._launcher_id}: {self._state.primary_emotion}")
        except Exception as e:
            logger.warning(f"Failed to load emotion state: {e}")
            self._state = EmotionState()

    def _save_state(self):
        """Persist emotion state to file."""
        try:
            os.makedirs(os.path.dirname(self._emotion_file), exist_ok=True)
            with open(self._emotion_file, "w", encoding="utf-8") as f:
                json.dump(self._state.to_dict(), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save emotion state: {e}")

    def _apply_decay(self):
        """Apply time-based decay to emotion intensity."""
        now = time.time()
        elapsed_minutes = (now - self._state.last_update_time) / 60.0
        if elapsed_minutes > 0:
            decay = elapsed_minutes * EMOTION_DECAY_RATE
            self._state.intensity = max(0.0, self._state.intensity - decay)
            self._state.secondary_intensity = max(0.0, self._state.secondary_intensity - decay)
            if self._state.intensity <= 0.05:
                self._state.primary_emotion = EmotionType.NEUTRAL
                self._state.intensity = 0.0
            if self._state.secondary_intensity <= 0.05:
                self._state.secondary_emotion = None
                self._state.secondary_intensity = 0.0

    async def load_config(self, enabled: bool = True, display_emotion: bool = False):
        """Load configuration for emotion sensing."""
        self._enabled = enabled
        self._display_emotion = display_emotion
        await self._generator._initialize_model_config()

    async def analyze_emotion(self, memory: "Memory") -> str:
        """Analyze the emotional state of the current conversation.

        Uses the LLM to analyze recent messages and determine
        the user's emotional state.

        Returns:
            A string describing the detected emotion for display purposes.
        """
        if not self._enabled:
            return ""

        self._apply_decay()

        conversations = memory.short_term_memory[-6:]
        if not conversations:
            return ""

        _, conversations_str = memory.get_conversations_str_for_person(conversations)
        last_content = memory.get_last_content(conversations)
        last_speaker = memory.get_last_speaker(conversations)

        emotion_list = [e.value for e in EmotionType]
        prompt = (
            f"Analyze the emotional state in this conversation context. "
            f"Focus on {last_speaker}'s latest message: \"{last_content}\"\n"
            f"Full conversation context: \"{conversations_str}\"\n\n"
            f"Available emotions: {emotion_list}\n\n"
            f"Return a JSON object with these fields:\n"
            f"- \"primary\": the main emotion (must be from the list)\n"
            f"- \"intensity\": float 0.0-1.0 (how strong the emotion is)\n"
            f"- \"secondary\": optional secondary emotion (from the list or null)\n"
            f"- \"secondary_intensity\": float 0.0-1.0 (or 0 if no secondary)\n"
            f"- \"reason\": brief reason for this assessment (in Chinese, max 30 chars)\n\n"
            f"Return ONLY the JSON object, no other text."
        )

        try:
            response = await self._generator.return_json(prompt)
            result = self._parse_emotion_result(response)
            if result:
                self._update_state(result)
                reason = result.get("reason", "")
                emotion_str = self._format_emotion_display()
                if reason:
                    emotion_str += f" ({reason})"
                logger.info(f"Emotion analysis for {self._launcher_id}: {emotion_str}")
                return emotion_str
        except Exception as e:
            logger.error(f"Emotion analysis failed: {e}")

        return ""

    def _parse_emotion_result(self, response: str) -> dict | None:
        """Parse the LLM's emotion analysis result."""
        try:
            # Try to extract JSON from the response
            response = response.strip()
            if response.startswith("```"):
                lines = response.split("\n")
                response = "\n".join(lines[1:-1])

            data = json.loads(response)
            primary = data.get("primary", EmotionType.NEUTRAL)
            valid_emotions = [e.value for e in EmotionType]
            if primary not in valid_emotions:
                primary = EmotionType.NEUTRAL

            intensity = float(data.get("intensity", 0.5))
            intensity = max(0.0, min(1.0, intensity))

            secondary = data.get("secondary")
            if secondary and secondary not in valid_emotions:
                secondary = None

            secondary_intensity = float(data.get("secondary_intensity", 0.0))
            secondary_intensity = max(0.0, min(1.0, secondary_intensity))

            return {
                "primary": primary,
                "intensity": intensity,
                "secondary": secondary,
                "secondary_intensity": secondary_intensity,
                "reason": data.get("reason", ""),
            }
        except (json.JSONDecodeError, ValueError, TypeError) as e:
            logger.warning(f"Failed to parse emotion result: {e}, response: {response[:100]}")
            return None

    def _update_state(self, result: dict):
        """Update the internal emotion state based on analysis result."""
        old_primary = self._state.primary_emotion
        new_primary = result["primary"]

        # Track consecutive same emotion
        if new_primary == old_primary:
            self._state.consecutive_same_emotion += 1
        else:
            self._state.consecutive_same_emotion = 0

        # Record in history
        self._state.emotion_history.append({
            "emotion": new_primary,
            "intensity": result["intensity"],
            "time": time.time(),
            "from": old_primary,
        })
        # Keep history manageable
        if len(self._state.emotion_history) > 20:
            self._state.emotion_history = self._state.emotion_history[-20:]

        # Blend with existing state for smoother transitions
        if new_primary == old_primary:
            # Same emotion: average the intensity, slightly biased towards new
            self._state.intensity = self._state.intensity * 0.3 + result["intensity"] * 0.7
        else:
            # Different emotion: transition
            self._state.intensity = result["intensity"]

        self._state.primary_emotion = new_primary
        self._state.secondary_emotion = result.get("secondary")
        self._state.secondary_intensity = result.get("secondary_intensity", 0.0)
        self._state.last_update_time = time.time()

        self._save_state()

    def _format_emotion_display(self) -> str:
        """Format the current emotion for display."""
        emotion_names_cn = {
            EmotionType.JOY: "喜悦",
            EmotionType.SADNESS: "悲伤",
            EmotionType.ANGER: "愤怒",
            EmotionType.FEAR: "恐惧",
            EmotionType.SURPRISE: "惊讶",
            EmotionType.DISGUST: "厌恶",
            EmotionType.TRUST: "信任",
            EmotionType.ANTICIPATION: "期待",
            EmotionType.NEUTRAL: "平静",
            EmotionType.LOVE: "爱意",
            EmotionType.ANXIETY: "焦虑",
            EmotionType.LONELINESS: "孤独",
        }
        intensity_desc = ""
        if self._state.intensity >= 0.8:
            intensity_desc = "强烈"
        elif self._state.intensity >= 0.5:
            intensity_desc = "明显"
        elif self._state.intensity >= 0.3:
            intensity_desc = "轻微"
        else:
            intensity_desc = "微弱"

        primary_cn = emotion_names_cn.get(self._state.primary_emotion, self._state.primary_emotion)
        result = f"【情绪：{intensity_desc}{primary_cn}】"

        if self._state.secondary_emotion and self._state.secondary_intensity > 0.2:
            secondary_cn = emotion_names_cn.get(self._state.secondary_emotion, self._state.secondary_emotion)
            result += f"（伴随{secondary_cn}）"

        return result

    def get_emotion_context(self) -> str:
        """Get emotional context string to inject into the system prompt.

        Returns a Chinese description of the current emotional state
        and how the AI should adapt its responses.
        """
        if not self._enabled:
            return ""

        self._apply_decay()

        if self._state.primary_emotion == EmotionType.NEUTRAL and self._state.intensity < 0.1:
            return ""

        emotion_info = EMOTION_RESPONSE_MAP.get(
            self._state.primary_emotion,
            EMOTION_RESPONSE_MAP[EmotionType.NEUTRAL],
        )

        context_parts = []
        context_parts.append(
            f"[Emotional Context] The user currently shows signs of "
            f"{self._state.primary_emotion} (intensity: {self._state.intensity:.1f}/1.0). "
            f"{emotion_info['cn_hint']}"
        )

        if self._state.secondary_emotion and self._state.secondary_intensity > 0.2:
            secondary_info = EMOTION_RESPONSE_MAP.get(
                self._state.secondary_emotion,
                EMOTION_RESPONSE_MAP[EmotionType.NEUTRAL],
            )
            context_parts.append(
                f"Secondary emotion: {self._state.secondary_emotion} "
                f"(intensity: {self._state.secondary_intensity:.1f}). "
                f"{secondary_info['cn_hint']}"
            )

        if self._state.consecutive_same_emotion >= 3:
            context_parts.append(
                f"Note: The user has been in a {self._state.primary_emotion} state "
                f"for {self._state.consecutive_same_emotion} consecutive messages. "
                f"Consider acknowledging this ongoing emotional state."
            )

        return " ".join(context_parts)

    def get_emotion_response_hint(self) -> str:
        """Get a brief hint for response tone adjustment.

        Returns a short string that can be appended to the user prompt
        to guide the AI's response tone.
        """
        if not self._enabled:
            return ""

        self._apply_decay()

        if self._state.primary_emotion == EmotionType.NEUTRAL and self._state.intensity < 0.1:
            return ""

        emotion_info = EMOTION_RESPONSE_MAP.get(
            self._state.primary_emotion,
            EMOTION_RESPONSE_MAP[EmotionType.NEUTRAL],
        )

        return (
            f"注意感知并回应对方的情绪状态。当前对方情绪倾向为{self._state.primary_emotion}，"
            f"回复语气应{emotion_info['cn_hint']}。"
        )

    def get_display_emotion(self) -> str:
        """Get emotion display string if display is enabled."""
        if not self._display_emotion or not self._enabled:
            return ""
        return self._format_emotion_display()

    def get_current_emotion(self) -> str:
        """Get the current primary emotion type."""
        return self._state.primary_emotion

    def get_current_intensity(self) -> float:
        """Get the current emotion intensity."""
        return self._state.intensity

    def reset(self):
        """Reset emotion state to neutral."""
        self._state = EmotionState()
        self._save_state()

    def set_jail_break(self, type: str, user_name: str):
        """Set jail break mode for the underlying generator."""
        self._generator.set_jail_break(type, user_name)
