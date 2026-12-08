"""Web search. Technical-discovery §4.1 left the provider open; the default is the model provider's hosted search
tool, because it needs no second account or key. Another provider is added by implementing `Searcher`.

Search only finds pages. Our own code fetches and archives them (D7), so evidence never rests on a search snippet.
"""

from dataclasses import dataclass
from typing import Any, Protocol

import psycopg

from journalist import llm
from journalist.ids import new_id


class SearchError(RuntimeError):
    pass


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str
    page_age: str | None = None


class Searcher(Protocol):
    def search(self, query: str) -> tuple[list[SearchResult], str | None]:
        """Results, and the id of the model call that produced them (None if no model was used)."""
        ...


SYSTEM = (
    "És um assistente de pesquisa. Faz exatamente uma pesquisa na web com a consulta indicada, tal como está, "
    "e responde apenas: feito. Não resumas os resultados."
)


class AnthropicSearch:
    """One logged model request with the hosted web search tool, limited to one search."""

    def __init__(self, conn: psycopg.Connection, client: llm.ModelClient, *, model: str, tool_type: str, effort: str,
                 max_tokens: int, max_results: int, assignment_id: str | None, before_call=None):
        self.conn, self.client, self.model, self.tool_type = conn, client, model, tool_type
        self.effort, self.max_tokens, self.max_results = effort, max_tokens, max_results
        self.assignment_id = assignment_id
        self.before_call = before_call          # e.g. the budget check; called with (model, max_tokens)

    def search(self, query: str) -> tuple[list[SearchResult], str | None]:
        if self.before_call:
            self.before_call(self.model, self.max_tokens)
        call_id = new_id("mc")
        completion = llm.call(
            self.conn, self.client, stage="search", model=self.model, assignment_id=self.assignment_id, call_id=call_id,
            system=SYSTEM, messages=[{"role": "user", "content": f"Consulta: {query}"}],
            tools=[{"type": self.tool_type, "name": "web_search", "max_uses": 1}],
            effort=self.effort, max_tokens=self.max_tokens,
        )
        return parse_results(completion.content)[: self.max_results], call_id


def parse_results(content: list[Any]) -> list[SearchResult]:
    """Results from the provider's `web_search_tool_result` blocks. An error block raises SearchError."""
    results: list[SearchResult] = []
    seen = set()
    for block in content:
        if _get(block, "type") != "web_search_tool_result":
            continue
        inner = _get(block, "content")
        if not isinstance(inner, list):          # an error is an object, success is a list
            raise SearchError(f"web search failed: {_get(inner, 'error_code') or inner}")
        for r in inner:
            url = _get(r, "url")
            if url and url not in seen:
                seen.add(url)
                results.append(SearchResult(url=url, title=_get(r, "title") or "", page_age=_get(r, "page_age")))
    return results


def _get(obj: Any, key: str) -> Any:
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)
