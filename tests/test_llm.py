from decimal import Decimal

import pytest

from journalist import llm, workspace


class FakeClient:
    provider = "fake"

    def __init__(self, result):
        self.result = result
        self.seen = None

    def complete(self, **kwargs):
        self.seen = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def completion(model="claude-opus-5-5", usage=llm.Usage(1000, 500, 200, 4000)):
    return llm.Completion(text="ok", data=None, tool_calls=[], stop_reason="end_turn", served_model=model, usage=usage, request_id="req_1")


def test_cost_counts_input_output_cache_read_and_cache_write():
    # 1000*4 + 500*20 + 4000*0.20 + 200*4*1.25 = 4000 + 10000 + 800 + 1000 = 15800 per million
    assert llm.cost_usd("claude-opus-5-5", llm.Usage(1000, 500, 200, 4000)) == Decimal("0.015800")


def test_cost_is_unknown_for_a_model_without_a_price():
    assert llm.cost_usd("some-other-model", llm.Usage(1000, 500)) is None


def test_call_logs_tokens_cost_and_assignment(conn):
    a = workspace.create_assignment(conn, "x", actor="ana")
    client = FakeClient(completion())
    out = llm.call(conn, client, stage="triage", model="claude-opus-5-5", system="s", messages=[], assignment_id=a["id"], effort="low")
    assert out.text == "ok"
    assert client.seen["effort"] == "low"
    row = conn.execute("SELECT * FROM model_call").fetchone()
    assert (row["stage"], row["provider"], row["served_model"], row["request_id"], row["error"]) == ("triage", "fake", "claude-opus-5-5", "req_1", None)
    assert (row["input_tokens"], row["output_tokens"], row["cache_write_tokens"], row["cache_read_tokens"]) == (1000, 500, 200, 4000)
    assert row["cost_usd"] == Decimal("0.015800")
    assert llm.spend(conn, a["id"])["cost_usd"] == Decimal("0.015800")


def test_call_logs_a_failure_and_reraises(conn):
    with pytest.raises(llm.ModelRefused):
        llm.call(conn, FakeClient(llm.ModelRefused("refused (category: None)")), stage="draft", model="m", system="s", messages=[])
    row = conn.execute("SELECT * FROM model_call").fetchone()
    assert row["error"] == "ModelRefused: refused (category: None)"
    assert row["cost_usd"] is None
    assert llm.spend(conn) == {"calls": 1, "prompt_tokens": 0, "output_tokens": 0, "cost_usd": Decimal("0"), "unpriced": 0, "failed": 1}


def test_spend_reports_calls_served_by_an_unpriced_model(conn):
    llm.call(conn, FakeClient(completion(model="fallback-model")), stage="draft", model="claude-opus-5-5", system="s", messages=[])
    assert llm.spend(conn)["unpriced"] == 1
