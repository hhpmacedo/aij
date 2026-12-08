"""Drafting (PRD §16): write the article from the checked claims, as sentences mapped to claims, then run the
article-level checks (technical-discovery §4.4).

One model call (`editorial-writing` skill). Code flattens the output into sentences in reading order, drops claim keys
that do not name a checked claim, adds the contraditório statement when there is an information request (the agent never
contacts anyone, so the wording is the policy's, not the model's; in no_journalist mode it says those named were not
contacted and lists what would have been asked), stores a new story version and runs the checks.
The same call revises the latest version after a review asking for corrections or a person's notes: it is shown the
previous version with the check failures, the review findings and the notes.
"""

from dataclasses import dataclass

import psycopg

from journalist import checks, llm, skills, workspace
from journalist.engine import story
from journalist.policy import Policy
from journalist.radar.port import RadarClient

SKILL = "editorial-writing"
DRAFTABLE = ("drafting",)


@dataclass
class Outcome:
    story_version: dict
    check_run: dict
    state: str


def draft(
    conn: psycopg.Connection,
    client: llm.ModelClient,
    radar: RadarClient | None,
    assignment_id: str,
    *,
    policy: Policy,
    default_model: str,
    skill: skills.Skill | None = None,
) -> Outcome:
    """Write the next story version for an assignment in `drafting`, check it and move the assignment's state."""
    assignment = workspace.get_assignment(conn, assignment_id)
    if assignment is None:
        raise LookupError(f"no assignment {assignment_id}")
    if assignment["state"] not in DRAFTABLE:
        raise ValueError(f"assignment {assignment_id} is {assignment['state']}; draft works from {', '.join(DRAFTABLE)}")
    analysis = workspace.get_analysis(conn, assignment_id)
    claim_run = workspace.latest_claim_check_run(conn, analysis["id"]) if analysis else None
    if claim_run is None or not claim_run["passed"]:
        raise ValueError(f"assignment {assignment_id}: the latest analysis has not passed the claim checks (run analyse or check)")
    brief = workspace.get_brief(conn, assignment_id)
    skill = skill or skills.load(SKILL)
    previous = workspace.get_story_version(conn, assignment_id)
    data = _input(conn, policy, assignment, brief, analysis, previous)

    result = skills.run(conn, client, skill, policy, data, default_model=default_model, assignment_id=assignment_id)
    out = result.output
    rejected: list[dict] = []
    content_type = out["story_brief"]["content_type"]
    if content_type not in policy.drafting["content_types"]:
        rejected.append({"content_type": content_type, "reason": "not a content type in the policy"})
        content_type = policy.drafting["content_types"][0]
    known = {c["key"] for c in data["claims"]}
    sentences = story.resolve_claims(flatten(out, int(policy.drafting["max_sentences"]), rejected), known, rejected)
    brief_out = out["story_brief"] | {"essential_claims": [k for k in out["story_brief"]["essential_claims"] if k in known]}
    request = _request(out["information_request"])
    if request["targets"]:
        last = max((s["paragraph"] for s in sentences if s["part"] == "body"), default=0)
        at = max((i + 1 for i, s in enumerate(sentences) if s["part"] in ("headline", "subheadline", "lead", "body")), default=0)
        for i, text in enumerate(story.response_sentences(policy, request)):
            sentences.insert(at + i, {"part": "body", "paragraph": last + 1, "kind": "response", "claims": [], "text": text})

    version_id = story.store_version(
        conn, assignment_id, kind="draft" if previous is None else "revision", analysis_id=analysis["id"], skill_ref=skill.ref,
        policy=policy, model_call_id=result.model_call_id, data=data, output=out, content_type=content_type, story_brief=brief_out,
        information_request=request, sentences=sentences, corrections=previous["corrections"] if previous else [],
        notes_for_reviewer=out["notes_for_reviewer"], rejected=rejected,
    )
    run = checks.run_story(conn, assignment_id, version_id, policy=policy)
    v = workspace.get_story_version(conn, assignment_id)
    target = policy.drafting["next_state"]["passed" if run["passed"] else "failed"]
    c = run["counts"]
    if target != assignment["state"]:
        workspace.transition(conn, assignment_id, target,
                             f"story v{v['version']} ({version_id}); article checks {run['id']}: {c['pass']} pass, {c['fail']} fail, {c['warn']} warn",
                             skill.ref)
    return Outcome(story_version=v, check_run=run, state=workspace.get_assignment(conn, assignment_id)["state"])


def flatten(out: dict, max_sentences: int, rejected: list[dict]) -> list[dict]:
    """The skill's article as sentences in reading order: {part, paragraph, kind, text, claims}. Empty sentences, a second
    subheadline and anything past the policy's sentence limit are dropped and recorded."""
    parts: list[tuple[str, int, dict]] = [("headline", 1, out["headline"])]
    for i, s in enumerate(out["subheadline"]):
        if i == 0:
            parts.append(("subheadline", 1, s))
        else:
            rejected.append({"subheadline": s["text"][:80], "reason": "one subheadline sentence at most"})
    parts += [("lead", 1, s) for s in out["lead"]]
    n = 0
    for p in out["body"]:
        if any(s["text"].strip() for s in p["sentences"]):
            n += 1
            parts += [("body", n, s) for s in p["sentences"]]
    parts += [("limitations", 1, s) for s in out["limitations"]]
    sentences = []
    for part, paragraph, s in parts:
        text = " ".join(s["text"].split())
        if not text:
            rejected.append({"part": part, "reason": "empty sentence"})
            continue
        sentences.append({"part": part, "paragraph": paragraph, "kind": s["kind"], "text": text, "claims": list(s["claims"])})
    for s in sentences[max_sentences:]:
        rejected.append({"part": s["part"], "text": s["text"][:80], "reason": f"the policy allows {max_sentences} sentences"})
    return sentences[:max_sentences]


def _request(r: dict) -> dict:
    return {"targets": [t.strip() for t in r["targets"] if t.strip()], "questions": [q for q in r["questions"] if q.strip()],
            "draft": r["draft"].strip()}


def _input(conn, policy: Policy, assignment: dict, brief: dict, analysis: dict, previous: dict | None) -> dict:
    triggers = sorted(set(analysis["human_review_triggers"]) & set(policy.drafting["contraditorio_on"]))
    return {
        "subject": assignment["subject"],
        "main_question": brief["main_question"] if brief else assignment["subject"],
        "content_types": list(policy.drafting["content_types"]),
        "analysis": story.analysis_for_prompt(analysis),
        "claims": story.claims_for_prompt(conn, analysis["id"], policy, only_passed=True),
        "calculations": story.calculations_for_prompt(conn, analysis["id"]),
        "contraditorio": {"required": bool(triggers), "triggers": triggers, "mode": policy.mode},
        "previous_version": _previous(conn, assignment["id"], previous),
        "limits": {"max_sentences": int(policy.drafting["max_sentences"])},
    }


def _previous(conn, assignment_id: str, previous: dict | None) -> dict | None:
    if previous is None:
        return None
    run = workspace.latest_story_check_run(conn, previous["id"])
    review = workspace.get_review(conn, assignment_id, previous["id"])
    notes = [h["note"] for h in workspace.human_actions(conn, assignment_id)
             if h["action"] == "return" and h["story_version_id"] == previous["id"] and h["note"]]
    return {
        "version": previous["version"],
        "sentences": story.sentences_for_prompt(previous),
        "check_failures": [{"check": r["check_name"], "subject": r["subject"], "status": r["status"], "detail": r["detail"]}
                           for r in (run["results"] if run else []) if r["status"] == "fail"],
        "review": review_for_prompt(review),
        "editor_notes": notes,
    }


def review_for_prompt(review: dict | None) -> dict | None:
    if review is None:
        return None
    return {"outcome": review["outcome"], "summary": review["summary"],
            "findings": [{k: f[k] for k in ("question", "severity", "sentences", "claims", "detail", "suggestion")} for f in review["findings"]]}
