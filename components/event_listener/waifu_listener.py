"""Waifu EventListener - Handles incoming messages and generates AI persona replies.

Listens to PersonMessageReceived, GroupMessageReceived and GroupNormalMessageReceived.
Manages message saving, reply generation, narration, and persona simulation.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import random
import re
import typing

from langbot_plugin.api.definition.components.common.event_listener import EventListener
from langbot_plugin.api.entities.context import EventContext
from langbot_plugin.api.entities import events
from langbot_plugin.api.entities.builtin.platform.message import MessageChain, Plain, Image, At
from langbot_plugin.api.entities.builtin.provider import message as llm_entities

logger = logging.getLogger("Waifu.listener")


class WaifuEventListener(EventListener):

    async def initialize(self) -> None:
        """Register event handlers."""

        @self.handler(events.PersonMessageReceived)
        async def on_person_message(ctx: EventContext):
            await self._handle_person_message(ctx)

        @self.handler(events.GroupMessageReceived)
        async def on_group_message(ctx: EventContext):
            await self._handle_group_message(ctx)

        @self.handler(events.GroupNormalMessageReceived)
        async def on_group_normal_message(ctx: EventContext):
            await self._handle_group_normal_message(ctx)

    # ==================== Person Message ====================

    async def _handle_person_message(self, ctx: EventContext):
        launcher_id = str(ctx.event.launcher_id)
        launcher_type = "person"

        # Ensure config is loaded
        plugin = self.plugin
        if launcher_id not in plugin.waifu_cache:
            await plugin.load_config(launcher_id, launcher_type)

        waifu_data = plugin.waifu_cache.get(launcher_id)
        if not waifu_data:
            return

        text_message = str(ctx.event.message_chain)

        # Check blacklist
        sender_id = str(ctx.event.sender_id)
        if sender_id in waifu_data.blacklist:
            logger.info(f"Blocked blacklisted sender {sender_id}: {text_message}")
            return

        # Check ignore prefix (includes command prefixes like ! / that belong to other plugins)
        if any(text_message.startswith(prefix) for prefix in waifu_data.ignore_prefix):
            return

        # Handle commands internally
        await self._cache_reply_target(ctx, launcher_id)
        need_reply, need_save = await self._handle_command(ctx, launcher_id, text_message)
        if need_reply:
            ctx.prevent_default()  # prevent LangBot default pipeline
            asyncio.create_task(self._handle_narration(ctx, launcher_id))  # background timer, no ctx needed
            # await (not create_task) keeps ctx alive for ctx.reply() throughout the reply flow.
            # asyncio.sleep inside yields control without blocking the event loop.
            await self._request_person_reply(ctx, launcher_id, need_save)

    # ==================== Group Message ====================

    async def _handle_group_message(self, ctx: EventContext):
        launcher_id = str(ctx.event.launcher_id)
        launcher_type = "group"

        plugin = self.plugin
        if launcher_id not in plugin.waifu_cache:
            await plugin.load_config(launcher_id, launcher_type)

        waifu_data = plugin.waifu_cache.get(launcher_id)
        if not waifu_data:
            return

        # Only process if not using langbot group rules
        if waifu_data.langbot_group_rule:
            return

        await self._process_group_message(ctx, launcher_id, waifu_data)

    async def _handle_group_normal_message(self, ctx: EventContext):
        launcher_id = str(ctx.event.launcher_id)
        launcher_type = "group"

        plugin = self.plugin
        if launcher_id not in plugin.waifu_cache:
            await plugin.load_config(launcher_id, launcher_type)

        waifu_data = plugin.waifu_cache.get(launcher_id)
        if not waifu_data:
            return

        # Only process if using langbot group rules
        if not waifu_data.langbot_group_rule:
            return

        await self._process_group_message(ctx, launcher_id, waifu_data)

    async def _process_group_message(self, ctx: EventContext, launcher_id: str, waifu_data):
        text_message = str(ctx.event.message_chain)
        sender_id = str(ctx.event.sender_id)

        # Check blacklist
        if sender_id in waifu_data.blacklist:
            logger.info(f"Blocked blacklisted sender {sender_id}: {text_message}")
            return

        # Check ignore prefix (includes command prefixes like ! / that belong to other plugins)
        if any(text_message.startswith(prefix) for prefix in waifu_data.ignore_prefix):
            return

        # Backup message chain before processing
        waifu_data.group_message_chain = copy.deepcopy(ctx.event.message_chain)

        await self._cache_reply_target(ctx, launcher_id)
        need_reply, _ = await self._handle_command(ctx, launcher_id, text_message)
        if need_reply:
            ctx.prevent_default()  # prevent LangBot default pipeline
            # await keeps ctx alive for ctx.reply()
            await self._request_group_reply(ctx, launcher_id)

    # ==================== Command Handling ====================

    async def _handle_command(self, ctx: EventContext, launcher_id: str, msg: str) -> typing.Tuple[bool, bool]:
        """Process potential Waifu commands embedded in messages.
        Returns (need_assistant_reply, need_save_memory).
        """
        plugin = self.plugin
        config = plugin.waifu_cache[launcher_id]
        response = ""

        if msg.startswith("请设计"):
            content = msg[3:].strip()
            response = await plugin._generator.return_list(content)
        elif msg.startswith("请选择"):
            content = msg[3:].strip()
            parts = content.split("|")
            if len(parts) == 2:
                question = parts[0].strip()
                options = [opt.strip() for opt in parts[1].split(",")]
                response = await plugin._generator.select_from_list(question, options)
        elif msg.startswith("回答数字"):
            content = msg[4:].strip()
            response = await plugin._generator.return_number(content)
        elif msg.startswith("回答问题"):
            content = msg[4:].strip()
            parts = content.split("|")
            system_prompt = None
            if len(parts) == 2:
                system_prompt = parts[0].strip()
                user_prompt = parts[1].strip()
            else:
                user_prompt = content
            response = await plugin._generator.return_string(user_prompt, system_prompt)
        elif msg == "全部记忆":
            response = config.memory.get_all_memories()
        elif msg == "会话记忆":
            response = config.memory.get_memories_session()
        elif msg == "最近记忆":
            response = config.memory.get_latest_memory()
        elif msg == "最近召回":
            response = config.memory.get_last_recall_memories()
        elif msg == "最近L0召回":
            response = config.memory.get_last_l0_recall_memories()
        elif msg == "最近L1召回":
            response = config.memory.get_last_l1_recall_memories()
        elif msg == "最近L2召回":
            response = config.memory.get_last_l2_recall_memories()
        elif msg == "最近L3召回":
            response = config.memory.get_last_l3_recall_memories()
        elif msg == "最近L4召回":
            response = config.memory.get_last_l4_recall_memories()
        elif msg == "最近L5召回":
            response = config.memory.get_last_l5_recall_memories()
        elif msg == "召回阈值":
            response = config.memory.format_thresholds()
        elif msg == "删除记忆":
            response = plugin.stop_timer(launcher_id)
            config.memory.delete_local_files()
            config.value_game.reset_value()
            response += "记忆已删除。"
        elif msg.startswith("修改数值"):
            value = int(msg[4:].strip())
            config.value_game.change_manner_value(value)
            response = f"数值已改变：{value}"
        elif msg == "态度":
            manner = config.value_game.get_manner_description()
            if manner:
                response = f"💕值：{config.value_game.get_value()}\n态度：{manner}"
            else:
                response = "错误：未正确设定态度值相关配置"
        elif msg == "加载配置":
            await plugin.load_config(launcher_id, config.launcher_type)
            response = "配置已重载"
        elif msg == "停止活动":
            response = plugin.stop_timer(launcher_id)
        elif msg == "开场场景":
            prologue = config.memory.to_custom_names(config.cards.get_prologue())
            # Process as a "控制人物narrator|{prologue}" command
            return await self._handle_command(ctx, launcher_id, f"控制人物narrator|{prologue}")
        elif msg == "旁白":
            await self._narrate(launcher_id)
        elif msg == "继续":
            await self._continue_person_reply(ctx, launcher_id)
        elif msg.startswith("控制人物"):
            content = msg[4:].strip()
            parts = content.split("|")
            if len(parts) == 2:
                role = parts[0].strip()
                if role.lower() == "user":
                    role = config.memory.user_name
                prompt = parts[1].strip()
                if prompt == "继续":
                    user_prompt = await config.thoughts.generate_character_prompt(config.memory, config.cards, role)
                    if user_prompt:
                        prompt = await plugin._generator.return_chat(user_prompt, speakers=[role])
                        response = f"{role}：{prompt}"
                        await config.memory.save_memory(role=role, content=prompt)
                        return True, False
                    else:
                        response = "错误：该命令不支援的该角色"
                else:
                    await config.memory.save_memory(role=role, content=prompt)
                    return True, False
        elif msg.startswith("推进剧情"):
            role = msg[4:].strip()
            if not role:
                role = "user"
            await self._handle_command(ctx, launcher_id, "旁白")
            return await self._handle_command(ctx, launcher_id, f"控制人物{role}|继续")
        elif msg == "撤回":
            response = f"已撤回：\n{await config.memory.remove_last_memory()}"
        elif msg == "列出命令":
            response = self._list_commands()
        else:
            return True, True

        if response:
            await self._reply(launcher_id, str(response), ctx=ctx)
        return False, False

    # ==================== Reply Logic ====================

    async def _request_person_reply(self, ctx: EventContext, launcher_id: str, need_save_memory: bool):
        config = self.plugin.waifu_cache[launcher_id]

        if need_save_memory:
            msg = await self._vision(ctx, launcher_id)
            await config.memory.save_memory(role="user", content=msg)
        config.unreplied_count += 1
        await self._person_reply(ctx, launcher_id)

    async def _person_reply(self, ctx: EventContext, launcher_id: str):
        config = self.plugin.waifu_cache[launcher_id]

        if config.unreplied_count > 0:
            if not config.response_timers_flag:
                if self.plugin.generator_model_ready:
                    config.response_timers_flag = True
                    await self._delayed_person_reply(ctx, launcher_id)

    async def _delayed_person_reply(self, ctx: EventContext, launcher_id: str):
        config = self.plugin.waifu_cache[launcher_id]
        logger.info(f"wait person {launcher_id} for {config.person_response_delay}s")
        await asyncio.sleep(config.person_response_delay)
        logger.info(f"generating person {launcher_id} response")
        try:
            config.unreplied_count = 0
            if config.story_mode_flag:
                manner = config.value_game.get_manner_description()
                if manner:
                    config.cards.set_manner(manner)
            if config.summarization_mode:
                _, unreplied_conversations = config.memory.get_unreplied_msg(config.unreplied_count)
                related_memories = await config.memory.load_memory(unreplied_conversations)
                config.cards.set_memory(related_memories)

            # --- Emotion sensing ---
            if config.emotion_mode:
                try:
                    emotion_str = await config.emotions.analyze_emotion(config.memory)
                    if emotion_str and config.display_emotion:
                        await self._reply(launcher_id, emotion_str, ctx=ctx)
                except Exception as e:
                    logger.warning(f"Emotion analysis skipped (timeout/error): {e}")

            # --- Event generation ---
            if config.event_mode:
                try:
                    event_str = await config.events.generate_event(config.memory, config.cards)
                    if event_str and config.display_events:
                        await self._reply(launcher_id, f"【事件】：{event_str}", ctx=ctx)
                except Exception as e:
                    logger.warning(f"Event generation skipped (timeout/error): {e}")

            # --- Web search ---
            search_context = ""
            if config.search_mode:
                try:
                    search_context = await config.search.search_and_summarize(config.memory)
                    if search_context and config.display_search:
                        await self._reply(launcher_id, f"【搜索】：{search_context}", ctx=ctx)
                except Exception as e:
                    logger.warning(f"Web search skipped (timeout/error): {e}")

            user_prompt = config.memory.get_normalize_short_term_memory()
            if config.thinking_mode_flag:
                try:
                    user_prompt, analysis = await config.thoughts.generate_person_prompt(config.memory, config.cards)
                    if config.display_thinking and config.conversation_analysis_flag:
                        await self._reply(launcher_id, f"【分析】：{analysis}", ctx=ctx)
                except Exception as e:
                    logger.warning(f"Thinking analysis skipped (timeout/error): {e}")

            # Append emotion hint to user prompt
            if config.emotion_mode:
                emotion_hint = config.emotions.get_emotion_response_hint()
                if emotion_hint:
                    if isinstance(user_prompt, str):
                        user_prompt += emotion_hint

            await self._send_person_reply(ctx, launcher_id, user_prompt, search_context=search_context)

            if config.story_mode_flag:
                try:
                    await config.value_game.determine_manner_change(config.memory, config.continued_count)
                    if config.display_value:
                        response = config.value_game.get_manner_value_str()
                        if response:
                            await self._reply(launcher_id, f"{response}", ctx=ctx)
                except Exception as e:
                    logger.warning(f"Value game update skipped (timeout/error): {e}")
            config.continued_count = 0

        except Exception as e:
            logger.error(f"Error during person reply: {e}")
            try:
                await self._reply(launcher_id, "[Waifu] AI 回复生成失败，请稍后再试。", ctx=ctx)
            except Exception:
                pass
        finally:
            config.response_timers_flag = False

    async def _send_person_reply(self, ctx: EventContext, launcher_id: str, user_prompt,
                                 search_context: str = ""):
        config = self.plugin.waifu_cache[launcher_id]
        system_prompt = config.memory.to_custom_names(config.cards.generate_system_prompt())

        # Inject emotion context into system prompt
        if config.emotion_mode:
            emotion_context = config.emotions.get_emotion_context()
            if emotion_context:
                system_prompt += "\n" + emotion_context

        # Inject event context into system prompt
        if config.event_mode:
            event_context = config.events.get_event_context()
            if event_context:
                system_prompt += "\n" + event_context

        # Inject search context into system prompt
        if search_context:
            system_prompt += "\n" + f"[Reference Information] {search_context}"

        response = await self.plugin._generator.return_chat(
            user_prompt, system_prompt, speakers=[config.memory.assistant_name]
        )
        await config.memory.save_memory(role="assistant", content=response)

        if config.personate_mode:
            await self._send_personate_reply(ctx, launcher_id, response)
        else:
            await self._reply(launcher_id, f"{response}", ctx=ctx)

        if random.random() < config.continued_rate and config.continued_count < config.continued_max_count:
            if not config.personate_mode:
                await asyncio.sleep(1)
            if config.unreplied_count == 0:
                config.continued_count += 1
                logger.info(f"Triggering continued reply #{config.continued_count}")
                await self._continue_person_reply(None, launcher_id)

    async def _continue_person_reply(self, ctx: EventContext, launcher_id: str):
        config = self.plugin.waifu_cache[launcher_id]
        user_prompt = await config.thoughts.generate_person_continue_prompt(config.memory)
        await self._send_person_reply(ctx, launcher_id, user_prompt)

    # ==================== Group Reply Logic ====================

    async def _request_group_reply(self, ctx: EventContext, launcher_id: str):
        config = self.plugin.waifu_cache[launcher_id]
        # Get sender name from message event
        sender = str(ctx.event.sender_id)
        if hasattr(ctx.event, 'message_event') and hasattr(ctx.event.message_event, 'sender'):
            sender_obj = ctx.event.message_event.sender
            if hasattr(sender_obj, 'member_name') and sender_obj.member_name:
                sender = sender_obj.member_name
            elif hasattr(sender_obj, 'nickname') and sender_obj.nickname:
                sender = sender_obj.nickname

        msg = await self._vision(ctx, launcher_id)
        await config.memory.save_memory(role=sender, content=msg)
        config.unreplied_count += 1
        await self._group_reply(ctx, launcher_id)

    async def _group_reply(self, ctx: EventContext, launcher_id: str):
        config = self.plugin.waifu_cache[launcher_id]
        need_assistant_reply = False

        # Check if bot was @mentioned
        if config.group_message_chain:
            bot_uuid = await ctx.get_bot_uuid()
            # Try to detect if bot was mentioned
            for elem in config.group_message_chain:
                if isinstance(elem, At) and str(elem.target) == str(config.memory.bot_account_id):
                    need_assistant_reply = True
                    break

        if config.unreplied_count >= config.memory.response_min_conversations:
            if random.random() < config.response_rate:
                need_assistant_reply = True
        else:
            logger.info(
                f"Group {launcher_id}: {config.memory.response_min_conversations - config.unreplied_count} more messages until response"
            )

        config.group_message_chain = None
        if need_assistant_reply:
            if not config.response_timers_flag:
                config.response_timers_flag = True
                await self._delayed_group_reply(ctx, launcher_id)

    async def _delayed_group_reply(self, ctx: EventContext, launcher_id: str, _depth: int = 0):
        _MAX_GROUP_REPLY_DEPTH = 5
        config = self.plugin.waifu_cache[launcher_id]
        logger.info(f"wait group {launcher_id} for {config.group_response_delay}s")
        await asyncio.sleep(config.group_response_delay)
        logger.info(f"generating group {launcher_id} response")

        try:
            response = self._response_presets(launcher_id)
            if response:
                config.unreplied_count = 0
                await config.memory.save_memory(role="assistant", content=response)
                await self._reply(launcher_id, f"{response}", ctx=ctx)
            else:
                await self._send_group_reply(ctx, launcher_id)

            config.response_timers_flag = False
            # Check if there are still unreplied messages, with depth limit
            if _depth < _MAX_GROUP_REPLY_DEPTH and config.unreplied_count > 0:
                await self._delayed_group_reply(ctx, launcher_id, _depth=_depth + 1)
            elif _depth >= _MAX_GROUP_REPLY_DEPTH:
                logger.warning(f"Group {launcher_id}: max reply depth ({_MAX_GROUP_REPLY_DEPTH}) reached, stopping.")
                config.response_timers_flag = False

        except Exception as e:
            logger.error(f"Error during group reply: {e}")
            try:
                await self._reply(launcher_id, "[Waifu] AI 回复生成失败，请稍后再试。", ctx=ctx)
            except Exception:
                pass
        finally:
            config.response_timers_flag = False

    async def _send_group_reply(self, ctx: EventContext, launcher_id: str):
        config = self.plugin.waifu_cache[launcher_id]
        if config.summarization_mode:
            _, unreplied_conversations = config.memory.get_unreplied_msg(config.unreplied_count)
            related_memories = await config.memory.load_memory(unreplied_conversations)
            if related_memories:
                config.cards.set_memory(related_memories)

        # --- Emotion sensing (group) ---
        if config.emotion_mode:
            try:
                emotion_str = await config.emotions.analyze_emotion(config.memory)
                if emotion_str and config.display_emotion:
                    await self._reply(launcher_id, emotion_str, ctx=ctx)
            except Exception as e:
                logger.warning(f"Group emotion analysis skipped (timeout/error): {e}")

        # --- Event generation (group) ---
        if config.event_mode:
            try:
                event_str = await config.events.generate_event(config.memory, config.cards)
                if event_str and config.display_events:
                    await self._reply(launcher_id, f"【事件】：{event_str}", ctx=ctx)
            except Exception as e:
                logger.warning(f"Group event generation skipped (timeout/error): {e}")

        # --- Web search (group) ---
        search_context = ""
        if config.search_mode:
            try:
                search_context = await config.search.search_and_summarize(config.memory)
                if search_context and config.display_search:
                    await self._reply(launcher_id, f"【搜索】：{search_context}", ctx=ctx)
            except Exception as e:
                logger.warning(f"Group web search skipped (timeout/error): {e}")

        system_prompt = config.memory.to_custom_names(config.cards.generate_system_prompt())

        # Inject emotion context
        if config.emotion_mode:
            emotion_context = config.emotions.get_emotion_context()
            if emotion_context:
                system_prompt += "\n" + emotion_context

        # Inject event context
        if config.event_mode:
            event_context = config.events.get_event_context()
            if event_context:
                system_prompt += "\n" + event_context

        # Inject search context
        if search_context:
            system_prompt += "\n" + f"[Reference Information] {search_context}"

        unreplied_count = config.unreplied_count
        config.unreplied_count = 0
        user_prompt = config.memory.get_normalize_short_term_memory()
        if config.thinking_mode_flag:
            try:
                user_prompt, analysis = await config.thoughts.generate_group_prompt(
                    config.memory, config.cards, unreplied_count
                )
                if config.display_thinking and config.conversation_analysis_flag:
                    await self._reply(launcher_id, f"【分析】：{analysis}", ctx=ctx)
            except Exception as e:
                logger.warning(f"Group thinking analysis skipped (timeout/error): {e}")

        # Append emotion hint to user prompt (group)
        if config.emotion_mode:
            emotion_hint = config.emotions.get_emotion_response_hint()
            if emotion_hint:
                if isinstance(user_prompt, str):
                    user_prompt += emotion_hint

        response = await self.plugin._generator.return_chat(
            user_prompt, system_prompt, speakers=[config.memory.assistant_name]
        )
        await config.memory.save_memory(role="assistant", content=response)

        if config.personate_mode:
            await self._send_personate_reply(ctx, launcher_id, response)
        else:
            await self._reply(launcher_id, f"{response}", ctx=ctx)

    # ==================== Narration ====================

    async def _handle_narration(self, ctx: EventContext, launcher_id: str):
        plugin = self.plugin
        if launcher_id in plugin.waifu_cache and plugin.waifu_cache[launcher_id].launcher_timer_tasks:
            plugin.waifu_cache[launcher_id].launcher_timer_tasks.cancel()

        plugin.waifu_cache[launcher_id].launcher_timer_tasks = asyncio.create_task(
            self._timed_narration_task(launcher_id)
        )

    async def _timed_narration_task(self, launcher_id: str):
        try:
            config = self.plugin.waifu_cache[launcher_id]
            for interval in config.narrate_intervals:
                logger.info(f"Start narrate timer: {interval}")
                await self._sleep_and_narrate(launcher_id, interval)
            logger.info("All intervals completed")
        except asyncio.CancelledError:
            logger.info("Narrate timer stopped")

    async def _sleep_and_narrate(self, launcher_id: str, interval: int):
        await asyncio.sleep(interval)
        await self._narrate(launcher_id)

    async def _narrate(self, launcher_id: str):
        config = self.plugin.waifu_cache[launcher_id]
        conversations = config.memory.short_term_memory
        if len(conversations) < 2:
            return

        narration = await config.narrator.narrate(config.memory, config.cards)
        if narration:
            await self._reply(launcher_id, f"{config.memory.to_custom_names(narration)}")
            narration = config.memory.to_generic_names(narration)
            await config.memory.save_memory(role="narrator", content=narration)

    # ==================== Persona Mode ====================

    async def _send_personate_reply(self, ctx: EventContext, launcher_id: str, response: str):
        config = self.plugin.waifu_cache[launcher_id]
        parts = re.split(r"(?<!\d)[，。？！,.?!\n~〜](?!\d)", response)
        combined_parts = []
        temp_part = ""

        for part in parts:
            part = part.strip()
            if not part:
                continue
            if part in ["，", "。", ",", ".", "\n"]:
                continue
            elif part in ["？", "！", "?", "!", "~", "〜"]:
                if temp_part or not combined_parts:
                    temp_part += part
                else:
                    combined_parts[-1] += part
            else:
                temp_part += " " + part
                if len(temp_part) >= 3:
                    combined_parts.append(temp_part.strip())
                    temp_part = ""

        if temp_part:
            combined_parts.append(temp_part.strip())

        if not combined_parts:
            combined_parts.append(response)

        if combined_parts and len(config.bracket_rate) == 2:
            try:
                if random.random() < config.bracket_rate[0]:
                    combined_parts[-1] += "（）"
                elif random.random() < config.bracket_rate[1]:
                    combined_parts[-1] += "（"
            except Exception as e:
                logger.error(f"Bracket addition failed: {e}")

        for i, part in enumerate(combined_parts):
            if i > 0:
                # Delay BEFORE sending each subsequent part.
                # ctx.reply() is only valid for the first call (LangBot deletes the query
                # after the first reply). Parts 2+ must go through send_message().
                delay = config.personate_delay if config.personate_delay != 0 else len(combined_parts[i - 1]) / 2
                await asyncio.sleep(delay)
            # First part: use ctx.reply() (query still alive).
            # Subsequent parts: ctx=None → falls back to send_message() automatically.
            effective_ctx = ctx if i == 0 else None
            await self._reply(launcher_id, part, ctx=effective_ctx)
            logger.info(f"Sent: {part}")

    # ==================== Vision ====================

    async def _vision(self, ctx: EventContext, launcher_id: str) -> str:
        """Process message content including images."""
        has_image = False
        content_list = []

        for me in ctx.event.message_chain:
            if isinstance(me, Plain):
                content_list.append(llm_entities.ContentElement.from_text(me.text))
            elif isinstance(me, Image):
                if hasattr(me, 'url') and me.url is not None:
                    has_image = True
                    content_list.append(llm_entities.ContentElement.from_image_url(str(me.url)))
                elif hasattr(me, 'base64') and me.base64 is not None:
                    has_image = True
                    content_list.append(llm_entities.ContentElement.from_image_base64(str(me.base64)))

        if not has_image:
            return str(ctx.event.message_chain)
        else:
            return await self.plugin.waifu_cache[launcher_id].thoughts.analyze_picture(content_list)

    # ==================== Utility ====================

    def _remove_blank_lines(self, text: str) -> str:
        lines = text.split("\n")
        non_blank_lines = [line for line in lines if line.strip() != ""]
        return "\n".join(non_blank_lines)

    async def _cache_reply_target(self, ctx: EventContext, launcher_id: str) -> None:
        """Capture send target from ctx while the query is still alive and store in cache."""
        try:
            cache = self.plugin.waifu_cache.get(launcher_id)
            if not cache:
                return
            # Store ctx for later fallback in _reply (may still be valid in create_task)
            cache._reply_ctx = ctx
            # Use get_bots() to get real bot UUIDs (ctx.get_bot_uuid() returns proxy ID)
            bots = await self.plugin.get_bots()
            logger.info(f"_cache_reply_target: get_bots() returned: {bots}")
            if bots:
                bot = bots[0]
                cache._reply_bot_uuid = bot["uuid"] if isinstance(bot, dict) else str(bot)
            else:
                logger.warning(f"_cache_reply_target: no bots available for {launcher_id}")
                return
            cache._reply_target_type = str(ctx.event.launcher_type)
            cache._reply_target_id = str(ctx.event.launcher_id)
            logger.info(f"_cache_reply_target: bot={cache._reply_bot_uuid} type={cache._reply_target_type} id={cache._reply_target_id}")
        except Exception as e:
            logger.warning(f"Could not cache reply target for {launcher_id}: {e}")

    async def _reply(self, launcher_id: str, response: str, ctx: EventContext = None):
        response_fixed = self._remove_blank_lines(response)
        if not response_fixed:
            logger.warning(f"_reply: empty response for {launcher_id}, skipping")
            return

        cache = self.plugin.waifu_cache.get(launcher_id)

        # --- Strategy 1: Use ctx param (passed directly from handler) ---
        if ctx is not None:
            try:
                await ctx.reply(MessageChain([Plain(text=response_fixed)]))
                return
            except Exception as e:
                logger.debug(f"_reply: ctx.reply() failed for {launcher_id}: {e}")

        # --- Strategy 2: Use send_message (works for QQ and other production adapters) ---
        if cache and cache._reply_bot_uuid:
            target_id = cache._reply_target_id or ""
            try:
                await self.plugin.send_message(
                    bot_uuid=cache._reply_bot_uuid,
                    target_type=cache._reply_target_type,
                    target_id=target_id,
                    message_chain=MessageChain([Plain(text=response_fixed)]),
                )
                return
            except Exception as e:
                logger.debug(f"_reply: send_message() failed for {launcher_id}: {e}")

        # --- Strategy 3: Use cached ctx from _cache_reply_target (WebSocket fallback) ---
        if cache and getattr(cache, '_reply_ctx', None) is not None:
            try:
                await cache._reply_ctx.reply(MessageChain([Plain(text=response_fixed)]))
                return
            except Exception as e:
                logger.debug(f"_reply: cached ctx.reply() failed for {launcher_id}: {e}")

        # --- All strategies failed ---
        logger.warning(
            f"_reply: ALL send methods failed for {launcher_id}. "
            f"Message not delivered: {response_fixed[:120]!r}"
        )

    def _response_presets(self, launcher_id: str):
        return self._check_repeat(launcher_id)

    def _check_repeat(self, launcher_id: str) -> str:
        return self.plugin.waifu_cache[launcher_id].memory.get_repeat_msg()

    def _list_commands(self) -> str:
        commands = {
            "列出命令": "列出目前支援所有命令及介绍，用法：[列出命令]。",
            "全部记忆": "显示目前所有长短期记忆，用法：[全部记忆]。",
            "会话记忆": "显示当前会话使用的记忆，用法：[会话记忆]。",
            "最近记忆": "显示最近的长期记忆，用法：[最近记忆]。",
            "最近召回": "显示最近召回的记忆，用法：[最近召回]。",
            "最近L0召回": "显示最近召回的记忆，用法：[最近L0召回]。",
            "最近L1召回": "显示最近召回的记忆，用法：[最近L1召回]。",
            "最近L2召回": "显示最近召回的记忆，用法：[最近L2召回]。",
            "最近L3召回": "显示最近召回的记忆，用法：[最近L3召回]。",
            "最近L4召回": "显示最近召回的记忆，用法：[最近L4召回]。",
            "最近L5召回": "显示最近召回的记忆，用法：[最近L5召回]。",
            "召回阈值": "显示召回阈值，用法：[召回阈值]。",
            "删除记忆": "删除所有长短期记忆，用法：[删除记忆]。",
            "修改数值": "修改Value Game的数字，用法：[修改数值][数值]。",
            "态度": '显示当前Value Game所对应的“态度Manner”，用法：[态度]。',
            "加载配置": "重新加载所有配置文件（仅Waifu），用法：[加载配置]。",
            "停止活动": "停止旁白计时器，用法：[停止活动]。",
            "开场场景": '主动触发旁白输出角色卡中的“开场场景Prologue”，用法：[开场场景]。',
            "旁白": "主动触发旁白推进剧情，用法：[旁白]。",
            "继续": "主动触发Bot继续回复推进剧情，用法：[继续]。",
            "控制人物": "控制角色发言（行动）或触发AI生成角色消息，用法：[控制人物][角色名称/assistant]|[发言(行动)/继续]。",
            "推进剧情": "自动依序调用：旁白 -> 控制人物，角色名称省略默认为user，用法：[推进剧情][角色名称]。",
            "撤回": "从短期记忆中删除最后的对话，用法：[撤回]。",
            "请设计": "调试：设计一个列表，用法：[请设计][设计内容]。",
            "请选择": "调试：从给定列表中选择，用法：[请选择][问题]|[选项1,选项2,……]。",
            "回答数字": "调试：返回数字答案，用法：[回答数字][问题]。",
            "回答问题": "调试：可自定系统提示的问答模式，用法：[回答问题][系统提示语]|[用户提示语] / [回答问题][用户提示语]。",
        }
        return "\n".join([f"{cmd}: {desc}" for cmd, desc in commands.items()])
