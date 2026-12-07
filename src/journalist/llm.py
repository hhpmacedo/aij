"""The only module that talks to a model provider.

Stages call `call(...)`, which runs one request through a `ModelClient` and writes a `model_call` row
whether it succeeds or fails. A second provider is added by writing another `ModelClient`.
"""

import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

import anthropic
import psycopg

from journalist.ids import new_id

# USD per million tokens: (input, output, cache read). Cache writes bill at 1.25x input (5-minute TTL).
# Source: Anthropic first-party price list as of 2026-11-03. A model missing here is logged with cost NULL.
PRICES: dict[str, tuple[str, str, str]] = {
    "claude-opus-5-5": ("4.00", "20.00", "0.20"),
    "claude-sonnet-5-5": ("2.00", "10.00", "0.10"),
}
CACHE_WRITE_MULTIPLIER = Decimal("1.25")
# Hosted web search is billed per search on top of tokens: $10 per 1,000 searches (same price list).
WEB_SEARCH_USD = Decimal("0.01")


class ModelRefused(Exception):
    """The provider declined the request (after any fallback)."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    web_search_requests: int = 0


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class Completion:
    text: str
    data: Any                      # parsed JSON when a schema was given, else None
    tool_calls: list[ToolCall]
    stop_reason: str | None
    served_model: str
    usage: Usage
    request_id: str | None
    content: list[Any] = field(repr=False, default_factory=list)   # provider blocks, appended unchanged to the next request


class ModelClient(Protocol):
    provider: str

    def complete(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        schema: dict | None = None,
        effort: str = "medium",
        max_tokens: int = 16000,
    ) -> Completion: ...


class AnthropicClient:
    provider = "anthropic"

    def __init__(self, client: anthropic.Anthropic | None = None):
        self._client = client or anthropic.Anthropic()

    def complete(self, *, model, system, messages, tools=None, schema=None, effort="medium", max_tokens=16000) -> Completion:
        output_config: dict[str, Any] = {"effort": effort}
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        kwargs: dict[str, Any] = {}
        if tools:
            kwargs["tools"] = tools
        # Server-side fallback: if a safety classifier declines, the API re-runs the request on another model.
        response = self._client.beta.messages.create(
            model=model,
            max_tokens=max_tokens,
            # The system prompt (skill instructions, policy, examples) repeats across a research run: cache it.
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=messages,
            output_config=output_config,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            **kwargs,
        )
        if response.stop_reason == "refusal":
            category = response.stop_details.category if response.stop_details else None
            raise ModelRefused(f"refused (category: {category})")
        text = "".join(b.text for b in response.content if b.type == "text")
        if response.stop_reason == "max_tokens":
            raise RuntimeError(f"output truncated at max_tokens={max_tokens}")
        u = response.usage
        return Completion(
            text=text,
            data=json.loads(text) if schema is not None and response.stop_reason == "end_turn" else None,
            tool_calls=[ToolCall(b.id, b.name, b.input) for b in response.content if b.type == "tool_use"],
            stop_reason=response.stop_reason,
            served_model=response.model,
            usage=Usage(
                u.input_tokens or 0, u.output_tokens or 0, u.cache_creation_input_tokens or 0, u.cache_read_input_tokens or 0,
                getattr(getattr(u, "server_tool_use", None), "web_search_requests", 0) or 0,
            ),
            request_id=response._request_id,
            content=list(response.content),
        )


def cost_usd(model: str, usage: Usage) -> Decimal | None:
    price = PRICES.get(model)
    if price is None:
        return None
    p_in, p_out, p_read = (Decimal(p) for p in price)
    total = (
        usage.input_tokens * p_in
        + usage.output_tokens * p_out
        + usage.cache_read_tokens * p_read
        + usage.cache_write_tokens * p_in * CACHE_WRITE_MULTIPLIER
    )
    return (total / 1_000_000 + usage.web_search_requests * WEB_SEARCH_USD).quantize(Decimal("0.000001"))


def worst_case_output_usd(model: str, max_tokens: int) -> Decimal | None:
    """The most a request's output can cost: every allowed token billed at the output price."""
    price = PRICES.get(model)
    if price is None:
        return None
    return (max_tokens * Decimal(price[1]) / 1_000_000).quantize(Decimal("0.000001"))


def call(
    conn: psycopg.Connection,
    client: ModelClient,
    *,
    stage: str,
    model: str,
    system: str,
    messages: list[dict],
    assignment_id: str | None = None,
    call_id: str | None = None,
    **options: Any,
) -> Completion:
    """Run one model request and record it under `call_id` (generated if not given).
    The row is committed even when the request raises."""
    started = time.monotonic()
    completion: Completion | None = None
    error: str | None = None
    try:
        completion = client.complete(model=model, system=system, messages=messages, **options)
        return completion
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        usage = completion.usage if completion else Usage()
        served = completion.served_model if completion else None
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO model_call (id, assignment_id, stage, provider, model, served_model, input_tokens, output_tokens,
                                        cache_write_tokens, cache_read_tokens, web_search_requests, cost_usd, duration_ms, stop_reason, request_id, error)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    call_id or new_id("mc"), assignment_id, stage, client.provider, model, served,
                    usage.input_tokens, usage.output_tokens, usage.cache_write_tokens, usage.cache_read_tokens,
                    usage.web_search_requests, cost_usd(served, usage) if served else None,
                    int((time.monotonic() - started) * 1000),
                    completion.stop_reason if completion else None,
                    completion.request_id if completion else None,
                    error,
                ),
            )


def spend(conn: psycopg.Connection, assignment_id: str | None = None) -> dict:
    """Calls, tokens and cost, for one assignment or overall. `unpriced` counts calls whose cost is unknown."""
    return conn.execute(
        """
        SELECT count(*) AS calls, coalesce(sum(input_tokens + cache_write_tokens + cache_read_tokens), 0) AS prompt_tokens,
               coalesce(sum(output_tokens), 0) AS output_tokens, coalesce(sum(cost_usd), 0) AS cost_usd,
               count(*) FILTER (WHERE cost_usd IS NULL AND error IS NULL) AS unpriced,
               count(*) FILTER (WHERE error IS NOT NULL) AS failed
        FROM model_call WHERE %(a)s::text IS NULL OR assignment_id = %(a)s
        """,
        {"a": assignment_id},
    ).fetchone()
