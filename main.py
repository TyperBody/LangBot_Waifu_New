"""Waifu - Advanced AI companion plugin for LangBot.

Provides multi-level memory, character cards, narration, value game,
proactive greetings, and persona simulation.

Ported from AstrBot plugin by ElvisChenML.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import typing

from langbot_plugin.api.definition.plugin import BasePlugin

logger = logging.getLogger("Waifu")

_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))


class WaifuCache:
    """Per-session cache holding all Waifu subsystems for one launcher."""

    def __init__(self, plugin_ref, launcher_id: str, launcher_type: str):
        from organs.memories import Memory
        from systems.value_game import ValueGame
        from systems.narrator import Narrator
        from systems.emotions import EmotionSensor
        from systems.events import EventManager
        from systems.searching import SearchDecider
        from cells.cards import Cards
        from organs.thoughts import Thoughts
        from organs.proactive import ProactiveGreeter

        self.launcher_id = launcher_id
        self.launcher_type = launcher_type
        self.memory = Memory(plugin_ref, launcher_id, launcher_type)
        self.value_game = ValueGame(plugin_ref)
        self.cards = Cards()
        self.narrator = Narrator(plugin_ref, launcher_id)
        self.thoughts = Thoughts(plugin_ref)
        self.proactive = ProactiveGreeter(plugin_ref, launcher_id)
        self.emotions = EmotionSensor(plugin_ref, launcher_id)
        self.events = EventManager(plugin_ref, launcher_id)
        self.search = SearchDecider(plugin_ref, launcher_id)
        self.conversation_analysis_flag = True
        self.thinking_mode_flag = True
        self.story_mode_flag = True
        self.display_thinking = True
        self.display_value = True
        self.response_rate = 0.7
        self.narrate_intervals = []
        self.launcher_timer_tasks = None
        self.unreplied_count = 0
        self.continued_rate = 0.2
        self.continued_count = 0
        self.continued_max_count = 2
        self.summarization_mode = True
        self.personate_mode = True
        self.jail_break_mode = "off"
        self.response_timers_flag = False
        self.bracket_rate = []
        self.group_response_delay = 3
        self.person_response_delay = 0
        self.personate_delay = 0
        self.group_message_chain = None
        self.blacklist = []
        self.ignore_prefix = []
        self.langbot_group_rule = False
        self.emotion_mode = True
        self.display_emotion = False
        self.event_mode = True
        self.display_events = False
        self.search_mode = False
        self.display_search = False
        # Reply target cache (populated before ctx expires)
        self._reply_bot_uuid: str = ""
        self._reply_target_type: str = "person"
        self._reply_target_id: str = ""
        self._reply_ctx = None  # EventContext fallback for WebSocket test


class WaifuPlugin(BasePlugin):
    """Main Waifu plugin class."""

    def __init__(self):
        super().__init__()
        self._ensure_required_files_exist()
        self.waifu_cache: typing.Dict[str, WaifuCache] = {}
        self.generator_model_ready = False

    async def initialize(self) -> None:
        from cells.generator import Generator

        self._generator = Generator(self)
        logger.info("WaifuPlugin: Initializing Generator model config...")
        try:
            await self._generator._initialize_model_config()
            if self._generator.model_ready:
                self.generator_model_ready = True
                logger.info(f"WaifuPlugin: Generator model ready, uuid={self._generator._selected_model_uuid}")
        except Exception as e:
            logger.error(f"WaifuPlugin: Error during Generator model initialization: {e}")

    def __del__(self):
        for config in self.waifu_cache.values():
            if config.launcher_timer_tasks:
                config.launcher_timer_tasks.cancel()

    async def load_config(self, launcher_id: str, launcher_type: str):
        """Load or reload configuration for a specific launcher session."""
        from cells.config import ConfigManager

        self.waifu_cache[launcher_id] = WaifuCache(self, launcher_id, launcher_type)
        cache = self.waifu_cache[launcher_id]

        config_mgr = ConfigManager(
            os.path.join(_PLUGIN_DIR, "data/config/waifu"),
            os.path.join(_PLUGIN_DIR, "static_data/templates/waifu"),
            launcher_id,
        )
        await config_mgr.load_config(completion=True)

        # Apply plugin-level config overrides from manifest
        try:
            plugin_config = self.get_config()
        except Exception:
            plugin_config = {}

        # WebUI 导入：若 character_yaml 字段有内容，直接写入 data/cards/webui_import.yaml
        character_yaml = plugin_config.get("character_yaml", "").strip()
        if character_yaml:
            import yaml as _yaml
            try:
                _yaml.safe_load(character_yaml)  # 验证 YAML 格式
                webui_card_path = os.path.join(_PLUGIN_DIR, "data/cards/webui_import.yaml")
                os.makedirs(os.path.dirname(webui_card_path), exist_ok=True)
                with open(webui_card_path, "w", encoding="utf-8") as _f:
                    _f.write(character_yaml)
                character = "webui_import"
                logger.info("WaifuPlugin: Using WebUI-imported character card.")
            except Exception as _e:
                logger.error(f"WaifuPlugin: Invalid character_yaml YAML content: {_e}")
                character = plugin_config.get("character", config_mgr.data.get("character", "default"))
                if character == "default":
                    character = f"default_{launcher_type}"
                else:
                    character = character.replace(".yaml", "")
        else:
            character = plugin_config.get("character", config_mgr.data.get("character", "default"))
            if character == "default":
                character = f"default_{launcher_type}"
            else:
                character = character.replace(".yaml", "")

        # ---- Helpers: plugin_config overrides config_mgr, with list-type string parsing ----
        def _cfg(key, default=None):
            return plugin_config.get(key, config_mgr.data.get(key, default))

        def _cfg_str_list(key, default=None):
            """plugin_config provides comma-separated string; config file provides a list."""
            if default is None:
                default = []
            pv = plugin_config.get(key, "")
            if pv and isinstance(pv, str) and pv.strip():
                return [v.strip() for v in pv.split(",") if v.strip()]
            cv = config_mgr.data.get(key, default)
            if isinstance(cv, list):
                return cv
            if isinstance(cv, str) and cv.strip():
                return [v.strip() for v in cv.split(",") if v.strip()]
            return default

        def _cfg_int_list(key, default=None):
            if default is None:
                default = []
            pv = plugin_config.get(key, "")
            if pv and isinstance(pv, str) and pv.strip():
                result = []
                for v in pv.split(","):
                    v = v.strip()
                    if v:
                        try:
                            result.append(int(v))
                        except ValueError:
                            pass
                return result
            cv = config_mgr.data.get(key, default)
            return cv if isinstance(cv, list) else default

        def _cfg_float_list(key, default=None):
            if default is None:
                default = []
            pv = plugin_config.get(key, "")
            if pv and isinstance(pv, str) and pv.strip():
                result = []
                for v in pv.split(","):
                    v = v.strip()
                    if v:
                        try:
                            result.append(float(v))
                        except ValueError:
                            pass
                return result
            cv = config_mgr.data.get(key, default)
            return cv if isinstance(cv, list) else default

        cache.narrate_intervals = _cfg_int_list("intervals")
        cache.story_mode_flag = _cfg("story_mode", False)
        cache.thinking_mode_flag = _cfg("thinking_mode", False)
        cache.conversation_analysis_flag = _cfg("conversation_analysis", True)
        cache.display_thinking = _cfg("display_thinking", False)
        cache.display_value = _cfg("display_value", False)
        cache.response_rate = _cfg("response_rate", 1.0)
        cache.summarization_mode = _cfg("summarization_mode", False)
        cache.personate_mode = _cfg("personate_mode", True)
        cache.jail_break_mode = _cfg("jail_break_mode", "off")
        cache.bracket_rate = _cfg_float_list("bracket_rate", [0.1, 0.1])
        cache.group_response_delay = _cfg("group_response_delay", 0)
        cache.person_response_delay = _cfg("person_response_delay", 5)
        cache.personate_delay = _cfg("personate_delay", 0)
        cache.continued_rate = _cfg("continued_rate", 0.0)
        cache.continued_max_count = _cfg("continued_max_count", 2)
        cache.blacklist = _cfg_str_list("blacklist")
        cache.langbot_group_rule = _cfg("langbot_group_rule", False)
        cache.ignore_prefix = _cfg_str_list("ignore_prefix", ["/", "!", "！"])

        # Feature flags
        cache.emotion_mode = _cfg("emotion_mode", True)
        cache.display_emotion = _cfg("display_emotion", False)
        cache.event_mode = _cfg("event_mode", True)
        cache.display_events = _cfg("display_events", False)
        cache.search_mode = _cfg("search_mode", False)
        cache.display_search = _cfg("display_search", False)

        await cache.memory.load_config(character, launcher_id, launcher_type)
        await cache.value_game.load_config(character, launcher_id, launcher_type)
        await cache.cards.load_config(character, launcher_type)
        await cache.narrator.load_config()
        await cache.thoughts.load_config()
        await cache.proactive.load_config(cache.memory, cache.summarization_mode)

        # Initialize new systems
        await cache.emotions.load_config(
            enabled=cache.emotion_mode,
            display_emotion=cache.display_emotion,
        )
        await cache.events.load_config(
            enabled=cache.event_mode,
            display_events=cache.display_events,
            event_probability=_cfg("event_probability", 0.3),
            special_event_probability=_cfg("special_event_probability", 0.15),
            min_event_interval=_cfg("min_event_interval", 1800),
        )
        await cache.search.load_config(
            enabled=cache.search_mode,
            search_api=_cfg("search_api", "duckduckgo"),
            api_key=plugin_config.get("search_api_key", ""),
            max_results=_cfg("search_max_results", 3),
            min_search_interval=_cfg("search_min_interval", 60),
            display_search=cache.display_search,
        )

        self._set_jail_break(cache, "off")
        if cache.jail_break_mode in ["before", "after", "end", "all"]:
            self._set_jail_break(cache, cache.jail_break_mode)

    def _set_jail_break(self, cache: WaifuCache, type: str):
        self._generator.set_jail_break(type, cache.memory.user_name)
        cache.memory.set_jail_break(type, cache.memory.user_name)
        cache.value_game.set_jail_break(type, cache.memory.user_name)
        cache.narrator.set_jail_break(type, cache.memory.user_name)
        cache.thoughts.set_jail_break(type, cache.memory.user_name)
        cache.emotions.set_jail_break(type, cache.memory.user_name)
        cache.events.set_jail_break(type, cache.memory.user_name)
        cache.search.set_jail_break(type, cache.memory.user_name)

    def _ensure_required_files_exist(self):
        directories = [
            os.path.join(_PLUGIN_DIR, "data/cards"),
            os.path.join(_PLUGIN_DIR, "data/config"),
            os.path.join(_PLUGIN_DIR, "data"),
        ]
        for directory in directories:
            if not os.path.exists(directory):
                os.makedirs(directory, exist_ok=True)
                logger.info(f"Directory created: {directory}")

        files = ["jail_break_before.txt", "jail_break_after.txt", "jail_break_end.txt"]
        for file in files:
            file_path = os.path.join(_PLUGIN_DIR, f"data/config/{file}")
            template_path = os.path.join(_PLUGIN_DIR, f"static_data/templates/{file}")
            if not os.path.exists(file_path) and os.path.exists(template_path):
                shutil.copyfile(template_path, file_path)

        # 内置默认人设：将 static_data/templates 下的默认角色卡复制到 data/cards/
        for card_name in ["default_person.yaml", "default_group.yaml"]:
            card_dst = os.path.join(_PLUGIN_DIR, "data/cards", card_name)
            card_src = os.path.join(_PLUGIN_DIR, "static_data/templates", card_name)
            if not os.path.exists(card_dst) and os.path.exists(card_src):
                shutil.copyfile(card_src, card_dst)
                logger.info(f"Default character card created: {card_dst}")

    def stop_timer(self, launcher_id: str) -> str:
        if launcher_id in self.waifu_cache and self.waifu_cache[launcher_id].launcher_timer_tasks:
            self.waifu_cache[launcher_id].launcher_timer_tasks.cancel()
            self.waifu_cache[launcher_id].launcher_timer_tasks = None
            return "计时器已停止。"
        else:
            return "没有正在运行的计时器。"
