"""Story versions (PRD §16, §20.2): storing a version with its sentence-to-claim map, the claims a skill is shown, and
rendering a version for a reader.

A version is a list of sentences in reading order, each in a part (headline, subheadline, lead, body, limitations) and
of a kind (fact, transition, limitation, response), mapped to claims of the analysis it was written from. Drafting,
revision and correction all store versions through `store_version`; none edits one.
"""

from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

from journalist import workspace
from journalist.ids import new_id
from journalist.policy import Policy
from journalist.tools import calc

PARTS = ("headline", "subheadline", "lead", "body", "limitations")


def claims_for_prompt(conn: psycopg.Connection, analysis_id: str, policy: Policy, *, only_passed: bool) -> list[dict]:
    """The claims of an analysis as a skill is shown them, each with its evidence quotes and where they come from."""
    quote_chars = int(policy.data["analysis"]["quote_chars"])
    rows = conn.execute(
        """
        SELECT c.id, c.key, c.text, c.epistemic_class, c.attributed_to, c.limitation, c.check_status, k.key AS calculation
        FROM claim c LEFT JOIN calculation k ON k.id = c.calculation_id
        WHERE c.analysis_id = %s AND (NOT %s OR c.check_status = 'passed') ORDER BY c.created_at, c.key
        """,
        (analysis_id, only_passed),
    ).fetchall()
    out = []
    for r in rows:
        evidence = conn.execute(
            """
            SELECT ce.stance, e.quote, coalesce(e.radar_ref, 'doc:' || e.source_document_id) AS ref, coalesce(s.url, '') AS url,
                   coalesce(s.publisher, CASE WHEN e.radar_ref IS NOT NULL THEN 'News Radar' END, '') AS publisher,
                   coalesce(s.title, '') AS title
            FROM claim_evidence ce JOIN evidence e ON e.id = ce.evidence_id
            LEFT JOIN source_document d ON d.id = e.source_document_id LEFT JOIN source s ON s.id = d.source_id
            WHERE ce.claim_id = %s ORDER BY e.created_at, e.id
            """,
            (r["id"],),
        ).fetchall()
        deps = conn.execute(
            "SELECT c.key FROM claim_dependency cd JOIN claim c ON c.id = cd.depends_on_id WHERE cd.claim_id = %s ORDER BY c.key", (r["id"],)
        ).fetchall()
        out.append({
            "key": r["key"], "text": r["text"], "class": r["epistemic_class"], "attributed_to": r["attributed_to"],
            "limitation": r["limitation"], "check_status": r["check_status"], "depends_on": [d["key"] for d in deps],
            "calculation": r["calculation"],
            "evidence": [dict(e) | {"quote": e["quote"][:quote_chars]} for e in evidence],
        })
    return out


def calculations_for_prompt(conn: psycopg.Connection, analysis_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM calculation WHERE analysis_id = %s ORDER BY key", (analysis_id,)).fetchall()
    return [
        {"key": k["key"], "description": k["description"], "expression": k["expression"],
         "inputs": [{"name": i["name"], "value": str(i["value"]), "claim": i["claim"]} for i in k["inputs"]],
         "result": str(calc.rounded(Decimal(k["result"]), k["decimals"])), "unit": k["unit"]}
        for k in rows
    ]


def analysis_for_prompt(analysis: dict) -> dict:
    return {"summary": analysis["summary"], "gaps": list(analysis["gaps"]),
            "contradictions": [{"claims": list(c.get("claims", [])), "note": c.get("note", "")} for c in analysis["contradictions"]],
            "human_review_triggers": list(analysis["human_review_triggers"])}


def sentences_for_prompt(version: dict) -> list[dict]:
    return [{k: s[k] for k in ("ordinal", "part", "kind", "text", "claims")} for s in version["sentences"]]


def _joined(items: list[str]) -> str:
    items = [t.strip() for t in items if t.strip()]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " e " + items[-1]


def response_sentence(policy: Policy, targets: list[str]) -> str:
    return " ".join(policy.drafting["response_statement"].format(targets=_joined(targets)).split())


def response_sentences(policy: Policy, request: dict) -> list[str]:
    """What the article says, in the policy's words, about contact with those named. Journalist mode: a request was
    prepared for a person to send and no answer was obtained. No-journalist mode: they were not contacted, and what would
    have been asked stays open."""
    if not policy.no_journalist:
        return [response_sentence(policy, request["targets"])]
    d, targets = policy.drafting, _joined(request["targets"])
    out = [" ".join(d["no_contact_statement"].format(targets=targets).split())]
    questions = [" ".join(q.split()).rstrip(" .;?") for q in request["questions"] if q.strip()]
    if questions:
        out.append(" ".join(d["open_questions_statement"].format(targets=targets, questions="; ".join(questions)).split()).rstrip(".") + ".")
    return out


def store_version(
    conn: psycopg.Connection,
    assignment_id: str,
    *,
    kind: str,
    analysis_id: str,
    skill_ref: str,
    policy: Policy,
    model_call_id: str | None,
    data: dict,
    output: dict,
    content_type: str,
    story_brief: dict,
    information_request: dict,
    sentences: list[dict],
    corrections: list[dict] | None = None,
    notes_for_reviewer: str = "",
    rejected: list[dict] | None = None,
    correction_id: str | None = None,
    verification_mode: str | None = None,
) -> str:
    """Store a story version and its sentence-to-claim map. Each sentence: {part, paragraph, kind, text, claims: [key]};
    keys must name claims of `analysis_id` (callers resolve them first). Returns the version id."""
    claim_ids = {r["key"]: r["id"] for r in conn.execute("SELECT id, key FROM claim WHERE analysis_id = %s", (analysis_id,))}
    with conn.transaction():
        story = conn.execute("SELECT id FROM story WHERE assignment_id = %s", (assignment_id,)).fetchone()
        story_id = story["id"] if story else new_id("sty")
        if story is None:
            conn.execute("INSERT INTO story (id, assignment_id) VALUES (%s, %s)", (story_id, assignment_id))
        last = conn.execute("SELECT max(version) AS v FROM story_version WHERE story_id = %s", (story_id,)).fetchone()["v"] or 0
        version_id = new_id("stv")
        conn.execute(
            """
            INSERT INTO story_version (id, story_id, assignment_id, version, kind, analysis_id, skill, policy_version, model_call_id,
                                       input, output, content_type, story_brief, information_request, corrections, notes_for_reviewer,
                                       rejected, correction_id, verification_mode)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (version_id, story_id, assignment_id, last + 1, kind, analysis_id, skill_ref, policy.version, model_call_id, Jsonb(data),
             Jsonb(output), content_type, Jsonb(story_brief), Jsonb(information_request), Jsonb(corrections or []), notes_for_reviewer,
             Jsonb(rejected or []), correction_id, verification_mode or policy.mode),
        )
        for ordinal, s in enumerate(sentences, 1):
            sentence_id = new_id("sen")
            conn.execute(
                "INSERT INTO story_sentence (id, story_version_id, ordinal, part, paragraph, kind, text) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (sentence_id, version_id, ordinal, s["part"], s["paragraph"], s["kind"], s["text"]),
            )
            for key in dict.fromkeys(s["claims"]):
                conn.execute("INSERT INTO story_claim (sentence_id, claim_id) VALUES (%s, %s)", (sentence_id, claim_ids[key]))
    return version_id


def resolve_claims(sentences: list[dict], known: set[str], rejected: list[dict], where: str = "sentence") -> list[dict]:
    """Drop claim keys that are not in `known` from each sentence, recording each one dropped."""
    for i, s in enumerate(sentences, 1):
        keep = []
        for key in dict.fromkeys(s["claims"]):
            if key in known:
                keep.append(key)
            else:
                rejected.append({where: i, "text": s["text"][:80], "claim": key, "reason": "no such checked claim in the analysis"})
        s["claims"] = keep
    return sentences


# --- Reading ---------------------------------------------------------------------------------------------


def references(conn: psycopg.Connection, story_version_id: str) -> list[dict]:
    """Sources behind the claims a version's sentences map to, in order of first use."""
    rows = conn.execute(
        """
        SELECT coalesce(e.radar_ref, 'doc:' || e.source_document_id) AS ref, coalesce(s.url, '') AS url,
               coalesce(s.title, '') AS title, coalesce(s.publisher, '') AS publisher, min(ss.ordinal) AS first
        FROM story_sentence ss JOIN story_claim sc ON sc.sentence_id = ss.id
        JOIN claim_evidence ce ON ce.claim_id = sc.claim_id JOIN evidence e ON e.id = ce.evidence_id
        LEFT JOIN source_document d ON d.id = e.source_document_id LEFT JOIN source s ON s.id = d.source_id
        WHERE ss.story_version_id = %s
        GROUP BY 1, 2, 3, 4 ORDER BY first, ref
        """,
        (story_version_id,),
    ).fetchall()
    seen, out = set(), []
    for r in rows:
        key = r["url"] or r["ref"]
        if key not in seen:
            seen.add(key)
            out.append({k: r[k] for k in ("ref", "url", "title", "publisher")})
    return out


def approver(conn: psycopg.Connection, story_version_id: str) -> str | None:
    row = conn.execute(
        "SELECT actor FROM human_action WHERE story_version_id = %s AND action = 'approve' ORDER BY created_at DESC LIMIT 1",
        (story_version_id,),
    ).fetchone()
    return row["actor"] if row else None


def render(conn: psycopg.Connection, assignment_id: str, policy: Policy, version: int | None = None) -> str:
    """A version as Markdown for a reader: the article, limitations, corrections, references and the AI disclosure."""
    v = workspace.get_story_version(conn, assignment_id, version)
    if v is None:
        raise LookupError(f"assignment {assignment_id} has no story")
    by_part: dict[str, dict[int, list[str]]] = {p: {} for p in PARTS}
    for s in v["sentences"]:
        by_part[s["part"]].setdefault(s["paragraph"], []).append(s["text"])

    def paragraphs(part):
        return [" ".join(texts) for _, texts in sorted(by_part[part].items())]

    lines = [f"# {' '.join(paragraphs('headline'))}", ""]
    if by_part["subheadline"]:
        lines += [f"_{' '.join(paragraphs('subheadline'))}_", ""]
    for p in paragraphs("lead") + paragraphs("body"):
        lines += [p, ""]
    if by_part["limitations"]:
        lines += ["## Limitações", ""] + [f"- {t}" for _, texts in sorted(by_part["limitations"].items()) for t in texts] + [""]
    if v["corrections"]:
        lines += ["## Correções", ""] + [f"- {c['at']}: {c['notice']}" for c in v["corrections"]] + [""]
    refs = references(conn, v["id"])
    if refs:
        lines += ["## Referências", ""]
        for r in refs:
            label = r["title"] or r["url"] or r["ref"]
            link = f"[{label}]({r['url']})" if r["url"] else f"News Radar, {r['ref'].removeprefix('radar:')}"
            lines.append(f"- {link}" + (f", {r['publisher']}" if r["publisher"] and r["url"] else ""))
        lines.append("")
    editor = approver(conn, v["id"])
    d = policy.drafting
    lines += ["---", "", d["ai_disclosure"].format(editor=editor) if editor else d["ai_disclosure_unapproved"]]
    if v["verification_mode"] == "no_journalist":
        lines.append(d["no_contact_disclosure"])
    lines += [f"Versão {v['version']} ({v['kind']}).", ""]
    return "\n".join(lines)
