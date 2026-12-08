"""Deterministic checks on an analysis (PRD §15.1; technical-discovery §4.4). No model is involved.

| check             | subject     | what it establishes                                                                 |
|-------------------|-------------|-------------------------------------------------------------------------------------|
| quote_exists      | evidence    | the quote equals the archived text at its locator, and the archived file is intact   |
| support           | claim       | the claim has what its epistemic class requires (PRD §15.2)                          |
| numbers_match     | claim       | every number in the claim is in its evidence, a claim it depends on, or its calculation |
| calculation_holds | calculation | re-run from its inputs it gives the stored result; each input is in the claim it cites |
| independence      | claim       | how many independent origins its supporting evidence has (same file, publisher or declared relation count once) |
| class_language    | claim       | an inference, hypothesis, estimate or attributed claim is worded as one (heuristic; warns) |

Each result is pass, fail, warn or skip. A run passes when nothing fails. The article-level checks (every sentence
maps to a claim, every number in the article maps to a claim) come with the article in increment 5.
"""

import re
from decimal import Decimal
from urllib.parse import urlsplit

import psycopg
from psycopg.types.json import Jsonb

from journalist import workspace
from journalist.engine import context
from journalist.ids import new_id
from journalist.policy import Policy
from journalist.radar.port import RadarClient
from journalist.tools import archive, calc, numbers

# Wording that marks a claim as less than a plain assertion. Lower case, matched on word boundaries.
_HEDGES = {
    "inference": ("sugere", "sugerem", "indica", "indicam", "indicia", "indiciam", "aponta", "apontam", "plausível", "provável",
                  "provavelmente", "parece", "parecem", "aparentemente", "terá", "terão", "deverá", "deverão", "poderá", "poderão",
                  "pode", "podem", "possível", "possivelmente", "infere-se", "depreende-se", "presumivelmente", "tudo indica"),
    "hypothesis": ("hipótese", "poderá", "poderão", "pode", "podem", "possível", "possivelmente", "talvez", "eventualmente",
                   "explicação possível", "por demonstrar", "não demonstrad"),
    "estimate": ("cerca de", "aproximadamente", "estima-se", "estimativa", "estimado", "estimada", "corresponde", "correspondem",
                 "equivale", "equivalem", "em média", "calcula-se", "ronda", "rondam", "representa", "representam", "perfaz", "perfazem"),
    "attributed": ("segundo", "de acordo com", "afirma", "afirmam", "afirmou", "diz", "dizem", "disse", "declara", "declarou",
                   "refere", "referem", "referiu", "indica", "indicou", "invoca", "invocou", "alega", "alegou", "justifica",
                   "justificou", "sustenta", "explica", "explicou", "conforme", "nas palavras"),
}


def run(conn: psycopg.Connection, assignment_id: str, *, policy: Policy, radar: RadarClient | None = None,
        analysis_id: str | None = None) -> dict:
    """Run every check on an analysis (the latest unless given), store the run and return it with its results."""
    analysis = workspace.get_analysis(conn, assignment_id) if analysis_id is None else conn.execute(
        "SELECT * FROM analysis WHERE id = %s AND assignment_id = %s", (analysis_id, assignment_id)).fetchone()
    if analysis is None:
        raise LookupError(f"assignment {assignment_id} has no analysis; run analyse first")
    data = _load(conn, analysis)
    results: list[tuple[str, str, str, str, str]] = []
    results += _quote_exists(data, radar)
    results += _support(data)
    results += _numbers_match(data, policy)
    results += _calculation_holds(data)
    results += _independence(data)
    results += _class_language(data)

    counts = {s: sum(1 for r in results if r[3] == s) for s in ("pass", "fail", "warn", "skip")}
    failed_claims = _failed_claims(data, results)
    run_id = new_id("chk")
    with conn.transaction():
        conn.execute(
            "INSERT INTO check_run (id, assignment_id, analysis_id, passed, counts) VALUES (%s, %s, %s, %s, %s)",
            (run_id, assignment_id, analysis["id"], counts["fail"] == 0, Jsonb(counts)),
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO check_result (check_run_id, check_name, subject_kind, subject_id, status, detail) VALUES (%s, %s, %s, %s, %s, %s)",
                [(run_id, *r) for r in results],
            )
        for c in data["claims"]:
            conn.execute("UPDATE claim SET check_status = %s WHERE id = %s", ("failed" if c["id"] in failed_claims else "passed", c["id"]))
    return workspace.get_check_run(conn, assignment_id, run_id)


# --- Loading ---------------------------------------------------------------------------------------------


def _load(conn, analysis: dict) -> dict:
    claims = conn.execute("SELECT * FROM claim WHERE analysis_id = %s ORDER BY created_at, key", (analysis["id"],)).fetchall()
    by_id = {c["id"]: c for c in claims}
    for c in claims:
        c["evidence"], c["depends_on"] = [], []
    links = conn.execute(
        """
        SELECT ce.claim_id, ce.stance AS claim_stance, e.id, e.quote, e.locator, e.radar_ref, e.source_document_id,
               d.text AS doc_text, d.sha256, d.path, s.id AS source_id, s.url, s.publisher
        FROM claim_evidence ce
        JOIN claim c ON c.id = ce.claim_id
        JOIN evidence e ON e.id = ce.evidence_id
        LEFT JOIN source_document d ON d.id = e.source_document_id
        LEFT JOIN source s ON s.id = d.source_id
        WHERE c.analysis_id = %s ORDER BY e.created_at, e.id
        """,
        (analysis["id"],),
    ).fetchall()
    evidence = {}
    for row in links:
        by_id[row["claim_id"]]["evidence"].append(row)
        evidence.setdefault(row["id"], row)
    for dep in conn.execute(
        "SELECT cd.* FROM claim_dependency cd JOIN claim c ON c.id = cd.claim_id WHERE c.analysis_id = %s", (analysis["id"],)
    ).fetchall():
        by_id[dep["claim_id"]]["depends_on"].append(by_id[dep["depends_on_id"]])
    calculations = conn.execute("SELECT * FROM calculation WHERE analysis_id = %s ORDER BY key", (analysis["id"],)).fetchall()
    relations = conn.execute("SELECT * FROM source_relation WHERE analysis_id = %s", (analysis["id"],)).fetchall()
    return {"claims": claims, "by_id": by_id, "evidence": evidence, "calculations": calculations,
            "calc_by_id": {k["id"]: k for k in calculations}, "relations": relations}


def _failed_claims(data: dict, results: list[tuple]) -> set[str]:
    """Claims with a failing check of their own, citing failing evidence, using a failing calculation, or depending
    on such a claim."""
    bad_evidence = {r[2] for r in results if r[1] == "evidence" and r[3] == "fail"}
    bad_calcs = {r[2] for r in results if r[1] == "calculation" and r[3] == "fail"}
    failed = {r[2] for r in results if r[1] == "claim" and r[3] == "fail"}
    for c in data["claims"]:
        if c["calculation_id"] in bad_calcs or any(e["id"] in bad_evidence for e in c["evidence"]):
            failed.add(c["id"])
    changed = True
    while changed:
        changed = False
        for c in data["claims"]:
            if c["id"] not in failed and any(d["id"] in failed for d in c["depends_on"]):
                failed.add(c["id"])
                changed = True
    return failed


# --- Checks ----------------------------------------------------------------------------------------------


def _quote_exists(data: dict, radar: RadarClient | None) -> list[tuple]:
    out = []
    radar_text: dict[str, str | None] = {}
    for e in data["evidence"].values():
        start, end = int(e["locator"]["start"]), int(e["locator"]["end"])
        if e["source_document_id"]:
            if e["doc_text"][start:end] != e["quote"]:
                out.append(("quote_exists", "evidence", e["id"], "fail", "the archived text at the locator is not the quote"))
            elif not archive.verify(e):
                out.append(("quote_exists", "evidence", e["id"], "fail", f"archived file missing or changed (expected sha256 {e['sha256'][:12]}…)"))
            else:
                out.append(("quote_exists", "evidence", e["id"], "pass", ""))
            continue
        ref = e["radar_ref"]
        if radar is None:
            out.append(("quote_exists", "evidence", e["id"], "skip", f"News Radar not available to re-read {ref}"))
            continue
        if ref not in radar_text:
            try:
                doc = context.document_for_ref(radar, ref)
            except Exception as exc:        # News Radar is another system; if it cannot be read the check is skipped, not failed
                out.append(("quote_exists", "evidence", e["id"], "skip", f"could not read {ref} from News Radar: {type(exc).__name__}"))
                continue
            radar_text[ref] = doc["text"] if doc else None
        text = radar_text[ref]
        if text is None:
            out.append(("quote_exists", "evidence", e["id"], "fail", f"News Radar no longer has {ref}"))
        elif text[start:end] != e["quote"]:
            out.append(("quote_exists", "evidence", e["id"], "fail", f"{ref} has changed: the text at the locator is not the quote"))
        else:
            out.append(("quote_exists", "evidence", e["id"], "pass", ""))
    return out


def _support(data: dict) -> list[tuple]:
    out = []
    for c in data["claims"]:
        cls = c["epistemic_class"]
        supports = [e for e in c["evidence"] if e["claim_stance"] == "supports"]
        contradicts = [e for e in c["evidence"] if e["claim_stance"] == "contradicts"]
        calculation = data["calc_by_id"].get(c["calculation_id"])
        problem, warning = "", ""
        if cls == "documented_fact":
            if not supports and calculation is None:
                problem = "a documented fact needs supporting evidence, or a calculation over documented claims"
            elif not supports:
                inputs = [data["by_id"].get(i["claim_id"]) for i in calculation["inputs"]]
                weak = sorted(i["key"] for i in inputs if i and i["epistemic_class"] not in ("documented_fact", "attributed"))
                if weak:
                    problem = f"computed from claims that are not documented ({', '.join(weak)}): class it as estimate or inference"
            if not problem and contradicts:
                warning = f"{len(contradicts)} contradicting evidence on a documented fact: consider contested"
        elif cls == "attributed":
            if not supports:
                problem = "an attributed claim needs the evidence where the statement is made"
            elif not c["attributed_to"].strip():
                problem = "an attributed claim must say who it is attributed to"
        elif cls == "estimate":
            if calculation is None:
                problem = "an estimate needs a calculation"
        elif cls == "inference":
            if not c["evidence"] and not c["depends_on"]:
                problem = "an inference needs the claims or evidence it is derived from"
        elif cls == "contested":
            if not supports or not contradicts:
                problem = "a contested claim needs both supporting and contradicting evidence"
        out.append(("support", "claim", c["id"], "fail" if problem else "warn" if warning else "pass", problem or warning))
    return out


def _claim_values(data: dict, c: dict) -> list[Decimal]:
    """Every value a number in the claim may legitimately stand for."""
    values = numbers.values(*(e["quote"] for e in c["evidence"]), *(d["text"] for d in c["depends_on"]))
    calculation = data["calc_by_id"].get(c["calculation_id"])
    if calculation is not None:
        values.append(calculation["result"])
        values += [Decimal(i["value"]) for i in calculation["inputs"]]
    return values


def _numbers_match(data: dict, policy: Policy) -> list[tuple]:
    strict = set(policy.data["checks"]["numbers_fail_for"])
    out = []
    for c in data["claims"]:
        missing = numbers.unmatched(c["text"], _claim_values(data, c))
        if not missing:
            out.append(("numbers_match", "claim", c["id"], "pass", ""))
        else:
            status = "fail" if c["epistemic_class"] in strict else "warn"
            out.append(("numbers_match", "claim", c["id"], status,
                        f"not in its evidence, dependencies or calculation: {', '.join(missing)}"))
    return out


def _calculation_holds(data: dict) -> list[tuple]:
    out = []
    for k in data["calculations"]:
        problems = []
        try:
            result = calc.evaluate(k["expression"], {i["name"]: Decimal(i["value"]) for i in k["inputs"]})
            if result != k["result"]:
                problems.append(f"re-run gives {result}, stored {k['result']}")
        except calc.CalcError as exc:
            problems.append(str(exc))
        for i in k["inputs"]:
            claim = data["by_id"].get(i["claim_id"])
            if claim is None:
                problems.append(f"input {i['name']} cites a claim that is not in this analysis")
            elif not any(numbers.stands_for(n, Decimal(i["value"])) for n in numbers.extract(claim["text"])) \
                    and Decimal(i["value"]) not in _claim_values(data, claim):
                problems.append(f"input {i['name']} = {i['value']} is not a number in claim {claim['key']}")
        out.append(("calculation_holds", "calculation", k["id"], "fail" if problems else "pass", "; ".join(problems)))
    return out


def _publisher_key(e: dict) -> str:
    name = (e["publisher"] or "").strip().lower()
    host = (urlsplit(e["url"]).hostname or "").lower().removeprefix("www.")
    return re.sub(r"\s+", " ", name) or host


def origin_groups(evidence: list[dict], relations: list[dict]) -> list[dict]:
    """Group evidence by origin. Evidence shares an origin when it comes from the same archived file, the same
    publisher (or host, when no publisher is recorded), the same News Radar record, or sources the analysis
    declared related. Each group: {evidence: [ids], why: [reasons]}."""
    parent = {e["id"]: e["id"] for e in evidence}
    why: dict[tuple[str, str], str] = {}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b, reason):
        ra, rb = find(a), find(b)
        if a != b:
            why.setdefault(tuple(sorted((a, b))), reason)
        if ra != rb:
            parent[rb] = ra

    def ref(e):
        return e["radar_ref"] or f"doc:{e['source_document_id']}"

    keyed: dict[str, list[tuple[str, str]]] = {}
    for e in evidence:
        if e["source_document_id"]:
            keys = [(f"sha:{e['sha256']}", "same archived file"), (f"pub:{_publisher_key(e)}", f"same publisher ({_publisher_key(e)})")]
        else:
            keys = [(f"ref:{e['radar_ref']}", "same News Radar record")]
        for key, reason in keys:
            keyed.setdefault(key, []).append((e["id"], reason))
    for members in keyed.values():
        for other, reason in members[1:]:
            union(members[0][0], other, reason)
    for rel in relations:
        related = [e for e in evidence if ref(e) in rel["refs"]]
        for other in related[1:]:
            union(related[0]["id"], other["id"], f"analysis: {rel['relation']}" + (f" ({rel['note']})" if rel["note"] else ""))
    groups: dict[str, dict] = {}
    for e in evidence:
        groups.setdefault(find(e["id"]), {"evidence": [], "why": []})["evidence"].append(e["id"])
    for (a, _), reason in why.items():
        g = groups[find(a)]
        if reason not in g["why"]:
            g["why"].append(reason)
    return list(groups.values())


def _independence(data: dict) -> list[tuple]:
    out = []
    for c in data["claims"]:
        supports = [e for e in c["evidence"] if e["claim_stance"] == "supports"]
        if len(supports) < 2:
            continue
        groups = origin_groups(supports, data["relations"])
        shared = "; ".join(f"{len(g['evidence'])} share an origin: {', '.join(g['why'])}" for g in groups if len(g["evidence"]) > 1)
        detail = f"{len(supports)} supporting evidence from {len(groups)} independent origin(s)" + (f" ({shared})" if shared else "")
        out.append(("independence", "claim", c["id"], "warn" if len(groups) == 1 else "pass", detail))
    return out


def _class_language(data: dict) -> list[tuple]:
    out = []
    for c in data["claims"]:
        markers = _HEDGES.get(c["epistemic_class"])
        if markers is None:
            continue
        text = c["text"].lower()
        if any(re.search(rf"(?<!\w){re.escape(m)}", text) for m in markers):
            out.append(("class_language", "claim", c["id"], "pass", ""))
        else:
            out.append(("class_language", "claim", c["id"], "warn",
                        f"classed {c['epistemic_class']} but worded as a plain assertion; for the reviewer"))
    return out
