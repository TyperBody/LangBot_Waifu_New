"""TextAnalyzer - Text analysis using Tencent TexSmart API.

Provides Chinese word segmentation, entity recognition and sentiment analysis.
"""

from __future__ import annotations

import json
import requests
import yaml
import re
import os
import logging
from collections import Counter
from typing import Tuple, List, Dict, Any

from cells.config import ConfigManager

logger = logging.getLogger("Waifu.text_analyzer")

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TextAnalyzer:
    LOADED_DICTIONARIES = {}

    def __init__(self):
        pass

    async def _load_yaml_dict(self, file: str) -> Dict[str, list]:
        if file in TextAnalyzer.LOADED_DICTIONARIES:
            return TextAnalyzer.LOADED_DICTIONARIES[file]

        config = ConfigManager(
            f"data/config/{file}",
            f"static_data/templates/{file}"
        )
        await config.load_config(completion=False)
        TextAnalyzer.LOADED_DICTIONARIES[file] = config.data
        return config.data

    def _call_texsmart_api(self, text: str) -> Dict[str, Any]:
        url = "https://texsmart.qq.com/api"
        obj = {"str": text}
        req_str = json.dumps(obj).encode()
        try:
            r = requests.post(url, data=req_str)
            r.encoding = "utf-8"
            return r.json()
        except requests.RequestException as e:
            logger.error(f"Request failed: {e}")
            return {"error": "Request failed"}
        except json.JSONDecodeError as e:
            logger.error(f"JSON decode failed: {e}")
            return {"error": "JSON decode failed"}
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            return {"error": "Unexpected error"}

    def _parse_texsmart_response(self, response):
        parsed_data = {"word_list": [], "phrase_list": [], "entity_list": []}
        for word in response.get("word_list", []):
            parsed_data["word_list"].append({"str": word["str"], "tag": word["tag"]})
        for phrase in response.get("phrase_list", []):
            parsed_data["phrase_list"].append({"str": phrase["str"], "tag": phrase["tag"]})
        for entity in response.get("entity_list", []):
            entity_meaning = entity.get("meaning", {})
            parsed_data["entity_list"].append({
                "str": entity["str"], "tag": entity["tag"],
                "i18n": entity["type"].get("i18n", ""),
                "related": entity_meaning.get("related", [])
            })
        return parsed_data

    async def term_freq(self, text: str) -> Tuple[Counter, List[str], List[str]]:
        text = await self._remove_meaningless(text)
        words = []
        i18n_list = []
        related_list = []
        response = self._call_texsmart_api(text)
        parsed_data = self._parse_texsmart_response(response)
        words = [w["str"] for w in parsed_data["word_list"]]
        for entity in parsed_data["entity_list"]:
            i18n_list.append(entity["i18n"])
            related_list.extend(entity["related"])
        words = self._remove_punctuation(words)
        words = self._remove_unless_words(words)
        i18n_list = self._remove_punctuation(i18n_list)
        related_list = self._remove_punctuation(related_list)
        words = sorted(set(words))
        i18n_list = sorted(set(i18n_list))
        related_list = sorted(set(related_list))
        term_freq_counter = Counter(words)
        return term_freq_counter, i18n_list, related_list

    async def sentiment(self, text: str) -> Dict[str, Any]:
        text = await self._remove_meaningless(text)
        result_dict = {"positive_num": 0, "negative_num": 0}
        positive_dict = await self._load_yaml_dict("positive")
        positive_list = positive_dict.get("positive", [])
        negative_dict = await self._load_yaml_dict("negative")
        negative_list = negative_dict.get("negative", [])
        response = self._call_texsmart_api(text)
        parsed_data = self._parse_texsmart_response(response)
        words = [w["str"] for w in parsed_data["phrase_list"]]
        words = self._remove_punctuation(words)
        word_num = len(words)
        output = {"positive": [], "negative": [], "unrecognized": []}
        for word in words:
            if word in positive_list:
                result_dict["positive_num"] += 1
                output["positive"].append(word)
            elif any(neg_word in word for neg_word in negative_list):
                result_dict["negative_num"] += 1
                output["negative"].append(word)
            else:
                output["unrecognized"].append(word)
        output["unrecognized"] = sorted(set(output["unrecognized"]))
        result_dict["word_num"] = word_num
        self._save_unrecognized_words(output["unrecognized"])
        return result_dict

    def _remove_punctuation(self, words: List[str]) -> List[str]:
        punct_pattern = re.compile(r"[^\w]", re.UNICODE)
        return [word for word in words if not punct_pattern.search(word)]

    def _save_unrecognized_words(self, words: List[str]):
        existing_words = []
        dict_file_path = os.path.join(_PLUGIN_DIR, "data", "config", "unrecognized_words.yaml")
        os.makedirs(os.path.dirname(dict_file_path), exist_ok=True)
        if os.path.exists(dict_file_path):
            with open(dict_file_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
                if data and "unrecognized" in data:
                    existing_words = data["unrecognized"]
        combined_words = sorted(set(existing_words + words))
        with open(dict_file_path, "w", encoding="utf-8") as f:
            yaml.dump({"unrecognized": combined_words}, f, allow_unicode=True)

    async def _remove_meaningless(self, text: str) -> str:
        meaningless_dict = await self._load_yaml_dict("meaningless")
        meaningless = meaningless_dict.get("meaningless", [])
        for word in meaningless:
            text = text.replace(word, "")
        return text

    def _remove_unless_words(self, items: List[str]) -> List[str]:
        unwanted_patterns = [r"^\d+$", r"\d+年", r"\d+月", r"\d+日", r"\d+分"]
        def is_unwanted(item):
            return any(re.search(pattern, item) for pattern in unwanted_patterns)
        return [item for item in items if len(item) > 1 and not is_unwanted(item)]
