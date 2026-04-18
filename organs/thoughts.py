"""Thoughts - Conversation analysis and prompt generation.

Analyzes conversation intent and generates appropriate response prompts.
"""

from __future__ import annotations

import typing
import logging

from cells.generator import Generator
from langbot_plugin.api.entities.builtin.provider import message as llm_entities

if typing.TYPE_CHECKING:
    from organs.memories import Memory
    from cells.cards import Cards

logger = logging.getLogger("Waifu.thoughts")


class Thoughts:

    def __init__(self, plugin_ref):
        self._plugin_ref = plugin_ref
        self._generator = Generator(plugin_ref)

    async def _analyze_person_conversations(self, memory: "Memory", profile: str, background: str, manner: str) -> str:
        conversations = memory.short_term_memory[-memory.analyze_max_conversations:]
        speakers, conversations_str = memory.get_conversations_str_for_person(conversations)

        last_role = memory.get_last_role(conversations)
        last_content = memory.get_last_content(conversations)
        last_speaker = memory.get_last_speaker(conversations)
        user_prompt = f"这是之前记录：\u201c{conversations_str}\u201d。"
        if profile or background:
            user_prompt += f"这是{memory.assistant_name}的角色设定\u201c{profile}{background}\u201d。"
        if manner:
            user_prompt += f"这是你的行为准则\u201c{manner}\u201d。"
        if last_role == "narrator":
            user_prompt += f"""分析之前记录中\u201c{last_content}\u201d里\u201c{"、".join(speakers)}\u201d之间的行为及事件。"""
        else:
            user_prompt += f"分析之前记录中{last_speaker}对{memory.assistant_name}说\u201c{last_content}\u201d的意图。"
        time = self._generator.get_chinese_current_time()
        user_prompt += f"""确保分析是站在{memory.assistant_name}的角度思考。确保分析简明扼要，意图明确。确保分析考虑到当前时间是{time}，并且应符合{memory.assistant_name}的角色设定。只提供{memory.max_thinking_words}字以内的分析结果，不需要其他说明。"""
        analysis_result = await self._generator.return_string(user_prompt, speakers=speakers)
        return analysis_result

    async def generate_person_prompt(self, memory: "Memory", card: "Cards") -> typing.Tuple[str, str]:
        conversations = memory.short_term_memory
        _, conversations_str = memory.get_conversations_str_for_person(conversations)
        user_prompt = f"这是之前记录：\u201c{conversations_str}\u201d。"
        analysis = ""

        last_speaker = memory.get_last_speaker(conversations)
        last_role = memory.get_last_role(conversations)
        last_content = memory.get_last_content(conversations)

        if memory.conversation_analysis_flag:
            profile = memory.to_custom_names(card.get_profile())
            background = memory.to_custom_names(card.get_background())
            manner = memory.to_custom_names(card.get_manner())
            analysis = await self._analyze_person_conversations(memory, profile, background, manner)

            if last_role == "narrator":
                user_prompt += f"你要作为{memory.assistant_name}根据最后发生的事情\u201c{last_content}\u201d参考分析结果\u201c{analysis}\u201d对{last_speaker}做出符合{memory.assistant_name}角色设定的回复。"
            else:
                user_prompt += f"你要作为{memory.assistant_name}参考分析结果\u201c{analysis}\u201d对{last_speaker}做出符合{memory.assistant_name}角色设定的回复。"
        else:
            if last_role == "narrator":
                user_prompt += f"你要作为{memory.assistant_name}根据最后发生的事情\u201c{last_content}\u201d做出符合{memory.assistant_name}角色设定的回复。"
            else:
                user_prompt += f"你要作为{memory.assistant_name}对{last_speaker}做出符合{memory.assistant_name}角色设定的回复。"

        time = self._generator.get_chinese_current_time()
        user_prompt += f"确保回复时考虑到当前时间是{time}，并且应符合{memory.assistant_name}的角色设定。确保回复充分体现{memory.assistant_name}的性格特征和情感反应。"
        user_prompt += f"只提供{memory.assistant_name}的回复内容，不需要其他说明。"

        return user_prompt, analysis

    async def generate_character_prompt(self, memory: "Memory", card: "Cards", character: str) -> str:
        unsupport_list = [f"{memory.assistant_name.lower()}", "assistant", "旁白", "narrator"]
        if character.lower() in unsupport_list:
            return ""
        profile = memory.to_custom_names(card.get_profile() + card.get_background() + card.get_manner())
        profile = profile.replace("你", memory.assistant_name)
        profile = profile.replace("我", memory.user_name)

        conversations = memory.short_term_memory
        _, conversations_str = memory.get_conversations_str_for_person(conversations)

        user_prompt = ""
        if profile:
            user_prompt += f"这是{memory.assistant_name}的角色设定\u201c{profile}\u201d。"
        user_prompt += f"这是之前记录：\u201c{conversations_str}\u201d。你需要依据{memory.assistant_name}角色设定和上下文推测{character}和{memory.assistant_name}之间的关系以及{character}的角色设定。"

        last_role = memory.get_last_role(conversations)
        last_content = memory.get_last_content(conversations)

        if last_role == "narrator":
            user_prompt += f"你要作为{character}根据最后发生的事情\u201c{last_content}\u201d对{memory.assistant_name}做出符合{character}角色设定的回复。"
        else:
            user_prompt += f"你要作为{character}对{memory.assistant_name}做出符合{character}角色设定的回复。"
        user_prompt += f"只提供{character}的回复内容，不需要其他说明。"

        return user_prompt

    async def generate_person_continue_prompt(self, memory: "Memory") -> str:
        conversations = memory.short_term_memory
        _, conversations_str = memory.get_conversations_str_for_person(conversations)
        last_speaker = memory.get_last_speaker(conversations)
        last_content = memory.get_last_content(conversations)
        user_prompt = f"这是之前记录：\u201c{conversations_str}\u201d。你要作为{memory.assistant_name}在对{last_speaker}说完\u201c{last_content}\u201d后继续对{last_speaker}做出符合{memory.assistant_name}角色设定的回复。回复应与\u201c{last_content}\u201d自然的衔接。"
        user_prompt += f"确保回复符合{memory.assistant_name}角色设定。确保回复充分体现{memory.assistant_name}的性格特征和情感反应。确保回复与\u201c{last_content}\u201d不雷同。确保回复开头没有使用\u201c好的，\u201d、\u201c{memory.user_name}，\u201d等形式。"
        user_prompt += f"只提供{memory.assistant_name}的回复内容，不需要其他说明。"
        return user_prompt

    async def _analyze_group_conversations(self, memory: "Memory", profile: str, background: str) -> str:
        conversations = memory.short_term_memory[-memory.analyze_max_conversations:]
        user_prompt = ""
        if profile or background:
            user_prompt += f"这是{memory.assistant_name}的角色设定\u201c{profile}{background}\u201d。"
        user_prompt += f"""站在{memory.assistant_name}的角度分析群聊消息记录\u201c{memory.get_conversations_str_for_group(conversations)}\u201d群友们的意图。"""
        user_prompt += f"""消息格式为群友昵称说：\u201c\u201d。确保分析简明扼要，意图明确。只提供{memory.max_thinking_words}字以内的分析结果，不需要其他说明。"""
        analysis_result = await self._generator.return_string(
            user_prompt, speakers=[memory.assistant_name]
        )
        return analysis_result

    async def generate_group_prompt(self, memory: "Memory", card: "Cards", unreplied_count: int) -> typing.Tuple[str, str]:
        conversations = memory.short_term_memory
        count, unreplied_conversations = memory.get_unreplied_msg(unreplied_count)
        replied_conversations = conversations[:-count]
        unreplied_conversations_str = memory.get_conversations_str_for_group(unreplied_conversations)
        replied_conversations_str = memory.get_conversations_str_for_group(replied_conversations)

        user_prompt = ""
        analysis = ""
        if replied_conversations_str:
            user_prompt += f"这是之前群聊消息记录\u201c{replied_conversations_str}\u201d，"

        if memory.conversation_analysis_flag:
            profile = memory.to_custom_names(card.get_profile())
            background = memory.to_custom_names(card.get_background())
            analysis = await self._analyze_group_conversations(memory, profile, background)
            user_prompt += f"这是未回复的群聊消息记录\u201c{unreplied_conversations_str}\u201d。消息格式为群友昵称说：\u201c\u201d。你要作为{memory.assistant_name}参考群聊消息记录分析结果\u201c{analysis}\u201d对未回复的群聊消息记录做出符合{memory.assistant_name}角色设定的回复。确保回复充分体现{memory.assistant_name}的性格特征和情感反应。"
        else:
            user_prompt += f"这是未回复的群聊消息记录\u201c{unreplied_conversations_str}\u201d。消息格式为群友昵称说：\u201c\u201d。你要作为{memory.assistant_name}对未回复的群聊消息记录做出符合{memory.assistant_name}角色设定的回复。确保回复充分体现{memory.assistant_name}的性格特征和情感反应。"

        user_prompt += f"其中@{memory.bot_account_id} 表示对{memory.assistant_name}说的话,或是对{memory.assistant_name}的行动,{memory.assistant_name}应优先对最后一个动作做出反应,再考虑之前的聊天内容,只提供{memory.assistant_name}的回复内容，不需要消息记录格式。"
        return user_prompt, analysis

    async def analyze_picture(self, content_list: list[llm_entities.ContentElement]) -> str:
        text_msg = ""
        new_content_list = []
        user_prompt = f"""查看以下图片，并用详细的文字描述图片中的人物、物体、环境、背景、颜色和动作等细节。如果图片中有文字，指出并转录这些文字。尽可能详细地描述每个细节，包括颜色、形状、尺寸、位置等。确保描述中没有主观评价，只包含客观的观察。只提供50字以内的描述，不需要其他说明。"""
        new_content_list.append(llm_entities.ContentElement.from_text(user_prompt))
        for ce in content_list:
            if ce.type == "text" and ce.text:
                if text_msg:
                    text_msg += " "
                text_msg += ce.text
            elif ce.type == "image_url":
                new_content_list.append(ce)
                if ce.image_url and ce.image_url.url.startswith("http"):
                    logger.info(f"image url: {ce.image_url.url}")
            elif ce.type == "image_base64":
                new_content_list.append(ce)
                b64_str = ce.image_base64 or ""
                if b64_str.startswith("data:"):
                    b64_str = b64_str.split(",")[1]
                logger.info(f"image base64: {b64_str[:10]}...")
        analysis = await self._generator.return_image(new_content_list)
        msg = f"发送了图片:\u201c{analysis}\u201d"
        if text_msg:
            msg += f"，并且说：\u201c{text_msg}\u201d"
        msg += "。"
        return msg

    async def load_config(self):
        """Initialize the internal generator's model config."""
        await self._generator._initialize_model_config()

    def set_jail_break(self, type: str, user_name: str):
        self._generator.set_jail_break(type, user_name)
