"""ProactiveGreeter - Proactive greeting via inactivity detection.

Periodically checks user activity and sends greetings when inactive.
Uses plugin_ref.send_message() for platform-agnostic message delivery.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import traceback
import typing
import os
import logging
import random

from cells.generator import Generator
from cells.config import ConfigManager
from organs.memories import Memory
from langbot_plugin.api.entities.builtin.platform.message import MessageChain, Plain

logger = logging.getLogger("Waifu.proactive")

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ProactiveGreeter:

    def __init__(self, plugin_ref, launcher_id: str):
        self._plugin_ref = plugin_ref
        self._generator = Generator(plugin_ref)

        self._main_task: typing.Optional[asyncio.Task] = None
        self._memory = None
        self._cards = None
        self._launcher_id = launcher_id
        self._proactive_target_user_id = "off"
        self._proactive_target_type = "person"
        self._proactive_greeting_enabled: bool = False
        self._proactive_greeting_probability: int = 0
        self._proactive_min_inactive_hours = 3.0
        self._proactive_max_inactive_hours = 4.0
        self._proactive_do_not_disturb_start = "23:00"
        self._proactive_do_not_disturb_end = "8:00"
        self._loop_time = 1800
        self._bot_uuid = None

    async def load_config(self, memory: Memory, summary_mode: bool = False):
        waifu_config = ConfigManager(
            os.path.join(_PLUGIN_DIR, "data/config/waifu"),
            os.path.join(_PLUGIN_DIR, "static_data/templates/waifu"),
            self._launcher_id,
        )
        await waifu_config.load_config(completion=True)
        self._memory = memory
        self._proactive_target_user_id = waifu_config.data.get("proactive_target_user_id", "off")
        self._proactive_greeting_enabled = waifu_config.data.get("proactive_greeting_enabled", False)
        self._proactive_greeting_probability = waifu_config.data.get("proactive_greeting_probability", 0)
        self._proactive_min_inactive_hours = waifu_config.data.get("proactive_min_inactive_hours", 3.0)
        self._proactive_max_inactive_hours = waifu_config.data.get("proactive_max_inactive_hours", 4.0)
        if self._proactive_max_inactive_hours < self._proactive_min_inactive_hours:
            self._proactive_max_inactive_hours = self._proactive_min_inactive_hours
        self._proactive_do_not_disturb_start = waifu_config.data.get("proactive_do_not_disturb_start", "23:00")
        self._proactive_do_not_disturb_end = waifu_config.data.get("proactive_do_not_disturb_end", "08:00")
        self._loop_time = waifu_config.data.get("loop_time", 1800)

        # Apply WebUI plugin_config overrides (covers all proactive settings)
        try:
            plugin_config = self._plugin_ref.get_config()
            self._proactive_target_type = plugin_config.get("proactive_target_type", self._proactive_target_type)
            target_id_from_config = plugin_config.get("proactive_target_id", "")
            if target_id_from_config:
                self._proactive_target_user_id = target_id_from_config
            _overrides = [
                ("proactive_greeting_enabled",       "_proactive_greeting_enabled"),
                ("proactive_greeting_probability",   "_proactive_greeting_probability"),
                ("proactive_min_inactive_hours",     "_proactive_min_inactive_hours"),
                ("proactive_do_not_disturb_start",   "_proactive_do_not_disturb_start"),
                ("proactive_do_not_disturb_end",     "_proactive_do_not_disturb_end"),
                ("loop_time",                        "_loop_time"),
            ]
            for cfg_key, attr in _overrides:
                v = plugin_config.get(cfg_key)
                if v is not None:
                    setattr(self, attr, v)
        except Exception:
            pass

        if (
            self._proactive_greeting_enabled
            and summary_mode
            and self._proactive_target_user_id != "off"
            and self._proactive_target_user_id != ""
        ):
            logger.info("ProactiveGreeter: config loaded, starting proactive greeting")
            # Get first available bot UUID for sending messages
            try:
                bots = await self._plugin_ref.get_bots()
                logger.info(f"ProactiveGreeter: get_bots() returned: {bots}")
                if bots:
                    bot = bots[0]
                    self._bot_uuid = bot["uuid"] if isinstance(bot, dict) else str(bot)
                    logger.info(f"ProactiveGreeter: using bot {self._bot_uuid}")
                    asyncio.create_task(self.activate())
                else:
                    logger.warning("ProactiveGreeter: no bots available for proactive messaging")
            except Exception as e:
                logger.error(f"ProactiveGreeter: failed to get bots: {e}")
        else:
            logger.info("ProactiveGreeter: config loaded, conditions not met for activation")

    async def activate(self):
        if self._main_task and not self._main_task.done():
            logger.info("ProactiveGreeter: activate() called but main task already running")
            return
        self._main_task = asyncio.create_task(self.start_loop())
        if hasattr(self._main_task, "set_name"):
            self._main_task.set_name(
                f"start_loop_for_{self._proactive_target_user_id if self._proactive_target_user_id else 'unknown_target'}"
            )
        logger.info(f"start_loop task created: {self._main_task.get_name() if hasattr(self._main_task, 'get_name') else self._main_task}")

    async def start_loop(self):
        await asyncio.sleep(60)
        logger.info("Waited 60s cold start")
        try:
            logger.info(f"start to loop for {self._proactive_target_user_id}")
            await self._proactive_loop()
        except Exception as e:
            logger.error(f"CRITICAL_ERROR in start_loop: {type(e)} - {str(e)}")
            traceback.print_exc()

    async def _proactive_loop(self):
        logger.info("Proactive loop started.")
        initial_loop_delay = 30

        await self._generator._initialize_model_config()
        logger.info(f"model ready: {self._generator.model_ready}")

        try:
            await asyncio.sleep(initial_loop_delay)
        except asyncio.CancelledError:
            logger.info("cancelled during initial delay.")
            return

        while True:
            try:
                logger.info(f"probability:{self._proactive_greeting_probability}")
                if random.randint(1, 100) <= self._proactive_greeting_probability:
                    await self._check_user_inactivity()
            except asyncio.CancelledError:
                logger.info("Proactive loop cancelled during check/greet.")
                break
            except Exception as e_loop:
                logger.error(f"ERROR in proactive greeting loop: {e_loop}")
                traceback.print_exc()

            logger.info(f"Check finished. Sleeping for {self._loop_time} seconds...")
            try:
                await asyncio.sleep(self._loop_time)
            except asyncio.CancelledError:
                logger.info("Proactive greeting loop cancelled during sleep.")
                break

    async def _check_user_inactivity(self):
        current_time = datetime.datetime.now()
        last_message_time = self._memory.get_lastest_time(self._memory.short_term_memory)
        if not last_message_time:
            logger.error("Could not extract last message time for user")
            return
        time_difference = current_time - last_message_time
        inactive_minutes = time_difference.total_seconds()
        inactive_minutes_float = float(inactive_minutes) / 60
        inactivity_threshold_minutes = self._proactive_min_inactive_hours
        inactivity_threshold_minutes_float = float(inactivity_threshold_minutes) * 60
        logger.info(f"time_difference are {inactive_minutes_float}")
        logger.info(f"inactivity minutes are {inactivity_threshold_minutes_float}")

        if inactive_minutes_float > inactivity_threshold_minutes_float:
            current_time_hm_only = current_time.time()
            time_format = "%H:%M"
            dnd_start_time_obj = datetime.datetime.strptime(self._proactive_do_not_disturb_start, time_format).time()
            dnd_end_time_obj = datetime.datetime.strptime(self._proactive_do_not_disturb_end, time_format).time()

            is_currently_do_not_disturb = False
            logger.info(
                f"Check: Current time: {current_time_hm_only.strftime(time_format)}, "
                f"Period: {self._proactive_do_not_disturb_start} - {self._proactive_do_not_disturb_end}"
            )
            if dnd_start_time_obj > dnd_end_time_obj:  # overnight
                if current_time_hm_only >= dnd_start_time_obj or current_time_hm_only < dnd_end_time_obj:
                    is_currently_do_not_disturb = True
            else:
                if dnd_start_time_obj <= current_time_hm_only < dnd_end_time_obj:
                    is_currently_do_not_disturb = True
            if is_currently_do_not_disturb:
                logger.info("Do not disturb time")
            else:
                logger.info("bot will send message!")
                asyncio.create_task(self.proactive_send())

    async def proactive_send(self):
        try:
            if self._bot_uuid:
                message_to_send_str = await self.proactive_greeting()
                logger.info(f"wait to send to {self._proactive_target_user_id}")
                # Use plugin SDK to send message (platform-agnostic)
                await self._plugin_ref.send_message(
                    bot_uuid=self._bot_uuid,
                    target_type=self._proactive_target_type,
                    target_id=str(self._proactive_target_user_id),
                    message_chain=MessageChain([Plain(text=str(message_to_send_str))]),
                )
            else:
                logger.error("ERROR: No bot UUID available for proactive send.")
        except Exception as e:
            logger.error(f"ERROR during proactive send: {e}")
            traceback.print_exc()
        logger.info("proactive_send() task completed.")

    async def proactive_greeting(self):
        loop = asyncio.get_running_loop()
        folder_path = os.path.join(_PLUGIN_DIR, "data")
        filename = f"card_summary_{self._launcher_id}_{self._proactive_target_user_id}.txt"
        full_path = os.path.join(folder_path, filename)
        summary_text, tags_list = self._get_tag_summary()
        if summary_text is None:
            summary_text = ""
        card_summary_text = ""
        file_exists = await loop.run_in_executor(None, os.path.exists, full_path)
        if file_exists:
            card_summary_text = await loop.run_in_executor(
                None,
                self.read_text_from_file_sync,
                full_path,
            )
        else:
            if self._cards:
                raw_prompt = self._cards.generate_system_prompt()
                full_card_prompt_text = self._memory.to_custom_names(raw_prompt)
                system_prompt_for_summarizing_card = (
                    "请阅读这张角色卡，并从中提取出最能代表该角色核心性格、行为方式关键要点。"
                    "总结应非常简短精炼\n"
                    "请直接输出大概一句话的文本摘要\n"
                )
                if self._generator and self._generator.model_ready:
                    try:
                        card_summary_text = await self._generator.return_chat(
                            request=full_card_prompt_text,
                            system_prompt=system_prompt_for_summarizing_card,
                            speakers=[],
                        )
                        await loop.run_in_executor(
                            None,
                            self.write_text_to_file_sync,
                            full_path,
                            card_summary_text,
                        )
                    except Exception as e:
                        logger.error(f"ERROR during LLM call for card summary: {e}")
                else:
                    logger.error("ERROR: Generator or its model is not ready for card summary call.")

        conversations = self._memory.get_normalize_short_term_memory()
        conversation = conversations[-5:]
        formatted_history_lines = []
        for msg_obj in conversation:
            content_text = str(msg_obj.content).strip()
            formatted_history_lines.append(f"\n{content_text}")
        recent_dialogue_str = ""
        if formatted_history_lines:
            recent_dialogue_str = "\n".join(formatted_history_lines)

        summary_snippet = summary_text[:150] + "..." if len(summary_text) > 150 else summary_text
        system_prompt_with_ltm = (
            f"你的角色设定是这样的:'{card_summary_text}'\n"
            f"我们最近的对话中，有一个总结大致是这样的：'{summary_snippet}'\n"
            f"作为参考，以下是我们最近的一些对话内容：[对话开始\n{recent_dialogue_str}\n对话结束]\n\n"
            f"请你基于这些信息，自然地对他发起一个主动的问候或对话。"
            f"请直接说出非常简短的问候内容，大约一句话，简短精炼，不要带上你的名字作为前缀。"
        )
        user_request_for_greeting = " "
        response = await self._generator.return_chat(
            request=user_request_for_greeting,
            system_prompt=system_prompt_with_ltm,
        )
        await self._memory.save_memory(role="assistant", content=response)
        return response

    def _get_tag_summary(self):
        try:
            fixed_file_path = os.path.join(_PLUGIN_DIR, f"data/memories_{self._proactive_target_user_id}.json")
            with open(fixed_file_path, "r", encoding="utf-8") as file:
                data = json.load(file)
            if "long_term" in data and isinstance(data["long_term"], list) and data["long_term"]:
                latest_entry = data["long_term"][-1]
                if isinstance(latest_entry, dict) and "summary" in latest_entry and "tags" in latest_entry:
                    summary_text = latest_entry["summary"]
                    tags_list = latest_entry["tags"]
                    processed_summary = summary_text
                    status_tracking_marker = "状态追踪："
                    important_affairs_marker = "重要事务："
                    status_tracking_start_index = summary_text.find(status_tracking_marker)
                    if status_tracking_start_index != -1:
                        narrative_part = summary_text[:status_tracking_start_index].strip()
                        important_affairs_start_index = summary_text.find(
                            important_affairs_marker, status_tracking_start_index
                        )
                        if important_affairs_start_index != -1:
                            important_affairs_content = summary_text[
                                important_affairs_start_index + len(important_affairs_marker) :
                            ].strip()
                            lines = [line.strip() for line in important_affairs_content.split("\n") if line.strip()]
                            important_affairs_part_extracted = "\n我们之前提到的一些重要事情有：" + "\n    ".join(lines[:3])
                            processed_summary = f"{narrative_part}{important_affairs_part_extracted}"
                        else:
                            processed_summary = narrative_part
                    else:
                        logger.error("'状态追踪：' marker not found. Using summary as is.")
                    return processed_summary, tags_list
                else:
                    logger.error("ERROR: Latest LTM entry has unexpected format or missing 'summary'/'tags'.")
                    return None, None
            else:
                logger.error("ERROR: No 'long_term' list found in the JSON data, or it is empty.")
                return None, None
        except FileNotFoundError:
            logger.error(f"ERROR: File not found at path: {fixed_file_path}")
            return None, None
        except json.JSONDecodeError as e:
            logger.error(f"ERROR: Could not decode JSON from file. Error: {e}")
            return None, None
        except Exception as e:
            logger.error(f"ERROR: An unexpected error occurred: {e}")
            traceback.print_exc()
            return None, None

    def write_text_to_file_sync(self, file_path, content):
        folder = os.path.dirname(file_path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(file_path, mode="w", encoding="utf-8") as f:
            f.write(content)

    def read_text_from_file_sync(self, file_path):
        try:
            with open(file_path, mode="r", encoding="utf-8") as f:
                content = f.read()
            return content
        except FileNotFoundError:
            logger.error(f"Error: File not found at {file_path}")
            return None
        except Exception as e:
            logger.error(f"Error reading file {file_path}: {e}")
            return None

    async def stop_main_task(self):
        if self._main_task and not self._main_task.done():
            task_name = self._main_task.get_name() if hasattr(self._main_task, "get_name") else "ProactiveGreeterTask"
            logger.info(f"ProactiveGreeter: stopping main task ({task_name})...")
            self._main_task.cancel()
            try:
                await self._main_task
            except asyncio.CancelledError:
                logger.info(f"ProactiveGreeter: main task ({task_name}) cancelled successfully.")
            except Exception as e:
                logger.error(f"ProactiveGreeter: unexpected error while cancelling ({task_name}): {e}", exc_info=True)
            finally:
                self._main_task = None
        elif self._main_task and self._main_task.done():
            task_name = self._main_task.get_name() if hasattr(self._main_task, "get_name") else "ProactiveGreeterTask"
            logger.info(f"ProactiveGreeter: main task ({task_name}) already done.")
            self._main_task = None
        else:
            logger.info("ProactiveGreeter: no running main task to stop.")
