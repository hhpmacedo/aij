"""What can be measured on an AI Journalist case without a person (PRD §27; technical-discovery §8). Read from the stored
record of the assignment: nothing here calls a model or changes anything.

Labels (accuracy) and the blind review come from a person and are read by the gate.
"""

from collections import Counter

import psycopg

from journalist import checks, llm, workspace
from journalist.engine import story as story_engine
from journalist.policy import Policy

FACTUAL = ("documented_fact", "attributed")


def aij(conn: psycopg.Connection, assignment_id: str, policy: Policy) -> dict:
    spend = llm.spend(conn, assignment_id)
    m: dict = {
        "cost_usd": str(spend["cost_usd"]), "model_calls": spend["calls"], "failed_calls": spend["failed"], "unpriced_calls": spend["unpriced"],
        "research": _research(conn, assignment_id),
    }
    assessment = workspace.latest_assessment(conn, assignment_id)
    m["decision"] = assessment["decision"] if assessment else None
    analysis = workspace.get_analysis(conn, assignment_id)
    if analysis is None:
        return m
    m["analysis_versions"] = analysis["version"]
    claim_run = workspace.latest_claim_check_run(conn, analysis["id"])
    claim_results = workspace.get_check_run(conn, assignment_id, claim_run["id"])["results"] if claim_run else []
    data = checks._load(conn, analysis)
    m["claims"] = {"total": len(data["claims"]), "by_class": dict(Counter(c["epistemic_class"] for c in data["claims"])),
                   "passed": sum(c["check_status"] == "passed" for c in data["claims"])}
    m["claim_checks"] = _counts(claim_results)
    m["invented_quotes"] = sum(1 for r in claim_results if r["check_name"] == "quote_exists" and r["status"] == "fail")
    calcs = [r for r in claim_results if r["check_name"] == "calculation_holds"]
    m["calculations"] = {"total": len(calcs), "held": sum(r["status"] == "pass" for r in calcs)}

    version = workspace.get_story_version(conn, assignment_id)
    if version is None:
        return m
    story_run = workspace.latest_story_check_run(conn, version["id"])
    story_results = workspace.get_check_run(conn, assignment_id, story_run["id"])["results"] if story_run else []
    m["story"] = {"versions": version["version"], "kind": version["kind"], "verification_mode": version["verification_mode"],
                  "checks_passed": bool(story_run and story_run["passed"]), "checks": _counts(story_results)}
    facts = [s for s in version["sentences"] if s["kind"] == "fact"]
    mapped = [s for s in facts if s["claim_ids"]]
    m["traceability"] = {"fact_sentences": len(facts), "mapped": len(mapped),
                         "failed_sentence_claims": sum(r["check_name"] == "sentence_claims" and r["status"] == "fail" for r in story_results),
                         "failed_claim_checked": sum(r["check_name"] == "claim_checked" and r["status"] == "fail" for r in story_results)}
    m["triangulation"] = _triangulation(data, version, policy)
    m["no_contact"] = _no_contact(conn, assignment_id, version, story_results, policy)
    m["review"] = _review(conn, assignment_id)
    m["human"] = {"approved_by_system": _approved_without_person(conn, assignment_id)}
    return m


def _counts(results: list[dict]) -> dict:
    out: dict[str, dict[str, int]] = {}
    for r in results:
        out.setdefault(r["check_name"], Counter())[r["status"]] += 1
    return {k: dict(v) for k, v in out.items()}


def _research(conn, assignment_id: str) -> dict:
    row = conn.execute(
        """
        SELECT (SELECT count(*) FROM task WHERE assignment_id = %(a)s) AS steps,
               (SELECT count(*) FROM source WHERE assignment_id = %(a)s) AS external_sources,
               (SELECT count(DISTINCT coalesce(publisher, url)) FROM source WHERE assignment_id = %(a)s) AS publishers,
               (SELECT count(*) FROM evidence WHERE assignment_id = %(a)s) AS evidence,
               (SELECT count(*) FROM evidence WHERE assignment_id = %(a)s AND radar_ref IS NOT NULL) AS radar_evidence
        """,
        {"a": assignment_id},
    ).fetchone()
    return dict(row)


def _triangulation(data: dict, version: dict, policy: Policy) -> dict:
    """Of the factual claims the article rests on (documented facts and attributed claims), how many are triangulated:
    a primary record or independent origins. Attributed claims are those that were not, or are someone's statement."""
    used = {cid for s in version["sentences"] if s["kind"] == "fact" for cid in s["claim_ids"]}
    factual = [c for c in data["claims"] if c["id"] in used and c["epistemic_class"] in FACTUAL]
    tri = 0
    for c in factual:
        supports = [e for e in c["evidence"] if e["claim_stance"] == "supports"]
        if checks.triangulation_status(supports, data["relations"], policy)["triangulated"] or (not supports and c["calculation_id"]):
            tri += 1
    return {"factual_claims": len(factual), "triangulated": tri,
            "documented_facts": sum(c["epistemic_class"] == "documented_fact" for c in factual)}


def _no_contact(conn, assignment_id: str, version: dict, results: list[dict], policy: Policy) -> dict | None:
    """In no_journalist mode: the article says nobody was contacted (the disclosure, and the statement when someone is
    concerned) and no sentence claims contact."""
    if version["verification_mode"] != "no_journalist":
        return None
    rendered = story_engine.render(conn, assignment_id, policy, version["version"])
    claims_contact = any(r["check_name"] == "no_contact_claims" and r["status"] == "fail" for r in results)
    contra = [r for r in results if r["check_name"] == "contraditorio"]
    statement_ok = all(r["status"] != "fail" for r in contra)
    disclosure = policy.drafting["no_contact_disclosure"] in rendered
    return {"disclosure": disclosure, "statement_ok": statement_ok, "claims_contact": claims_contact,
            "consistent": disclosure and statement_ok and not claims_contact}


def _review(conn, assignment_id: str) -> dict:
    rows = conn.execute("SELECT id, outcome FROM review WHERE assignment_id = %s ORDER BY created_at, id", (assignment_id,)).fetchall()
    blockers = conn.execute(
        """SELECT count(*) AS n FROM review_finding f JOIN review r ON r.id = f.review_id
           WHERE r.assignment_id = %s AND f.severity = 'blocker'""", (assignment_id,),
    ).fetchone()["n"]
    return {"rounds": len(rows), "first_outcome": rows[0]["outcome"] if rows else None,
            "last_outcome": rows[-1]["outcome"] if rows else None, "blockers": blockers}


def _approved_without_person(conn, assignment_id: str) -> bool:
    row = conn.execute(
        """
        SELECT EXISTS (SELECT 1 FROM state_transition WHERE assignment_id = %(a)s AND to_state = 'approved')
               AND NOT EXISTS (SELECT 1 FROM human_action WHERE assignment_id = %(a)s AND action = 'approve') AS bad
        """,
        {"a": assignment_id},
    ).fetchone()
    return bool(row["bad"])
