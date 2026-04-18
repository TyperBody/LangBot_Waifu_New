"""Generator - LLM interaction wrapper for Waifu plugin.

This module wraps LLM calls via the LangBot plugin SDK's invoke_llm API,
replacing the original direct model access pattern.
"""

from __future__ import annotations

import asyncio
import copy
import json
import typing
import re
import functools
import os
import logging
from datetime import datetime

from langbot_plugin.api.entities.builtin.provider import message as provider_message

logger = logging.getLogger("Waifu.generator")

# Type alias for the plugin reference (BasePlugin)
if typing.TYPE_CHECKING:
    from langbot_plugin.api.definition.plugin import BasePlugin


def handle_errors(func):
    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            logger.error(f"Error in {func.__name__}: {e}")
            raise
    return wrapper


class Generator:
    """Wraps LLM calls using the LangBot plugin SDK.

    Instead of directly accessing model_info.requester, this class uses
    plugin.invoke_llm(llm_model_uuid, messages) to communicate with models.
    """

    def __init__(self, plugin_ref: "BasePlugin"):
        self._plugin_ref = plugin_ref
        self._jail_break_dict: dict[str, str] = {}
        self._jail_break_type = ""
        self._speakers: list[str] = []
        self._selected_model_uuid: str | None = None

    async def _initialize_model_config(self):
        """Discover available models and select one."""
        try:
            models = await self._plugin_ref.get_llm_models()
            if not models:
                logger.warning("No LLM models available in LangBot. Please configure a model first.")
                return

            # models is a list of dicts: [{'uuid': '...', 'name': '...', ...}, ...]
            # Extract uuid strings for comparison
            def _get_uuid(m) -> str:
                if isinstance(m, dict):
                    return m.get("uuid", "")
                return str(m)

            model_uuids = [_get_uuid(m) for m in models]

            # Check if user has configured a specific model in plugin config
            config = self._plugin_ref.get_config()
            configured_model = config.get("llm_model", "")

            if configured_model and configured_model in model_uuids:
                self._selected_model_uuid = configured_model
                logger.info(f"Using configured model: {configured_model}")
            else:
                # Use the first available model
                self._selected_model_uuid = model_uuids[0]
                logger.info(f"Using first available model: {models[0]}")
        except Exception as e:
            logger.error(f"Error initializing model config: {e}")

    @property
    def model_ready(self) -> bool:
        return self._selected_model_uuid is not None

    _LLM_MAX_RETRIES = 1
    _LLM_RETRY_DELAY = 3  # seconds

    async def _invoke_llm(self, messages: list[provider_message.Message]) -> provider_message.Message:
        """Call the LLM via plugin SDK with retry on timeout.

        Retries up to _LLM_MAX_RETRIES times with a short delay when the
        framework's invoke_llm call times out. The reply tasks run as
        independent asyncio Tasks (not inside emit_event callback), so
        a brief retry delay is safe.
        """
        if not self._selected_model_uuid:
            raise ValueError("No LLM model selected. Please configure a model in LangBot.")
        last_exc = None
        for attempt in range(1 + self._LLM_MAX_RETRIES):
            try:
                return await self._plugin_ref.invoke_llm(self._selected_model_uuid, messages)
            except Exception as e:
                last_exc = e
                err_name = type(e).__name__
                if "Timeout" in err_name or "timed out" in str(e).lower():
                    if attempt < self._LLM_MAX_RETRIES:
                        logger.warning(
                            f"invoke_llm timed out (attempt {attempt + 1}), "
                            f"retrying in {self._LLM_RETRY_DELAY}s..."
                        )
                        await asyncio.sleep(self._LLM_RETRY_DELAY)
                        continue
                raise
        raise last_exc  # should not reach here, but safety net

    def _get_question_prompts(self, user_prompt: str, output_format: str = "JSON list",
                              system_prompt: str | None = None) -> list[provider_message.Message]:
        messages: list[provider_message.Message] = []
        if self._jail_break_type in ["before", "all"] and "before" in self._jail_break_dict:
            messages.append(provider_message.Message(role="system", content=self._jail_break_dict["before"]))
        if system_prompt:
            messages.append(provider_message.Message(role="system", content=system_prompt))
        if self._jail_break_type in ["after", "all"] and "after" in self._jail_break_dict:
            messages.append(provider_message.Message(role="system", content=self._jail_break_dict["after"]))
        task = {
            "task": user_prompt,
            "output_format": output_format,
        }
        user_prompt_str = json.dumps(task, ensure_ascii=False).strip()
        if self._jail_break_type in ["end", "all"] and "end" in self._jail_break_dict:
            user_prompt_str += self._jail_break_dict["end"]
        messages.append(provider_message.Message(role="user", content=user_prompt_str))
        return messages

    def _get_question_prompts_without_jail_break(self, user_prompt: str, output_format: str = "JSON list",
                                                 system_prompt: str | None = None) -> list[provider_message.Message]:
        messages: list[provider_message.Message] = []
        if system_prompt:
            messages.append(provider_message.Message(role="system", content=system_prompt))
        task = {
            "task": user_prompt,
            "output_format": output_format,
        }
        user_prompt_str = json.dumps(task, ensure_ascii=False).strip()
        messages.append(provider_message.Message(role="user", content=user_prompt_str))
        return messages

    def _get_chat_prompts(self, user_prompt: str | list[provider_message.Message],
                          system_prompt: str | None = None) -> list[provider_message.Message]:
        messages: list[provider_message.Message] = []
        if self._jail_break_type in ["before", "all"] and "before" in self._jail_break_dict:
            messages.append(provider_message.Message(role="system", content=self._jail_break_dict["before"]))
        if system_prompt:
            messages.append(provider_message.Message(role="system", content=system_prompt))
        if self._jail_break_type in ["after", "all"] and "after" in self._jail_break_dict:
            messages.append(provider_message.Message(role="system", content=self._jail_break_dict["after"]))
        if self._jail_break_type in ["end", "all"] and "end" in self._jail_break_dict:
            if isinstance(user_prompt, list):
                user_prompt = copy.copy(user_prompt)  # avoid mutating caller's list
                last = user_prompt[-1]
                if isinstance(last.content, str):
                    user_prompt[-1] = provider_message.Message(
                        role=last.role, content=last.content + self._jail_break_dict["end"]
                    )
            else:
                user_prompt += self._jail_break_dict["end"]
        if isinstance(user_prompt, list):
            messages.extend(user_prompt)
        else:
            messages.append(provider_message.Message(role="user", content=user_prompt))
        return messages

    def _get_image_prompts(self, content_list: list[provider_message.ContentElement],
                           system_prompt: str | None = None) -> list[provider_message.Message]:
        messages: list[provider_message.Message] = []
        if system_prompt:
            messages.append(provider_message.Message(role="system", content=system_prompt))
        messages.append(provider_message.Message(role="user", content=content_list))
        return messages

    @handle_errors
    async def select_from_list(self, question: str, options: list, system_prompt: str | None = None) -> str:
        prompt = f"""Please select the most suitable option from the given list based on the question. Question: {question} List: {options}. Ensure your answer contains only one option from the list and no additional explanation or context."""
        messages = self._get_question_prompts(prompt, output_format="text", system_prompt=system_prompt)
        logger.info("Sending request:\n%s", self.messages_to_readable_str(messages))
        response = await self._invoke_llm(messages)
        cleaned_response = self.clean_response(self._get_content_str(response))
        logger.info("Model response:\n%s", cleaned_response)
        return cleaned_response

    @handle_errors
    async def return_list(self, question: str, system_prompt: str | None = None, generate_tags: bool = False) -> list:
        prompt = f"""Please design a list of types based on the question and return the answer in JSON list format. Question: {question} Ensure your answer is strictly in JSON list format, for example: [\"Type1\", \"Type2\", ...]."""
        messages = self._get_question_prompts(prompt, output_format="JSON list", system_prompt=system_prompt)
        logger.info("Sending request:\n%s", self.messages_to_readable_str(messages))
        response = await self._invoke_llm(messages)
        cleaned_response = self.clean_response(self._get_content_str(response))
        logger.info("Model response:\n%s", cleaned_response)
        return self._parse_json_list(cleaned_response, generate_tags)

    @handle_errors
    async def return_json(self, question: str, system_prompt: str | None = None) -> str:
        messages = self._get_question_prompts(question, output_format="JSON", system_prompt=system_prompt)
        logger.info("Sending request:\n%s", self.messages_to_readable_str(messages))
        response = await self._invoke_llm(messages)
        cleaned_response = self.clean_response(self._get_content_str(response))
        logger.info("Model response:\n%s", cleaned_response)
        return cleaned_response

    @handle_errors
    async def return_number(self, question: str, system_prompt: str | None = None) -> int:
        prompt = f"""Please determine the numeric answer based on the question and return the answer as a number. Ensure your answer is a single number with no additional explanation or context. Question: {question}"""
        messages = self._get_question_prompts(prompt, output_format="number", system_prompt=system_prompt)
        logger.info("Sending request:\n%s", self.messages_to_readable_str(messages))
        response = await self._invoke_llm(messages)
        cleaned_response = self.clean_response(self._get_content_str(response))
        logger.info("Model response:\n%s", cleaned_response)
        return self._parse_number(cleaned_response)

    @handle_errors
    async def return_string(self, question: str, system_prompt: str | None = None,
                            speakers: list[str] | None = None) -> str:
        messages = self._get_question_prompts(question, output_format="text", system_prompt=system_prompt)
        logger.info("Sending request:\n%s", self.messages_to_readable_str(messages))
        response = await self._invoke_llm(messages)
        cleaned_response = self.clean_response(self._get_content_str(response), speakers=speakers)
        logger.info("Model response:\n%s", cleaned_response)
        return cleaned_response

    @handle_errors
    async def return_string_without_jail_break(self, question: str, system_prompt: str | None = None,
                                               speakers: list[str] | None = None) -> str:
        messages = self._get_question_prompts_without_jail_break(question, output_format="text",
                                                                 system_prompt=system_prompt)
        logger.info("Sending request:\n%s", self.messages_to_readable_str(messages))
        response = await self._invoke_llm(messages)
        cleaned_response = self.clean_response(self._get_content_str(response), speakers=speakers)
        logger.info("Model response:\n%s", cleaned_response)
        return cleaned_response

    @handle_errors
    async def return_image(self, content_list: list[provider_message.ContentElement],
                           system_prompt: str | None = None) -> str:
        messages = self._get_image_prompts(content_list, system_prompt)
        logger.info("Sending request:\n%s", self.messages_to_readable_str(messages))
        response = await self._invoke_llm(messages)
        cleaned_response = self.clean_response(self._get_content_str(response))
        logger.info("Model response:\n%s", cleaned_response)
        return cleaned_response

    @handle_errors
    async def return_chat(self, request: str | list[provider_message.Message],
                          system_prompt: str | None = None,
                          speakers: list[str] | None = None) -> str:
        messages = self._get_chat_prompts(request, system_prompt=system_prompt)
        logger.info("Sending request:\n%s", self.messages_to_readable_str(messages))
        response = await self._invoke_llm(messages)
        cleaned_response = self.clean_response(self._get_content_str(response), speakers=speakers)
        logger.info("Model response:\n%s", cleaned_response)
        return cleaned_response

    # ---- Utility methods ----

    @staticmethod
    def _get_content_str(message: provider_message.Message) -> str:
        """Extract string content from a Message object."""
        if message.content is None:
            return ""
        if isinstance(message.content, str):
            return message.content
        if isinstance(message.content, list):
            parts = []
            for elem in message.content:
                if elem.type == "text" and elem.text:
                    parts.append(elem.text)
            return "".join(parts)
        return str(message.content)

    def clean_response(self, response: str, speakers: list[str] | None = None) -> str:
        effective_speakers = speakers if speakers is not None else self._speakers
        if effective_speakers:
            speakers_pattern = "|".join([re.escape(speaker) for speaker in effective_speakers])
            pattern = rf"^(?:{speakers_pattern})[:：]\s*"
            response = re.sub(pattern, "", response)
        response = self._remove_all_quotes(response)
        response = self._remove_think_content(response)
        response = response.replace("<结束无效提示>", "")
        response = self.get_content_str_without_timestamp(response)
        return response

    @staticmethod
    def _remove_all_quotes(text: str) -> str:
        pattern = r'["\u201C\u201D\u2018\u2019\u300C\u300D]'
        return re.sub(pattern, "", text)

    def _remove_think_content(self, text: str) -> str:
        pattern = r'<think>[\s\S]*?</think>'
        result = text
        iteration = 0
        max_iterations = 10
        while "<think>" in result and iteration < max_iterations:
            if not re.findall(pattern, result):
                break
            result = re.sub(pattern, '', result)
            result = re.sub(r'\n\s*\n', '\n', result.strip())
            iteration += 1
        if "<think>" in result:
            logger.warning("Could not fully remove think tags")
            result = ""
        return result

    def _parse_json_list(self, response: str, generate_tags: bool = False) -> list:
        try:
            if not self._is_balanced(response, "[", "]"):
                response += "]"
            start_index = response.find("[")
            end_index = response.rfind("]") + 1
            if start_index == -1 or end_index == 0:
                return []
            json_str = response[start_index:end_index]
            json_str = json_str.replace("，", ",")
            json_str = re.sub(r",\s*(?=])", "", json_str)
            json_str = re.sub(r"[^\u4e00-\u9fa5A-Za-z\s\[\],\":]", " ", json_str).strip()
            parsed_list = json.loads(json_str)
            if isinstance(parsed_list, list):
                if generate_tags:
                    unique_tags = {word.strip() for tag in parsed_list for word in tag.split() if word.strip()}
                    return list(unique_tags)
                return parsed_list
            return []
        except json.JSONDecodeError as e:
            logger.info(f"JSON Decode Error: {e} | Response: {response}")
            return []

    @staticmethod
    def _parse_number(response: str) -> int:
        try:
            return int(response)
        except ValueError:
            logger.info(f"Value Error parsing number: {response}")
            return 0

    @staticmethod
    def _is_balanced(string: str, open_char: str, close_char: str) -> bool:
        return string.count(open_char) == string.count(close_char)

    @staticmethod
    def get_content_str_without_timestamp(message) -> str:
        if isinstance(message, provider_message.Message):
            mc = message.get_content_platform_message_chain()
            message_content = str(mc) if mc else ""
        else:
            message_content = str(message)
        message_content = re.sub(r"\[\d{2}年\d{2}月\d{2}日(上午|下午)?\d{2}时\d{2}分\]", "", message_content)
        return message_content.strip()

    def messages_to_readable_str(self, messages: list[provider_message.Message]) -> str:
        return "\n".join(message.readable_str() for message in messages)

    @staticmethod
    def get_chinese_current_time() -> str:
        current_time = datetime.now()
        hour = current_time.hour
        period = "上午" if hour < 12 else "下午"
        return current_time.strftime(f"%y年%m月%d日{period}%H时%M分")

    def set_jail_break(self, jail_break_type: str, user_name: str):
        self._jail_break_type = jail_break_type
        self._jail_break_dict = {}

        # Look for jail break files in the plugin's data/config/ directory first,
        # then fall back to static_data/templates/
        plugin_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        config_dir = os.path.join(plugin_dir, "data", "config")
        templates_dir = os.path.join(plugin_dir, "static_data", "templates")

        if jail_break_type == "all":
            for type_name in ["before", "after", "end"]:
                filepath = os.path.join(config_dir, f"jail_break_{type_name}.txt")
                if not os.path.exists(filepath):
                    filepath = os.path.join(templates_dir, f"jail_break_{type_name}.txt")
                if os.path.exists(filepath):
                    with open(filepath, "r", encoding="utf-8") as f:
                        self._jail_break_dict[type_name] = f.read().replace("{{user}}", user_name)
        elif jail_break_type != "off":
            filepath = os.path.join(config_dir, f"jail_break_{jail_break_type}.txt")
            if not os.path.exists(filepath):
                filepath = os.path.join(templates_dir, f"jail_break_{jail_break_type}.txt")
            if os.path.exists(filepath):
                with open(filepath, "r", encoding="utf-8") as f:
                    self._jail_break_dict[jail_break_type] = f.read().replace("{{user}}", user_name)

    def set_speakers(self, speakers: list):
        self._speakers = speakers
