"""ValueGame - Relationship value tracking with sentiment analysis.

Tracks conversation sentiment and adjusts relationship value accordingly.
"""

from __future__ import annotations

import json
import os
import re
import logging

from cells.text_analyzer import TextAnalyzer
from cells.config import ConfigManager
from cells.generator import Generator
from organs.memories import Memory

logger = logging.getLogger("Waifu.value_game")

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ValueGame:

    def __init__(self, plugin_ref):
        self._plugin_ref = plugin_ref
        self._generator = Generator(plugin_ref)
        self._text_analyzer = TextAnalyzer()
        self._value = 0
        self._manner_descriptions = []
        self._max_manner_change = 10
        self._value_change = None
        self._config = None
        self._status_file = ""
        self._has_preset = True

    async def load_config(self, character: str, launcher_id: str, launcher_type: str):
        if character == "off":
            self._has_preset = False
            return
        self._has_preset = True

        self._status_file = os.path.join(_PLUGIN_DIR, f"data/{character}_{launcher_id}.json")

        character_config_path = os.path.join(_PLUGIN_DIR, f"data/cards/{character}")
        self._config = ConfigManager(
            character_config_path,
            os.path.join(_PLUGIN_DIR, f"static_data/templates/default_{launcher_type}"),
        )
        await self._config.load_config(completion=False)

        try:
            with open(self._status_file, "r") as file:
                data = json.load(file)
                self._value = data.get("value", 0)
        except FileNotFoundError:
            self._value = 0

        self._manner_descriptions = self._config.data.get("value_descriptions", [])
        self._max_manner_change = self._config.data.get("max_manner_change", 10)

    async def determine_manner_change(self, memory: Memory, continued_count: int):
        if not self._has_preset:
            return
        last_speaker = memory.get_last_speaker(memory.short_term_memory)
        if last_speaker != memory.user_name:
            self._value_change = None
            return
        count = continued_count + 1
        conversations = memory.short_term_memory[-count:]
        last_content = memory.get_last_content(conversations)

        sentiment_result = await self._text_analyzer.sentiment(text=last_content)
        positive_emotions = sentiment_result.get("positive_num", 0)
        negative_emotions = sentiment_result.get("negative_num", 0)

        sentiment_score = (positive_emotions - negative_emotions) / (positive_emotions + negative_emotions + 1)
        if sentiment_score == 0:
            sentiment_score = 0.1
        logger.info(f"sentiment result: {sentiment_score} {sentiment_result}")

        change_amount = int(sentiment_score * self._max_manner_change)

        self.change_manner_value(change_amount)
        self._value_change = change_amount

    def get_manner_value_str(self) -> str:
        value_change = self._value_change
        if value_change is None:
            return ""
        value_change_str = ""
        if value_change > 0:
            value_change_str = f"+{value_change}"
        elif value_change < 0:
            value_change_str = f"{value_change}"
        content = f"【💕值：{self._value}】"
        if value_change_str:
            content += f"（{value_change_str}）"
        return content

    def get_value(self) -> int:
        return self._value

    def get_manner_description(self) -> str:
        last_description = ""
        for desc in self._manner_descriptions:
            last_description = self._list_to_prompt_str(desc["description"])
            if self._value <= desc["max"]:
                return last_description
        return last_description

    def _ensure_punctuation(self, text: str) -> str:
        punctuation = r"[。.，,？?；;]"
        if not re.search(punctuation + r"$", text):
            return text + "。"
        return text

    def _list_to_prompt_str(self, content: list | str, prefix: str = "") -> str:
        if isinstance(content, list):
            return "".join([prefix + self._ensure_punctuation(item) for item in content])
        else:
            return self._ensure_punctuation(content)

    def change_manner_value(self, amount: int):
        self._value = max(0, min(10000, self._value + amount))
        self._save_value_to_status_file()

    def _save_value_to_status_file(self):
        os.makedirs(os.path.dirname(self._status_file), exist_ok=True)
        with open(self._status_file, "w") as file:
            json.dump({"value": self._value}, file)

    def reset_value(self):
        self._value = 0

    def set_jail_break(self, type: str, user_name: str):
        self._generator.set_jail_break(type, user_name)
