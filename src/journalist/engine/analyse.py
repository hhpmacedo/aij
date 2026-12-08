"""Analysis (PRD §12, §14.3, §15.2): turn the research record into claims, calculations and tested hypotheses,
then run the deterministic checks on them (technical-discovery §4.4).

One model call. Code resolves every reference the skill makes: evidence ids and claim and calculation keys that
do not exist are dropped from the claim that cites them, a dependency that would close a cycle is dropped, and
each calculation is computed here, so the stored result never comes from the model. Everything dropped or
corrected is recorded on the analysis (`rejected`). Whether a claim then has what its class requires is not
decided here: the checks say so, and their failures are shown to the skill if the analysis is run again.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import psycopg
from psycopg.types.json import Jsonb

from journalist import checks, llm, skills, workspace
from journalist.ids import new_id
from journalist.policy import Policy
from journalist.radar.port import RadarClient
from journalist.tools import calc

SKILL = "analysis"
ANALYSABLE = ("analysing", "verifying")


@dataclass
class Outcome:
    analysis: dict
    check_run: dict
    state: str


def analyse(
    conn: psycopg.Connection,
    client: llm.ModelClient,
    radar: RadarClient | None,
    assignment_id: str,
    *,
    policy: Policy,
    default_model: str,
    skill: skills.Skill | None = None,
) -> Outcome:
    """Write the next analysis version for a researched assignment, check it and move the assignment's state."""
    assignment = workspace.get_assignment(conn, assignment_id)
    if assignment is None:
        raise LookupError(f"no assignment {assignment_id}")
    if assignment["state"] not in ANALYSABLE:
        raise ValueError(f"assignment {assignment_id} is {assignment['state']}; analyse works from {', '.join(ANALYSABLE)} (run research first)")
    brief = workspace.get_brief(conn, assignment_id)
    if brief is None:
        raise ValueError(f"assignment {assignment_id} has no brief")
    skill = skill or skills.load(SKILL)
    previous = workspace.get_analysis(conn, assignment_id)
    data, evidence_ids = _input(conn, policy, assignment, brief, previous)

    result = skills.run(conn, client, skill, policy, data, default_model=default_model, assignment_id=assignment_id)
    out = result.output
    rejected: list[dict] = []
    max_claims = int(policy.data["analysis"]["max_claims"])
    claims_out = _unique(out["claims"], "claim", rejected)
    for c in claims_out[max_claims:]:
        rejected.append({"claim": c["key"], "reason": f"the policy allows {max_claims} claims"})
    claims_out = claims_out[:max_claims]
    claim_keys = {c["key"] for c in claims_out}
    q_by_ordinal = {q["ordinal"]: q for q in brief["questions"]}
    h_by_ordinal = {h["ordinal"]: h for h in brief["hypotheses"]}

    calculations = _calculations(_unique(out["calculations"], "calculation", rejected), claim_keys, rejected)
    claim_rows = []
    edges: set[tuple[str, str]] = set()      # (claim, depends on); a calculation's inputs first, then what the skill declared
    declared: list[tuple[str, list[str]]] = []
    for c in claims_out:
        cited: dict[str, str] = {}
        for e in c["evidence"]:
            if e["id"] not in evidence_ids:
                rejected.append({"claim": c["key"], "evidence": e["id"], "reason": "no such evidence in the input"})
            else:
                cited.setdefault(e["id"], e["stance"])
        calc_key = c["calculation"]
        if calc_key is not None and calc_key not in calculations:
            rejected.append({"claim": c["key"], "calculation": calc_key, "reason": "no such calculation, or it was rejected"})
            calc_key = None
        question = q_by_ordinal.get(c["question"]) if c["question"] is not None else None
        if c["question"] is not None and question is None:
            rejected.append({"claim": c["key"], "question": c["question"], "reason": "no such question"})
        declared.append((c["key"], list(dict.fromkeys(c["depends_on"]))))
        if calc_key:
            edges |= {(c["key"], i["claim"]) for i in calculations[calc_key]["inputs"] if i["claim"] != c["key"]}
        claim_rows.append((c, cited, calc_key, question))

    for key, deps in declared:
        for dep in deps:
            if dep == key or dep not in claim_keys:
                rejected.append({"claim": key, "depends_on": dep, "reason": "no such claim" if dep != key else "a claim cannot depend on itself"})
            elif _reaches(edges, dep, key):
                rejected.append({"claim": key, "depends_on": dep, "reason": "would make a dependency cycle"})
            else:
                edges.add((key, dep))

    triggers = [t for t in dict.fromkeys(out["human_review_triggers"]) if t in policy.triggers]
    for t in set(out["human_review_triggers"]) - set(policy.triggers):
        rejected.append({"human_review_trigger": t, "reason": "not a trigger in the policy"})
    if any(c["class"] == "contested" for c in claims_out) and "material_contradiction" in policy.triggers and "material_contradiction" not in triggers:
        triggers.append("material_contradiction")       # PRD §18.1: set by code whenever a claim is contested
    known_refs = {s["ref"] for s in data["sources"]}
    relations = []
    for rel in out["source_relations"]:
        refs = [r for r in dict.fromkeys(rel["refs"]) if r in known_refs]
        if len(refs) < 2:
            rejected.append({"source_relation": rel, "reason": "needs at least two refs from sources"})
        else:
            relations.append(rel | {"refs": refs})
    h_updates = []
    for h in out["hypotheses"]:
        if h["hypothesis"] not in h_by_ordinal:
            rejected.append({"hypothesis": h["hypothesis"], "reason": "no such hypothesis"})
        elif h["status"] in ("supported", "refuted") and not any(k in claim_keys for k in h["claims"]):
            rejected.append({"hypothesis": h["hypothesis"], "reason": f"{h['status']} without a claim that shows it; left as it was"})
        else:
            h_updates.append(h)

    version = (previous["version"] + 1) if previous else 1
    analysis_id = new_id("anl")
    claim_ids = {c["key"]: new_id("clm") for c in claims_out}
    calc_ids = {key: new_id("clc") for key in calculations}
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO analysis (id, assignment_id, brief_id, version, skill, policy_version, model_call_id, input, output,
                                  summary, frameworks, contradictions, gaps, human_review_triggers, rejected)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (analysis_id, assignment_id, brief["id"], version, skill.ref, policy.version, result.model_call_id, Jsonb(data),
             Jsonb(out), out["summary"], Jsonb(out["frameworks"]), Jsonb(out["contradictions"]), Jsonb(out["gaps"]),
             Jsonb(triggers), Jsonb(rejected)),
        )
        for key, k in calculations.items():
            inputs = [i | {"claim_id": claim_ids[i["claim"]]} for i in k["inputs"]]
            conn.execute(
                """
                INSERT INTO calculation (id, assignment_id, analysis_id, key, description, expression, inputs, result, decimals, unit)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (calc_ids[key], assignment_id, analysis_id, key, k["description"], k["expression"], Jsonb(inputs),
                 k["computed"], k["decimals"], k["unit"]),
            )
        for c, cited, calc_key, question in claim_rows:
            conn.execute(
                """
                INSERT INTO claim (id, assignment_id, analysis_id, key, text, epistemic_class, attributed_to, limitation,
                                   question_id, calculation_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (claim_ids[c["key"]], assignment_id, analysis_id, c["key"], c["text"], c["class"], c["attributed_to"],
                 c["limitation"], question["id"] if question else None, calc_ids[calc_key] if calc_key else None),
            )
            for evidence_id, stance in cited.items():
                conn.execute("INSERT INTO claim_evidence (claim_id, evidence_id, stance) VALUES (%s, %s, %s)",
                             (claim_ids[c["key"]], evidence_id, stance))
        for claim_key, dep in sorted(edges):
            conn.execute("INSERT INTO claim_dependency (claim_id, depends_on_id) VALUES (%s, %s)", (claim_ids[claim_key], claim_ids[dep]))
        for rel in relations:
            conn.execute(
                "INSERT INTO source_relation (id, assignment_id, analysis_id, refs, relation, note) VALUES (%s, %s, %s, %s, %s, %s)",
                (new_id("rel"), assignment_id, analysis_id, Jsonb(rel["refs"]), rel["relation"], rel["note"]),
            )
        for h in h_updates:
            conn.execute("UPDATE hypothesis SET status = %s, status_reason = %s, updated_at = now() WHERE id = %s",
                         (h["status"], h["reason"], h_by_ordinal[h["hypothesis"]]["id"]))
        if assignment["state"] != "verifying":
            workspace.transition(conn, assignment_id, "verifying", f"analysis v{version} ({analysis_id}): {len(claim_rows)} claims", skill.ref)

    run = verify(conn, assignment_id, policy=policy, radar=radar)
    return Outcome(analysis=workspace.get_analysis(conn, assignment_id), check_run=run,
                   state=workspace.get_assignment(conn, assignment_id)["state"])


def verify(conn: psycopg.Connection, assignment_id: str, *, policy: Policy, radar: RadarClient | None = None) -> dict:
    """Run the deterministic checks on the latest analysis. An assignment in `verifying` moves on by the policy."""
    run = checks.run(conn, assignment_id, policy=policy, radar=radar)
    assignment = workspace.get_assignment(conn, assignment_id)
    if assignment["state"] == "verifying":
        target = policy.data["checks"]["next_state"]["passed" if run["passed"] else "failed"]
        if target != "verifying":
            c = run["counts"]
            workspace.transition(conn, assignment_id, target,
                                 f"checks {run['id']}: {c['pass']} pass, {c['fail']} fail, {c['warn']} warn, {c['skip']} skip", "checks")
    return run


# --- Input -----------------------------------------------------------------------------------------------


def _input(conn, policy: Policy, assignment: dict, brief: dict, previous: dict | None) -> tuple[dict, set[str]]:
    aid = assignment["id"]
    limits = policy.data["analysis"]
    q_ordinal = {q["id"]: q["ordinal"] for q in brief["questions"]}
    h_ordinal = {h["id"]: h["ordinal"] for h in brief["hypotheses"]}
    rows = conn.execute(
        """
        SELECT e.id, e.question_id, e.hypothesis_id, e.stance, e.quote, e.note,
               coalesce(e.radar_ref, 'doc:' || e.source_document_id) AS ref
        FROM evidence e WHERE e.assignment_id = %s ORDER BY e.created_at DESC, e.id DESC LIMIT %s
        """,
        (aid, int(limits["max_evidence"])),
    ).fetchall()
    rows.reverse()
    docs = conn.execute(
        """
        SELECT 'doc:' || d.id AS ref, s.url, coalesce(s.title, '') AS title, coalesce(s.publisher, '') AS publisher,
               coalesce(s.kind, '') AS kind, coalesce(s.published_on, '') AS published_on, coalesce(s.relation, '') AS relation,
               coalesce(s.limitations, '') AS limitations
        FROM source_document d JOIN source s ON s.id = d.source_id WHERE s.assignment_id = %s ORDER BY d.created_at, d.id
        """,
        (aid,),
    ).fetchall()
    radar_refs = sorted({r["ref"] for r in rows if r["ref"].startswith("radar:")})
    sources = [dict(d) for d in docs] + [
        {"ref": ref, "url": "", "title": "", "publisher": "News Radar", "kind": "radar_record", "published_on": "", "relation": "",
         "limitations": ""}
        for ref in radar_refs
    ]
    run = conn.execute(
        "SELECT stop_reason, detail FROM research_run WHERE assignment_id = %s ORDER BY started_at DESC, id DESC LIMIT 1", (aid,)
    ).fetchone()
    data = {
        "subject": assignment["subject"],
        "main_question": brief["main_question"],
        "brief": {k: brief[k] for k in ("relevance", "known_facts", "unknowns", "limitations", "editorial_risks", "completion_criteria")},
        "questions": [{k: q[k] for k in ("ordinal", "text", "category", "priority", "status", "answer")} for q in brief["questions"]],
        "hypotheses": [{k: h[k] for k in ("ordinal", "statement", "status", "status_reason", "would_support", "would_refute")}
                       for h in brief["hypotheses"]],
        "sources": sources,
        "evidence": [
            {"id": r["id"], "question": q_ordinal.get(r["question_id"]), "hypothesis": h_ordinal.get(r["hypothesis_id"]), "ref": r["ref"],
             "stance": r["stance"], "quote": r["quote"][: int(limits["quote_chars"])], "note": r["note"]}
            for r in rows
        ],
        "research": {"stop_reason": (run and run["stop_reason"]) or "", "detail": (run and run["detail"]) or ""},
        "previous_analysis": _previous(conn, assignment["id"], previous),
        "limits": {"max_claims": int(limits["max_claims"])},
    }
    return data, {r["id"] for r in rows}


def _previous(conn, assignment_id: str, previous: dict | None) -> dict | None:
    if previous is None:
        return None
    run = conn.execute(
        "SELECT id FROM check_run WHERE analysis_id = %s ORDER BY created_at DESC, id DESC LIMIT 1", (previous["id"],)
    ).fetchone()
    failures = []
    if run:
        failures = [
            {"check": r["check_name"], "subject": r["subject"], "detail": r["detail"]}
            for r in workspace.get_check_run(conn, assignment_id, run["id"])["results"] if r["status"] == "fail"
        ]
    return {
        "version": previous["version"],
        "claims": [{"key": c["key"], "text": c["text"], "class": c["epistemic_class"]}
                   for c in workspace.claims(conn, assignment_id, previous["version"])],
        "check_failures": failures,
    }


# --- Resolving the output --------------------------------------------------------------------------------


def _unique(items: list[dict], what: str, rejected: list[dict]) -> list[dict]:
    seen, out = set(), []
    for item in items:
        if item["key"] in seen or not item["key"].strip():
            rejected.append({what: item["key"], "reason": "duplicate or empty key"})
        else:
            seen.add(item["key"])
            out.append(item)
    return out


def _calculations(items: list[dict], claim_keys: set[str], rejected: list[dict]) -> dict[str, dict]:
    """Calculations that can be computed, keyed, each with `computed` (the full result). The model's result is only
    compared: a difference is recorded and the computed value is kept."""
    out = {}
    for k in items:
        reason = None
        inputs: dict[str, Decimal] = {}
        for i in k["inputs"]:
            try:
                value = Decimal(i["value"])
            except InvalidOperation:
                reason = f"input {i['name']} value {i['value']!r} is not a number"
                break
            if not value.is_finite():
                reason = f"input {i['name']} is not finite"
            elif i["name"] in inputs:
                reason = f"input {i['name']} given twice"
            elif i["claim"] not in claim_keys:
                reason = f"input {i['name']} cites claim {i['claim']!r}, which does not exist"
            if reason:
                break
            inputs[i["name"]] = value
        if reason is None and not 0 <= k["decimals"] <= 12:
            reason = "decimals must be between 0 and 12"
        if reason is None:
            try:
                unused = set(inputs) - calc.names(k["expression"])
                computed = calc.evaluate(k["expression"], inputs)
                if unused:
                    reason = f"inputs not used by the expression: {sorted(unused)}"
            except calc.CalcError as exc:
                reason = str(exc)
        if reason:
            rejected.append({"calculation": k["key"], "reason": reason})
            continue
        try:
            stated = Decimal(k["result"])
        except InvalidOperation:
            stated = None
        if stated is None or calc.rounded(stated, k["decimals"]) != calc.rounded(computed, k["decimals"]):
            rejected.append({"calculation": k["key"], "reason": f"stated result {k['result']!r}, computed {calc.rounded(computed, k['decimals'])}; computed value kept"})
        out[k["key"]] = k | {"computed": computed}
    return out


def _reaches(edges: set[tuple[str, str]], start: str, target: str) -> bool:
    """True if `target` can be reached from `start` along dependency edges."""
    stack, seen = [start], set()
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack += [b for a, b in edges if a == node]
    return False
