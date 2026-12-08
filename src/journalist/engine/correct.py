"""Corrections (PRD §25; technical-discovery §7.3): a person names a claim that was wrong (amended or withdrawn) or a piece
of evidence that no longer holds, and the article is updated.

1. Code finds the affected claims (the target and every claim depending on it) and the sentences of the latest story
   version that map to them.
2. Code makes a new analysis version: the claims copied with the change applied (no model call), and runs the claim
   checks on it. Withdrawn evidence is marked so later analyses do not use it.
3. One model call (`correction` skill) rewrites only the affected sentences and writes the reader-facing notice. Every
   other sentence is copied unchanged by code; replacements for sentences that were not affected are ignored.
4. Code stores the new story version with the notice added to the earlier ones, runs the article checks, and moves the
   assignment to `corrected`, from where it goes to review and a person again.
"""

from dataclasses import dataclass
from datetime import date

import psycopg
from psycopg.types.json import Jsonb

from journalist import checks, llm, skills, workspace
from journalist.engine import story
from journalist.ids import new_id
from journalist.policy import EPISTEMIC_CLASSES, Policy
from journalist.radar.port import RadarClient

SKILL = "correction"


@dataclass
class Outcome:
    correction: dict
    story_version: dict
    claim_check_run: dict
    check_run: dict
    state: str


def correct(
    conn: psycopg.Connection,
    client: llm.ModelClient,
    radar: RadarClient | None,
    assignment_id: str,
    *,
    policy: Policy,
    default_model: str,
    actor: str,
    reason: str,
    claim: str | None = None,
    evidence: str | None = None,
    text: str | None = None,
    cls: str | None = None,
    withdraw: bool = False,
    skill: skills.Skill | None = None,
) -> Outcome:
    assignment = workspace.get_assignment(conn, assignment_id)
    if assignment is None:
        raise LookupError(f"no assignment {assignment_id}")
    if assignment["state"] == "closed":
        raise ValueError(f"assignment {assignment_id} is closed")
    if (claim is None) == (evidence is None):
        raise ValueError("a correction names a claim or a piece of evidence, not both")
    if not reason.strip() or not actor.strip():
        raise ValueError("a correction needs a reason and the person's name")
    if claim is not None and withdraw == bool(text or cls):
        raise ValueError("a claim correction either withdraws the claim or gives its corrected text or class")
    if cls is not None and cls not in EPISTEMIC_CLASSES:
        raise ValueError(f"class must be one of {', '.join(EPISTEMIC_CLASSES)}")
    version = workspace.get_story_version(conn, assignment_id)
    if version is None:
        raise ValueError(f"assignment {assignment_id} has no story to correct; before drafting, change claims by running analyse again")
    analysis = workspace.get_analysis(conn, assignment_id)
    if version["analysis_id"] != analysis["id"]:
        raise ValueError(f"story v{version['version']} was written from an older analysis than v{analysis['version']}; draft again first")

    current = {c["key"]: c for c in conn.execute("SELECT * FROM claim WHERE analysis_id = %s", (analysis["id"],)).fetchall()}
    if claim is not None:
        target = current.get(claim)
        if target is None:
            raise LookupError(f"no claim {claim} in analysis v{analysis['version']}")
        affected = workspace.affected_by_claim(conn, target["id"])
        change = {"withdraw": withdraw, "text": " ".join((text or "").split()), "class": cls or ""}
    else:
        ev = conn.execute("SELECT * FROM evidence WHERE id = %s AND assignment_id = %s", (evidence, assignment_id)).fetchone()
        if ev is None:
            raise LookupError(f"no evidence {evidence} in assignment {assignment_id}")
        if ev["withdrawn_reason"] is not None:
            raise ValueError(f"evidence {evidence} is already withdrawn")
        target = None
        affected = workspace.affected_by_evidence(conn, evidence)
        change = {"withdraw": True, "text": "", "class": ""}
    affected_ids = {c["id"] for c in affected}
    affected_sentences = [s["ordinal"] for s in version["sentences"] if affected_ids & set(s["claim_ids"])]

    correction_id = new_id("cor")
    new_analysis_id = _copy_analysis(conn, analysis, policy, correction_id=correction_id, reason=reason,
                                     claim=target, change=change, evidence=evidence)
    claim_run = checks.run(conn, assignment_id, policy=policy, radar=radar, analysis_id=new_analysis_id)
    after = {c["key"]: c for c in conn.execute("SELECT * FROM claim WHERE analysis_id = %s", (new_analysis_id,)).fetchall()}

    skill = skill or skills.load(SKILL)
    data = {
        "subject": assignment["subject"],
        "story": {"version": version["version"], "sentences": story.sentences_for_prompt(version)},
        "correction": {"target_kind": "claim" if claim else "evidence", "target": claim or evidence, "change": change, "reason": reason},
        "affected_claims": [
            {"key": c["key"], "distance": c["distance"], "before": {"text": c["text"], "class": c["epistemic_class"]},
             "after": {"text": after[c["key"]]["text"], "class": after[c["key"]]["epistemic_class"]} if c["key"] in after else None}
            for c in affected
        ],
        "affected_sentences": affected_sentences,
        "claims": [{"key": c["key"], "text": c["text"], "class": c["epistemic_class"], "attributed_to": c["attributed_to"],
                    "limitation": c["limitation"]} for c in after.values() if c["check_status"] == "passed"],
    }
    result = skills.run(conn, client, skill, policy, data, default_model=default_model, assignment_id=assignment_id)
    out = result.output
    rejected: list[dict] = []
    sentences = _splice(version, out["replacements"], set(affected_sentences), rejected)
    # Resolved against every claim of the new analysis, so a sentence left resting on a claim that now fails its checks
    # keeps the link and fails claim_checked, rather than silently losing it.
    sentences = story.resolve_claims(sentences, set(after), rejected)
    notices = list(version["corrections"]) + [{"correction_id": correction_id, "notice": " ".join(out["notice"].split()), "at": date.today().isoformat()}]

    with conn.transaction():
        conn.execute(
            """
            INSERT INTO correction (id, assignment_id, target_kind, target, change, reason, actor, from_analysis_id, to_analysis_id,
                                    from_story_version_id, affected_claims, affected_sentences)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (correction_id, assignment_id, "claim" if claim else "evidence", claim or evidence, Jsonb(change), reason, actor, analysis["id"],
             new_analysis_id, version["id"], Jsonb([{k: c[k] for k in ("key", "text", "distance")} for c in affected]),
             Jsonb(affected_sentences)),
        )
        version_id = story.store_version(
            conn, assignment_id, kind="correction", analysis_id=new_analysis_id, skill_ref=skill.ref, policy=policy,
            model_call_id=result.model_call_id, data=data, output=out, content_type=version["content_type"],
            story_brief=version["story_brief"], information_request=version["information_request"], sentences=sentences,
            corrections=notices, notes_for_reviewer=out["summary"], rejected=rejected, correction_id=correction_id,
            verification_mode=version["verification_mode"],
        )
        conn.execute("UPDATE correction SET to_story_version_id = %s WHERE id = %s", (version_id, correction_id))
    run = checks.run_story(conn, assignment_id, version_id, policy=policy)
    new = workspace.get_story_version(conn, assignment_id)
    workspace.transition(conn, assignment_id, policy.data["correction"]["next_state"],
                         f"correction {correction_id} by {actor} ({claim or evidence}): {len(affected)} claims, "
                         f"{len(affected_sentences)} sentences affected; story v{new['version']}", actor)
    return Outcome(correction=workspace.corrections(conn, assignment_id)[-1], story_version=new, claim_check_run=claim_run,
                   check_run=run, state=workspace.get_assignment(conn, assignment_id)["state"])


def _splice(version: dict, replacements: list[dict], affected: set[int], rejected: list[dict]) -> list[dict]:
    """The previous version's sentences with the affected ones replaced, every other one copied unchanged."""
    by_ordinal: dict[int, list[dict]] = {}
    for r in replacements:
        if r["sentence"] not in affected:
            rejected.append({"sentence": r["sentence"], "reason": "not an affected sentence; left unchanged"})
        elif r["sentence"] in by_ordinal:
            rejected.append({"sentence": r["sentence"], "reason": "replaced twice; the first replacement kept"})
        else:
            by_ordinal[r["sentence"]] = r["sentences"]
    out = []
    for s in version["sentences"]:
        new = by_ordinal.get(s["ordinal"])
        if new is None:
            out.append({k: s[k] for k in ("part", "paragraph", "kind", "text")} | {"claims": list(s["claims"])})
            continue
        if s["part"] == "headline" and len(new) != 1:
            rejected.append({"sentence": s["ordinal"], "reason": "the headline is replaced by exactly one sentence; left unchanged"})
            out.append({k: s[k] for k in ("part", "paragraph", "kind", "text")} | {"claims": list(s["claims"])})
            continue
        for n in new:
            text = " ".join(n["text"].split())
            if text:
                out.append({"part": s["part"], "paragraph": s["paragraph"], "kind": n["kind"], "text": text, "claims": list(n["claims"])})
            else:
                rejected.append({"sentence": s["ordinal"], "reason": "empty replacement sentence dropped"})
    return out


def _copy_analysis(conn, analysis: dict, policy: Policy, *, correction_id: str, reason: str, claim: dict | None, change: dict,
                   evidence: str | None) -> str:
    """A new analysis version with the claims, calculations, evidence links, dependencies and source relations of
    `analysis`, and the correction applied. Check statuses start unchecked."""
    old = analysis["id"]
    new = new_id("anl")
    dropped = claim["id"] if claim and change["withdraw"] else None
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO analysis (id, assignment_id, brief_id, version, skill, policy_version, model_call_id, input, output, summary,
                                  frameworks, contradictions, gaps, human_review_triggers, rejected)
            SELECT %s, assignment_id, brief_id, version + 1, %s, %s, NULL, %s, output, summary, frameworks, contradictions, gaps,
                   human_review_triggers, '[]' FROM analysis WHERE id = %s
            """,
            (new, f"correction:{correction_id}", policy.version,
             Jsonb({"copied_from": old, "correction": correction_id, "change": change, "claim": claim["key"] if claim else None,
                    "evidence": evidence, "reason": reason}), old),
        )
        claims = conn.execute("SELECT * FROM claim WHERE analysis_id = %s ORDER BY created_at, key", (old,)).fetchall()
        ids = {c["id"]: new_id("clm") for c in claims if c["id"] != dropped}
        calc_ids = {}
        for k in conn.execute("SELECT * FROM calculation WHERE analysis_id = %s ORDER BY key", (old,)).fetchall():
            calc_ids[k["id"]] = new_id("clc")
            inputs = [i | {"claim_id": ids.get(i["claim_id"])} for i in k["inputs"]]
            conn.execute(
                """
                INSERT INTO calculation (id, assignment_id, analysis_id, key, description, expression, inputs, result, decimals, unit)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (calc_ids[k["id"]], k["assignment_id"], new, k["key"], k["description"], k["expression"], Jsonb(inputs), k["result"],
                 k["decimals"], k["unit"]),
            )
        for c in claims:
            if c["id"] == dropped:
                continue
            amended = claim is not None and c["id"] == claim["id"]
            conn.execute(
                """
                INSERT INTO claim (id, assignment_id, analysis_id, key, text, epistemic_class, attributed_to, limitation, question_id,
                                   calculation_id, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (ids[c["id"]], c["assignment_id"], new, c["key"], (change["text"] or c["text"]) if amended else c["text"],
                 (change["class"] or c["epistemic_class"]) if amended else c["epistemic_class"], c["attributed_to"], c["limitation"],
                 c["question_id"], calc_ids.get(c["calculation_id"]), c["created_at"]),
            )
        for link in conn.execute(
            "SELECT ce.* FROM claim_evidence ce JOIN claim c ON c.id = ce.claim_id WHERE c.analysis_id = %s", (old,)
        ).fetchall():
            if link["claim_id"] in ids and link["evidence_id"] != evidence:
                conn.execute("INSERT INTO claim_evidence (claim_id, evidence_id, stance) VALUES (%s, %s, %s)",
                             (ids[link["claim_id"]], link["evidence_id"], link["stance"]))
        for dep in conn.execute(
            "SELECT cd.* FROM claim_dependency cd JOIN claim c ON c.id = cd.claim_id WHERE c.analysis_id = %s", (old,)
        ).fetchall():
            if dep["claim_id"] in ids and dep["depends_on_id"] in ids:
                conn.execute("INSERT INTO claim_dependency (claim_id, depends_on_id) VALUES (%s, %s)",
                             (ids[dep["claim_id"]], ids[dep["depends_on_id"]]))
        for rel in conn.execute("SELECT * FROM source_relation WHERE analysis_id = %s", (old,)).fetchall():
            conn.execute(
                "INSERT INTO source_relation (id, assignment_id, analysis_id, refs, relation, note) VALUES (%s, %s, %s, %s, %s, %s)",
                (new_id("rel"), rel["assignment_id"], new, Jsonb(rel["refs"]), rel["relation"], rel["note"]),
            )
        if evidence is not None:
            conn.execute("UPDATE evidence SET withdrawn_reason = %s WHERE id = %s", (f"correction {correction_id}: {reason}", evidence))
    return new
