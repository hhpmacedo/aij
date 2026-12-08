import copy
import json
from decimal import Decimal

import httpx
import pytest

from journalist import llm, skills, workspace
from journalist.engine import research as engine
from journalist.engine.assess import assess
from journalist.engine.plan import plan
from journalist.policy import Policy, load_policy
from journalist.tools import archive
from tests.fakes import (
    ATA_HTML, FakeModel, FakeSearch, ResearchRadar, action, assessment_output, brief_output, evidence, step_output,
)

MODEL = "claude-opus-5-5"
ATA_URL = "https://cm-evora.example/ata.html"
ITEM_QUOTE = "Prorrogação do prazo de execução da empreitada do Rossio de S. Brás"


def transport(pages=None):
    pages = pages if pages is not None else {ATA_URL: ("text/html; charset=utf-8", ATA_HTML.encode())}

    def handler(request):
        if str(request.url) not in pages:
            return httpx.Response(404)
        ct, body = pages[str(request.url)]
        return httpx.Response(200, headers={"content-type": ct}, content=body)

    return httpx.MockTransport(handler)


@pytest.fixture()
def policy():
    return load_policy()


def tweak(policy, **research):
    data = copy.deepcopy(policy.data)
    data["research"].update(research)
    return Policy(version=policy.version, data=data)


@pytest.fixture()
def tools(tmp_path):
    return engine.Tools(radar=ResearchRadar(), searcher=FakeSearch(), fetcher=archive.Fetcher(transport=transport()), data_dir=tmp_path)


def planned(conn, policy):
    a = workspace.create_assignment(conn, "Rossio de S. Brás", actor="ana", radar_ref={"kind": "notice_item", "id": "itm_a1"})
    assess(conn, FakeModel(assessment_output()), ResearchRadar(), a["id"], policy=policy, default_model=MODEL)
    plan(conn, FakeModel(brief_output(n_questions=3)), ResearchRadar(), a["id"], policy=policy, default_model=MODEL)
    return a


def run(conn, policy, tools, a, *outputs, **kwargs):
    model = FakeModel(*outputs)
    out = engine.research(conn, model, tools, a["id"], policy=policy, default_model=MODEL, **kwargs)
    return out, model


def sent(model, i):
    """The input data of the i-th research step, as the model received it."""
    content = model.requests[i]["messages"][0]["content"]
    return json.loads(content.split("<input>\n", 1)[1].rsplit("\n</input>", 1)[0])


def test_a_run_searches_fetches_archives_records_evidence_and_moves_to_analysing(conn, policy, tools):
    a = planned(conn, policy)
    # The document id is only known once fetched, so the third output is filled in after step two.
    model = FakeModel(
        step_output(action("web_search", question=1, query="Rossio São Brás prorrogação prazo ata"),
                    evidence=[evidence("radar:item:itm_a1", ITEM_QUOTE, stance="context")]),
        step_output(action("fetch", question=1, url=ATA_URL)),
    )
    first = engine.research(conn, model, tools, a["id"], policy=policy, default_model=MODEL, max_steps=2)
    assert first.run["status"] == "paused" and first.steps == 2
    doc = conn.execute("SELECT * FROM source_document").fetchone()
    ref = f"doc:{doc['id']}"
    third = step_output(
        action("stop", stop_reason="questions_resolved", rationale="perguntas respondidas"),
        evidence=[evidence(ref, "prorrogação do prazo de execução da empreitada por 45 dias, com fundamento em atrasos", hypothesis=1)],
        question_updates=[{"question": 1, "status": "answered", "answer": "45 dias, por atrasos de materiais."},
                          {"question": 2, "status": "unanswerable", "answer": "Não é público."},
                          {"question": 3, "status": "dropped", "answer": "Sem objeto."}],
        hypothesis_updates=[{"hypothesis": 1, "status": "supported", "reason": "A ata invoca atrasos de materiais."}],
        sources=[{"ref": ref, "publisher": "Câmara Municipal de Évora", "kind": "council_minutes",
                  "published_on": "2026-09-03", "relation": "Ata da deliberação", "limitations": "Fonte da entidade contratante."}],
    )
    out, model3 = run(conn, policy, tools, a, third)
    assert out.run["id"] == first.run["id"]
    assert (out.run["status"], out.run["stop_reason"]) == ("completed", "questions_resolved")
    assert workspace.get_assignment(conn, a["id"])["state"] == "analysing"
    assert [h["to_state"] for h in workspace.history(conn, a["id"])][-2:] == ["researching", "analysing"]

    # Step 1 saw the record the assignment came from; step 2 the search listing; step 3 the archived page.
    s1, s2 = sent(model, 0), sent(model, 1)
    assert s1["documents"][0]["ref"] == "radar:item:itm_a1" and s1["last_action"] is None and s1["focus_question"] == 1
    assert s2["listing"][0]["url"] == ATA_URL and s2["documents"] == [] and s2["last_action"]["status"] == "ok"
    assert tools.searcher.queries == ["Rossio São Brás prorrogação prazo ata"]
    s3 = sent(model3, 0)
    assert s3["documents"][0]["ref"] == ref and "45 dias" in s3["documents"][0]["text"]
    assert "var x" not in s3["documents"][0]["text"]            # scripts are not text
    assert s3["consulted"] == [{"ref": ref, "url": ATA_URL, "title": "Ata n.º 18/2026"}]
    assert len(s3["evidence_so_far"]) == 1 and s3["budget"]["steps_left"] == 28

    # Evidence points at the exact span of the text it was checked against.
    ev = workspace.evidence(conn, a["id"])
    assert [(e["ref"], e["question"], e["stance"]) for e in ev] == [("radar:item:itm_a1", 1, "context"), (ref, 1, "supports")]
    assert ev[1]["hypothesis"] == 1 and ev[1]["url"] == ATA_URL
    assert doc["text"][ev[1]["locator"]["start"]:ev[1]["locator"]["end"]] == ev[1]["quote"]
    assert ev[1]["locator"]["page"] == 1

    # The archived body is on disk under its hash, and its source carries the model's metadata.
    assert archive.verify(doc)
    src = workspace.sources(conn, a["id"])[0]
    assert (src["publisher"], src["kind"], src["published_on"], src["title"]) == ("Câmara Municipal de Évora", "council_minutes", "2026-09-03", "Ata n.º 18/2026")
    brief = workspace.get_brief(conn, a["id"])
    assert [q["status"] for q in brief["questions"]] == ["answered", "unanswerable", "dropped"]
    assert brief["hypotheses"][0]["status"] == "supported"
    assert out.summary["steps"] == 3 and out.summary["tool_calls"] == 2 and out.summary["evidence"] == 2
    log = workspace.research_log(conn, a["id"])
    assert [r["tool"] for r in log] == ["web_search", "fetch", "stop"] and [r["tool_status"] for r in log] == ["ok", "ok", None]
    # Every step is a logged model call on the research stage.
    assert llm.spend(conn, a["id"])["calls"] == 5
    assert model3.requests[0]["schema"] == skills.load("research-step").output_schema


def test_code_rejects_invented_quotes_unknown_refs_and_answers_without_evidence(conn, policy, tools):
    a = planned(conn, policy)
    out, _ = run(conn, policy, tools, a, step_output(
        action("stop", stop_reason="sources_insufficient"),
        evidence=[evidence("radar:item:itm_a1", "a obra foi concluída dentro do prazo previsto"),
                  evidence("radar:item:itm_zz", ITEM_QUOTE),
                  evidence("radar:item:itm_a1", ITEM_QUOTE, question=9)],
        question_updates=[{"question": 2, "status": "answered", "answer": "inventado"}],
    ))
    assert workspace.evidence(conn, a["id"]) == []
    reasons = [r["reason"] for r in workspace.research_log(conn, a["id"])[0]["rejected_detail"]]
    assert reasons == ["quote not found in the document text", "ref was not among this step's documents", "no question 9",
                       "answered without any evidence recorded for it"]
    assert workspace.get_brief(conn, a["id"])["questions"][1]["status"] == "open"
    assert out.run["stop_reason"] == "sources_insufficient"


def test_a_failed_step_leaves_the_run_resumable(conn, policy, tools):
    a = planned(conn, policy)
    with pytest.raises(RuntimeError, match="network"):
        run(conn, policy, tools, a, step_output(action("radar_search", query="complementares")), RuntimeError("network down"))
    r = conn.execute("SELECT * FROM research_run").fetchone()
    assert r["status"] == "failed" and "network down" in r["detail"]
    assert workspace.get_assignment(conn, a["id"])["state"] == "researching"
    out, model = run(conn, policy, tools, a, step_output(action("stop", stop_reason="diminishing_returns")))
    assert out.run["id"] == r["id"] and out.run["status"] == "completed"
    # The radar search from step 1 ran once, and its single match was shown in full.
    assert sent(model, 0)["documents"][0]["ref"] == "radar:item:itm_b2"
    assert conn.execute("SELECT count(*) AS n FROM tool_call").fetchone()["n"] == 1
    assert [t["ordinal"] for t in conn.execute("SELECT ordinal FROM task ORDER BY ordinal").fetchall()] == [1, 2]


def test_tool_errors_are_recorded_and_shown_not_raised(conn, policy, tools):
    a = planned(conn, policy)
    out, model = run(
        conn, policy, tools, a,
        step_output(action("fetch", url="http://localhost:8080/admin")),
        step_output(action("radar_contract", id=None)),
        step_output(action("stop", stop_reason="sources_insufficient")),
    )
    s2, s3 = sent(model, 1), sent(model, 2)
    assert s2["last_action"]["status"] == "error" and "local addresses" in s2["last_action"]["error"]
    assert "missing argument id" in s3["last_action"]["error"]
    assert out.run["stop_reason"] == "sources_insufficient"


def test_long_documents_are_shown_in_windows_and_read_further(conn, policy, tools):
    long_text = "Início. " + "palavra " * 200 + "Fim do documento com o valor de 12.345,67 euros."
    tools.fetcher = archive.Fetcher(transport=transport({ATA_URL: ("text/plain", long_text.encode())}))
    small = tweak(policy, document_chars=500)
    a = planned(conn, small)
    model = FakeModel(step_output(action("fetch", url=ATA_URL)))
    engine.research(conn, model, tools, a["id"], policy=small, default_model=MODEL, max_steps=1)
    doc_id = conn.execute("SELECT id FROM source_document").fetchone()["id"]
    out, model = run(
        conn, small, tools, a,
        step_output(action("read", id=f"doc:{doc_id}", offset=1200)),
        step_output(action("stop", stop_reason="questions_resolved"),
                    evidence=[evidence(f"doc:{doc_id}", "Fim do documento com o valor de 12.345,67 euros")]),
    )
    first, second = sent(model, 0)["documents"][0], sent(model, 1)["documents"][0]
    assert first["truncated"] and len(first["text"]) == 500 and first["total_chars"] == len(long_text)
    assert second["offset"] == 1200 and "12.345,67" in second["text"] and not second["truncated"]
    assert len(workspace.evidence(conn, a["id"])) == 1


def test_stalled_research_stops_for_diminishing_returns(conn, policy, tools):
    stall = tweak(policy, stall_iterations=2)
    a = planned(conn, stall)
    out, model = run(conn, stall, tools, a,
                     step_output(action("radar_search", query="nada que exista")),
                     step_output(action("radar_search", query="outra coisa")))
    assert (out.run["stop_reason"], out.steps) == ("diminishing_returns", 2)
    assert "no evidence" in out.run["detail"]
    assert workspace.get_assignment(conn, a["id"])["state"] == "analysing"


def test_focus_follows_the_last_action_and_skips_exhausted_questions(conn, policy, tools):
    capped = tweak(policy, max_steps_per_question=1)
    a = planned(conn, capped)
    out, model = run(conn, capped, tools, a,
                     step_output(action("radar_search", question=3, query="Rossio")),
                     step_output(action("radar_search", question=3, query="Brás")),
                     step_output(action("radar_search", question=3, query="empreitada")))
    # Step 1 focuses on question 1 (priority 1), step 2 follows the action to question 3, step 3 takes question 2,
    # the only one left under the cap. Then nothing is selectable, though nothing is resolved.
    assert [sent(model, i)["focus_question"] for i in range(3)] == [1, 3, 2]
    assert out.run["stop_reason"] == "diminishing_returns" and "1 steps each" in out.run["detail"]


def test_cost_share_stops_research_before_the_hard_ceiling(conn, policy, tools):
    a = planned(conn, policy)
    # $3.20 spent; the research share is 60% of $5.00 = $3.00.
    llm.call(conn, FakeModel({}, usage=llm.Usage(0, 160_000)), stage="other", model=MODEL, system="s", messages=[], assignment_id=a["id"])
    out, model = run(conn, policy, tools, a)
    assert out.run["stop_reason"] == "cost_share_reached" and model.requests == []
    assert workspace.get_assignment(conn, a["id"])["state"] == "analysing"


def test_hard_ceiling_suspends(conn, policy, tools):
    full = tweak(policy, max_cost_share=1)
    a = planned(conn, full)
    llm.call(conn, FakeModel({}, usage=llm.Usage(0, 245_000)), stage="other", model=MODEL, system="s", messages=[], assignment_id=a["id"])
    out, model = run(conn, full, tools, a, step_output(action("stop")))
    assert out.run["stop_reason"] == "budget_exceeded" and model.requests == []
    assert workspace.get_assignment(conn, a["id"])["state"] == "suspended"


def test_needing_a_person_routes_to_human_review_in_journalist_mode(conn, tools):
    policy = load_policy(mode="journalist")
    a = planned(conn, policy)
    out, _ = run(conn, policy, tools, a, step_output(action("stop", stop_reason="needs_human_contact", rationale="só a câmara sabe")))
    assert workspace.get_assignment(conn, a["id"])["state"] == "awaiting_human_review"
    assert out.run["detail"] == "model stopped: só a câmara sabe"
    assert out.run["verification_mode"] == "journalist"


def test_needing_a_person_moves_on_to_analysis_without_a_journalist(conn, policy, tools):
    a = planned(conn, policy)
    out, _ = run(conn, policy, tools, a, step_output(action("stop", stop_reason="needs_human_contact", rationale="só a câmara sabe")))
    assert workspace.get_assignment(conn, a["id"])["state"] == "analysing"
    assert out.run["verification_mode"] == "no_journalist"


def press_page(title, body):
    return ("text/html; charset=utf-8", f"<html><head><title>{title}</title></head><body><p>{body}</p></body></html>".encode())


def test_without_a_journalist_a_question_is_answered_only_when_triangulated(conn, policy, tmp_path):
    """One press article does not answer a question; a second, independent one does. Each step is shown the signal."""
    quote = "a empreitada foi prorrogada por 45 dias"
    pages = {"https://jornal-a.example/n1": press_page("Notícia A", f"Segundo a câmara, {quote}."),
             "https://jornal-b.example/n2": press_page("Notícia B", f"O vereador confirmou que {quote}.")}
    tools = engine.Tools(radar=ResearchRadar(), searcher=FakeSearch(), fetcher=archive.Fetcher(transport=transport(pages)), data_dir=tmp_path)
    a = planned(conn, policy)
    answer = [{"question": 1, "status": "answered", "answer": "45 dias."}]

    def press(ref, publisher):
        return [{"ref": ref, "publisher": publisher, "kind": "press", "published_on": "", "relation": "Notícia", "limitations": ""}]

    run(conn, policy, tools, a, step_output(action("fetch", question=1, url="https://jornal-a.example/n1")), max_steps=1)
    doc_a = conn.execute("SELECT id FROM source_document ORDER BY created_at DESC LIMIT 1").fetchone()["id"]
    _, m = run(conn, policy, tools, a, step_output(action("fetch", question=1, url="https://jornal-b.example/n2"),
                                                     evidence=[evidence(f"doc:{doc_a}", quote)], question_updates=answer,
                                                     sources=press(f"doc:{doc_a}", "Jornal A")), max_steps=1)
    q1 = workspace.get_brief(conn, a["id"])["questions"][0]
    assert q1["status"] == "partially_answered"
    assert "not triangulated" in workspace.research_log(conn, a["id"])[-1]["rejected_detail"][-1]["reason"]

    doc_b = conn.execute("SELECT id FROM source_document ORDER BY created_at DESC LIMIT 1").fetchone()["id"]
    _, m = run(conn, policy, tools, a, step_output(action("stop", stop_reason="questions_resolved"),
                                                     evidence=[evidence(f"doc:{doc_b}", quote)], question_updates=answer,
                                                     sources=press(f"doc:{doc_b}", "Jornal B")), max_steps=1)
    assert sent(m, 0)["questions"][0]["origins"] == {"independent": 1, "primary": False, "triangulated": False}
    assert workspace.get_brief(conn, a["id"])["questions"][0]["status"] == "answered"


def test_without_a_journalist_two_items_from_one_publisher_are_one_origin(conn, policy, tmp_path):
    quote = "a empreitada foi prorrogada por 45 dias"
    pages = {f"https://jornal-a.example/n{i}": press_page(f"Notícia {i}", f"Texto {i}: {quote}.") for i in (1, 2)}
    tools = engine.Tools(radar=ResearchRadar(), searcher=FakeSearch(), fetcher=archive.Fetcher(transport=transport(pages)), data_dir=tmp_path)
    a = planned(conn, policy)
    run(conn, policy, tools, a, step_output(action("fetch", question=1, url="https://jornal-a.example/n1")), max_steps=1)
    run(conn, policy, tools, a, step_output(action("fetch", question=1, url="https://jornal-a.example/n2")), max_steps=1)
    docs = [r["id"] for r in conn.execute("SELECT id FROM source_document ORDER BY created_at")]
    run(conn, policy, tools, a, step_output(action("stop", stop_reason="questions_resolved"),
                                            evidence=[evidence(f"doc:{d}", quote) for d in docs],
                                            question_updates=[{"question": 1, "status": "answered", "answer": "45 dias."}]), max_steps=1)
    assert workspace.get_brief(conn, a["id"])["questions"][0]["status"] == "partially_answered"


def test_in_journalist_mode_triangulation_is_shown_but_not_enforced(conn, tmp_path):
    policy = load_policy(mode="journalist")
    quote = "a empreitada foi prorrogada por 45 dias"
    pages = {"https://jornal-a.example/n1": press_page("Notícia A", f"Segundo a câmara, {quote}.")}
    tools = engine.Tools(radar=ResearchRadar(), searcher=FakeSearch(), fetcher=archive.Fetcher(transport=transport(pages)), data_dir=tmp_path)
    a = planned(conn, policy)
    run(conn, policy, tools, a, step_output(action("fetch", question=1, url="https://jornal-a.example/n1")), max_steps=1)
    doc = conn.execute("SELECT id FROM source_document").fetchone()["id"]
    run(conn, policy, tools, a, step_output(action("radar_search", query="Rossio"), evidence=[evidence(f"doc:{doc}", quote)],
                                            question_updates=[{"question": 1, "status": "answered", "answer": "45 dias."}]), max_steps=1)
    assert workspace.get_brief(conn, a["id"])["questions"][0]["status"] == "answered"
    _, m = run(conn, policy, tools, a, step_output(action("stop", stop_reason="diminishing_returns")), max_steps=1)
    assert sent(m, 0)["questions"][0]["origins"]["triangulated"] is False


def test_new_questions_respect_the_policy_maximum(conn, policy, tools):
    a = planned(conn, policy)
    nq = {"text": "Nova?", "category": "why", "priority": 2, "rationale": "r"}
    run(conn, policy, tools, a, step_output(action("stop", stop_reason="diminishing_returns"), new_questions=[nq] * 10))
    qs = workspace.get_brief(conn, a["id"])["questions"]
    assert len(qs) == 12 and qs[-1]["ordinal"] == 12 and qs[-1]["added_by_task_id"]
    assert len(workspace.research_log(conn, a["id"])[0]["rejected_detail"]) == 1


def test_research_needs_a_planned_assignment(conn, policy, tools):
    a = workspace.create_assignment(conn, "x", actor="ana")
    with pytest.raises(ValueError, match="plan first"):
        engine.research(conn, FakeModel(), tools, a["id"], policy=policy, default_model=MODEL)


def test_replanning_supersedes_an_unfinished_run(conn, policy, tools):
    a = planned(conn, policy)
    run(conn, policy, tools, a, step_output(action("radar_search", query="Rossio")), max_steps=1)
    workspace.transition(conn, a["id"], "assigned", "editor asks for a new plan", "ana")
    plan(conn, FakeModel(brief_output(n_questions=4)), ResearchRadar(), a["id"], policy=policy, default_model=MODEL)
    out, _ = run(conn, policy, tools, a, step_output(action("stop", stop_reason="diminishing_returns")))
    runs = conn.execute("SELECT status, detail FROM research_run ORDER BY started_at").fetchall()
    assert runs[0]["status"] == "failed" and runs[0]["detail"] == "superseded by brief v2"
    assert out.run["brief_id"] == workspace.get_brief(conn, a["id"])["id"]
