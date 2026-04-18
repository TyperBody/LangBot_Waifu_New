"""Searching - Autonomous web search and context injection system.

Uses an LLM to determine when web search is needed based on conversation context,
constructs search queries, fetches results, and injects summarized information
into the conversation context.

Features:
- Search decision: LLM autonomously decides if a web search would be helpful
- Query construction: Generates optimized search queries from conversation
- Web search: Fetches results from search APIs
- Result summarization: Summarizes search results for context injection
- Context injection: Adds relevant search information to the conversation
"""

from __future__ import annotations

import json
import os
import time
import re
import logging
import typing
import urllib.parse

import requests

from cells.generator import Generator

if typing.TYPE_CHECKING:
    from organs.memories import Memory
    from cells.cards import Cards

logger = logging.getLogger("Waifu.searching")

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SearchResult:
    """Represents a single search result."""

    def __init__(self, title: str, snippet: str, url: str = ""):
        self.title = title
        self.snippet = snippet
        self.url = url

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "snippet": self.snippet,
            "url": self.url,
        }

    def __repr__(self) -> str:
        return f"SearchResult(title='{self.title}', snippet='{self.snippet[:50]}...')"


class SearchRecord:
    """Record of a search query and its results."""

    def __init__(self, query: str, results: list[SearchResult],
                 summary: str = "", timestamp: float = 0.0):
        self.query = query
        self.results = results
        self.summary = summary
        self.timestamp = timestamp or time.time()
        self.used = False

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "results": [r.to_dict() for r in self.results],
            "summary": self.summary,
            "timestamp": self.timestamp,
            "used": self.used,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SearchRecord":
        results = [
            SearchResult(
                title=r.get("title", ""),
                snippet=r.get("snippet", ""),
                url=r.get("url", ""),
            )
            for r in data.get("results", [])
        ]
        record = cls(
            query=data.get("query", ""),
            results=results,
            summary=data.get("summary", ""),
            timestamp=data.get("timestamp", time.time()),
        )
        record.used = data.get("used", False)
        return record


class SearchDecider:
    """Autonomously decides when to search, constructs queries, and injects results.

    Uses the LLM to analyze conversation context and decide whether
    a web search would add value to the response. When a search is
    deemed useful, it constructs an appropriate query, performs the search,
    summarizes the results, and provides context for prompt injection.
    """

    def __init__(self, plugin_ref, launcher_id: str):
        self._plugin_ref = plugin_ref
        self._generator = Generator(plugin_ref)
        self._launcher_id = launcher_id
        self._enabled = False  # Disabled by default (requires API key)
        self._search_api = "duckduckgo"  # Default search, no API key needed
        self._api_key = ""  # For APIs that require keys
        self._max_results = 3
        self._min_search_interval = 60  # Minimum seconds between searches
        self._last_search_time: float = 0.0
        self._recent_searches: list[SearchRecord] = []
        self._search_file = os.path.join(
            _PLUGIN_DIR, f"data/search_{launcher_id}.json"
        )
        self._display_search = False
        self._search_timeout = 10  # seconds
        self._load_searches()

    def _load_searches(self):
        """Load persisted search records from file."""
        try:
            if os.path.exists(self._search_file):
                with open(self._search_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._last_search_time = data.get("last_search_time", 0.0)
                    self._recent_searches = [
                        SearchRecord.from_dict(s) for s in data.get("searches", [])
                    ]
                    logger.info(f"Loaded {len(self._recent_searches)} searches for {self._launcher_id}")
        except Exception as e:
            logger.warning(f"Failed to load searches: {e}")

    def _save_searches(self):
        """Persist search records to file."""
        try:
            os.makedirs(os.path.dirname(self._search_file), exist_ok=True)
            with open(self._search_file, "w", encoding="utf-8") as f:
                json.dump({
                    "last_search_time": self._last_search_time,
                    "searches": [s.to_dict() for s in self._recent_searches[-10:]],
                }, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save searches: {e}")

    async def load_config(self, enabled: bool = False, search_api: str = "duckduckgo",
                          api_key: str = "", max_results: int = 3,
                          min_search_interval: int = 60, display_search: bool = False,
                          search_timeout: int = 10):
        """Load configuration for search system."""
        self._enabled = enabled
        self._search_api = search_api
        self._api_key = api_key
        self._max_results = max_results
        self._min_search_interval = min_search_interval
        self._display_search = display_search
        self._search_timeout = search_timeout
        await self._generator._initialize_model_config()

    async def should_search(self, memory: "Memory") -> bool:
        """Use LLM to decide whether a web search would be helpful.

        Analyzes the conversation context and determines if the user
        is asking about something that requires up-to-date information
        or factual data that might benefit from a web search.

        Returns:
            True if a search should be performed.
        """
        if not self._enabled:
            return False

        now = time.time()
        if now - self._last_search_time < self._min_search_interval:
            return False

        conversations = memory.short_term_memory[-4:]
        if not conversations:
            return False

        last_content = memory.get_last_content(conversations)
        last_speaker = memory.get_last_speaker(conversations)

        # Skip if the last message is from the assistant
        last_role = memory.get_last_role(conversations)
        if last_role == "assistant":
            return False

        prompt = (
            f"Analyze whether the following message requires a web search "
            f"to provide a better response.\n\n"
            f"Message from {last_speaker}: \"{last_content}\"\n\n"
            f"A web search is useful when:\n"
            f"- The message asks about current events, news, or real-time information\n"
            f"- The message asks about specific facts, data, or statistics\n"
            f"- The message mentions a specific product, person, or place that needs verification\n"
            f"- The message asks for recommendations or comparisons\n\n"
            f"A web search is NOT needed when:\n"
            f"- The message is casual conversation or emotional expression\n"
            f"- The message is about personal matters or relationship topics\n"
            f"- The message can be answered from general knowledge\n"
            f"- The message is a simple greeting or farewell\n\n"
            f"Return ONLY \"yes\" or \"no\". No other text."
        )

        try:
            response = await self._generator.return_string(prompt)
            response = response.strip().lower()
            should = response.startswith("yes")
            logger.info(f"Search decision for '{last_content[:30]}...': {should}")
            return should
        except Exception as e:
            logger.error(f"Search decision failed: {e}")
            return False

    async def construct_query(self, memory: "Memory") -> str:
        """Use LLM to construct an optimized search query from conversation context.

        Returns:
            A search query string optimized for web search.
        """
        conversations = memory.short_term_memory[-4:]
        if not conversations:
            return ""

        _, conversations_str = memory.get_conversations_str_for_person(conversations)
        last_content = memory.get_last_content(conversations)

        prompt = (
            f"Based on the following conversation, construct a concise and effective "
            f"web search query to find relevant information.\n\n"
            f"Recent conversation: \"{conversations_str}\"\n"
            f"Latest message: \"{last_content}\"\n\n"
            f"Requirements:\n"
            f"- The query should be in the same language as the user's message\n"
            f"- Keep it concise (max 10 words)\n"
            f"- Focus on the key information need\n"
            f"- Make it suitable for a search engine\n\n"
            f"Return ONLY the search query, no other text or formatting."
        )

        try:
            query = await self._generator.return_string(prompt)
            query = query.strip().strip('"').strip("'")
            logger.info(f"Constructed search query: {query}")
            return query
        except Exception as e:
            logger.error(f"Query construction failed: {e}")
            # Fallback: use the last message as the query
            return memory.get_last_content(conversations)

    async def search(self, query: str) -> list[SearchResult]:
        """Perform a web search using the configured search API.

        Args:
            query: The search query string.

        Returns:
            A list of SearchResult objects.
        """
        if not query:
            return []

        logger.info(f"Performing web search: {query}")

        try:
            if self._search_api == "duckduckgo":
                return await self._search_duckduckgo(query)
            elif self._search_api == "bing":
                return await self._search_bing(query)
            elif self._search_api == "google":
                return await self._search_google(query)
            else:
                logger.warning(f"Unknown search API: {self._search_api}, using DuckDuckGo")
                return await self._search_duckduckgo(query)
        except Exception as e:
            logger.error(f"Search failed: {e}")
            return []

    async def _search_duckduckgo(self, query: str) -> list[SearchResult]:
        """Search using DuckDuckGo Instant Answer API (no key required)."""
        url = "https://api.duckduckgo.com/"
        params = {
            "q": query,
            "format": "json",
            "no_html": 1,
            "skip_disambig": 1,
        }

        try:
            response = requests.get(url, params=params, timeout=self._search_timeout)
            response.raise_for_status()
            data = response.json()

            results: list[SearchResult] = []

            # Abstract (direct answer)
            if data.get("Abstract"):
                results.append(SearchResult(
                    title=data.get("Heading", query),
                    snippet=data["Abstract"],
                    url=data.get("AbstractURL", ""),
                ))

            # Related topics
            for topic in data.get("RelatedTopics", [])[:self._max_results]:
                if isinstance(topic, dict) and topic.get("Text"):
                    results.append(SearchResult(
                        title=topic.get("FirstURL", "").split("/")[-1].replace("_", " ") if topic.get("FirstURL") else "",
                        snippet=topic["Text"],
                        url=topic.get("FirstURL", ""),
                    ))

            # If no results from instant answer, try web search scraping fallback
            if not results:
                results = await self._search_duckduckgo_html(query)

            return results[:self._max_results]

        except Exception as e:
            logger.error(f"DuckDuckGo search failed: {e}")
            return []

    async def _search_duckduckgo_html(self, query: str) -> list[SearchResult]:
        """Fallback: scrape DuckDuckGo HTML results."""
        url = "https://html.duckduckgo.com/html/"
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        }
        data = {"q": query}

        try:
            response = requests.post(url, data=data, headers=headers, timeout=self._search_timeout)
            response.raise_for_status()

            results: list[SearchResult] = []

            # Simple regex-based extraction
            # Find result blocks
            result_blocks = re.findall(
                r'<a[^>]*class="result__a"[^>]*href="([^"]*)"[^>]*>(.*?)</a>.*?'
                r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>',
                response.text,
                re.DOTALL,
            )

            for url_match, title_match, snippet_match in result_blocks[:self._max_results]:
                title = re.sub(r"<[^>]+>", "", title_match).strip()
                snippet = re.sub(r"<[^>]+>", "", snippet_match).strip()
                # Decode URL
                if "uddg=" in url_match:
                    url_parts = urllib.parse.parse_qs(urllib.parse.urlparse(url_match).query)
                    actual_url = url_parts.get("uddg", [url_match])[0]
                else:
                    actual_url = url_match

                if title and snippet:
                    results.append(SearchResult(
                        title=title,
                        snippet=snippet,
                        url=actual_url,
                    ))

            return results

        except Exception as e:
            logger.error(f"DuckDuckGo HTML search failed: {e}")
            return []

    async def _search_bing(self, query: str) -> list[SearchResult]:
        """Search using Bing Web Search API (requires API key)."""
        if not self._api_key:
            logger.warning("Bing API key not configured")
            return []

        url = "https://api.bing.microsoft.com/v7.0/search"
        headers = {"Ocp-Apim-Subscription-Key": self._api_key}
        params = {"q": query, "count": self._max_results, "mkt": "zh-CN"}

        try:
            response = requests.get(url, headers=headers, params=params, timeout=self._search_timeout)
            response.raise_for_status()
            data = response.json()

            results: list[SearchResult] = []
            for item in data.get("webPages", {}).get("value", [])[:self._max_results]:
                results.append(SearchResult(
                    title=item.get("name", ""),
                    snippet=item.get("snippet", ""),
                    url=item.get("url", ""),
                ))

            return results

        except Exception as e:
            logger.error(f"Bing search failed: {e}")
            return []

    async def _search_google(self, query: str) -> list[SearchResult]:
        """Search using Google Custom Search API (requires API key and CX)."""
        if not self._api_key:
            logger.warning("Google API key not configured")
            return []

        # Parse CX from api_key string (format: "key:cx" or just "key")
        api_key = self._api_key
        cx = ""
        if ":" in api_key:
            api_key, cx = api_key.split(":", 1)

        if not cx:
            logger.warning("Google Custom Search Engine ID (CX) not configured. "
                           "Format: api_key:cx_id")
            return []

        url = "https://www.googleapis.com/customsearch/v1"
        params = {
            "key": api_key,
            "cx": cx,
            "q": query,
            "num": self._max_results,
        }

        try:
            response = requests.get(url, params=params, timeout=self._search_timeout)
            response.raise_for_status()
            data = response.json()

            results: list[SearchResult] = []
            for item in data.get("items", [])[:self._max_results]:
                results.append(SearchResult(
                    title=item.get("title", ""),
                    snippet=item.get("snippet", ""),
                    url=item.get("link", ""),
                ))

            return results

        except Exception as e:
            logger.error(f"Google search failed: {e}")
            return []

    async def summarize_results(self, query: str, results: list[SearchResult]) -> str:
        """Use LLM to summarize search results into a concise context.

        Args:
            query: The original search query.
            results: List of search results to summarize.

        Returns:
            A concise summary of the search results.
        """
        if not results:
            return ""

        results_text = "\n".join([
            f"- {r.title}: {r.snippet}" for r in results
        ])

        prompt = (
            f"Summarize the following search results concisely in Chinese. "
            f"Focus on information relevant to the query: \"{query}\"\n\n"
            f"Search results:\n{results_text}\n\n"
            f"Requirements:\n"
            f"- Provide a concise summary in Chinese (max 100 characters)\n"
            f"- Focus on the most relevant and useful information\n"
            f"- Do not include URLs or source references\n"
            f"- Make it natural for conversation context\n\n"
            f"Return ONLY the summary, no other text."
        )

        try:
            summary = await self._generator.return_string(prompt)
            summary = summary.strip().strip('"').strip("'")
            logger.info(f"Search summary: {summary}")
            return summary
        except Exception as e:
            logger.error(f"Summary generation failed: {e}")
            # Fallback: use the first result's snippet
            if results:
                return results[0].snippet[:100]
            return ""

    async def search_and_summarize(self, memory: "Memory") -> str:
        """Full search pipeline: decide, construct query, search, summarize.

        This is the main entry point for the search system.
        Call this during the reply pipeline to automatically inject
        search context when needed.

        Args:
            memory: Current memory context.

        Returns:
            Search context string to inject into the prompt, or empty string.
        """
        if not self._enabled:
            return ""

        try:
            should = await self.should_search(memory)
            if not should:
                return ""

            query = await self.construct_query(memory)
            if not query:
                return ""

            results = await self.search(query)
            if not results:
                logger.info(f"No search results for: {query}")
                return ""

            summary = await self.summarize_results(query, results)
            if not summary:
                return ""

            # Record the search
            record = SearchRecord(
                query=query,
                results=results,
                summary=summary,
            )
            self._recent_searches.append(record)
            self._last_search_time = time.time()
            self._save_searches()

            return summary

        except Exception as e:
            logger.error(f"Search pipeline failed: {e}")
            return ""

    def get_search_context(self) -> str:
        """Get formatted search context for prompt injection.

        Returns the most recent search summary formatted for
        injection into the conversation prompt.
        """
        if not self._enabled or not self._recent_searches:
            return ""

        # Get the most recent unused search
        for search in reversed(self._recent_searches):
            if not search.used and search.summary:
                search.used = True
                self._save_searches()
                return (
                    f"[Reference Information] Based on web search for \"{search.query}\": "
                    f"{search.summary}"
                )

        return ""

    def get_display_search(self) -> str:
        """Get search info for display if display is enabled."""
        if not self._display_search or not self._enabled:
            return ""
        if self._recent_searches:
            last = self._recent_searches[-1]
            if not last.used:
                return f"【搜索：{last.query} → {last.summary[:50]}...】"
        return ""

    def clear_searches(self):
        """Clear all search records."""
        self._recent_searches = []
        self._last_search_time = 0.0
        self._save_searches()

    def set_jail_break(self, type: str, user_name: str):
        """Set jail break mode for the underlying generator."""
        self._generator.set_jail_break(type, user_name)
