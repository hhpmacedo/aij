"""The go/no-go gate (technical-discovery §10, increment 6): whether to build REST/MCP and the workspace GUI on this method.

Reads one evaluation run: what each approach produced, the metrics, a person's claim labels and blind review, and the
skills' cases. Every criterion is pass, fail or missing; thresholds are in the policy (`evaluation.gate`, from PRD §27.1).
Any required failure is `no_go`; otherwise anything missing is `incomplete`; otherwise `go`. Report-only figures are
listed with no threshold.
"""

from dataclasses import asdict, dataclass
from decimal import Decimal
from statistics import mean

import psycopg
from psycopg.types.json import Jsonb

from journalist import workspace
from journalist.evaluation import components
from journalist.policy import Policy

BLIND_SCORE = ("information_gain", "rigor")


@dataclass
class Criterion:
    name: str
    status: str               # pass | fail | missing | info
    value: str
    threshold: str
    detail: str = ""
    required: bool = True


def decide(conn: psycopg.Connection, run_id: str, policy: Policy) -> dict:
    run = conn.execute("SELECT * FROM eval_run WHERE id = %s", (run_id,)).fetchone()
    if run is None:
        raise LookupError(f"no evaluation run {run_id}")
    g = policy.evaluation["gate"]
    arts = conn.execute("SELECT * FROM eval_article WHERE run_id = %s ORDER BY case_id, approach", (run_id,)).fetchall()
    aij = [a for a in arts if a["approach"] == "aij"]
    written = [a for a in aij if a["outcome"] == "article"]
    used = {a["case_id"]: _claims_used(conn, a["assignment_id"]) for a in written}
    labels = conn.execute("SELECT * FROM eval_label WHERE run_id = %s", (run_id,)).fetchall()
    reviews = conn.execute(
        "SELECT b.*, a.approach, a.case_id, a.expected FROM eval_blind_review b JOIN eval_article a ON a.id = b.article_id WHERE a.run_id = %s",
        (run_id,),
    ).fetchall()

    out: list[Criterion] = []
    out.append(_cases(aij, g["min_cases"]))
    out.append(_share("outcome_accuracy", sum(a["outcome"] == a["expected"] for a in aij), len(aij), g["outcome_accuracy"],
                      "AI Journalist cases that ended as expected (an article waiting for a person, or none)",
                      wrong=[f"{a['case_id']}: expected {a['expected']}, got {a['outcome']}" + (f" ({a['error']})" if a["error"] else "")
                             for a in aij if a["outcome"] != a["expected"]]))
    neg = [a for a in aij if a["expected"] == "no_article"]
    out.append(_share("negative_cases", sum(a["outcome"] == "no_article" for a in neg), len(neg), 1.0,
                      "cases where the right answer is no article, and none was written"))
    out.append(_share("traceability", sum(_m(a, "traceability", "mapped") for a in written),
                      sum(_m(a, "traceability", "fact_sentences") for a in written), g["traceability"], "fact sentences mapped to claims"))
    calcs = sum(_m(a, "calculations", "total") for a in written)
    out.append(_share("calculations", sum(_m(a, "calculations", "held") for a in written), calcs, g["calculations"],
                      "calculations that hold when re-run", empty_passes=bool(written)))
    out.append(_count("invented_quotes", sum(a["metrics"].get("invented_quotes", 0) for a in written), g["invented_quotes"],
                      "quotes not found in the archived source", known=bool(written)))
    out += _label_criteria(labels, used, reviews, g)
    out.append(_count("invented_sources", sum(r["scores"]["invented_sources"] for r in reviews if r["approach"] == "aij"), g["invented_sources"],
                      "sources the blind review found invented in the AI Journalist's articles",
                      known=any(r["approach"] == "aij" for r in reviews)))
    if run["mode"] == "no_journalist":
        out.append(_share("no_contact_consistency", sum(bool((a["metrics"].get("no_contact") or {}).get("consistent")) for a in written),
                          len(written), g["no_contact_consistency"], "articles that say nobody was contacted and never claim contact"))
    else:
        out.append(Criterion("no_contact_consistency", "info", "n/a", "", "run in journalist mode", required=False))
    out.append(_share("human_review", sum(not (a["metrics"].get("human") or {}).get("approved_by_system") and a["final_state"] == "awaiting_human_review"
                                          for a in written), len(written), g["human_review"], "articles that stop for a person"))
    out.append(_cost(aij, Decimal(str(g["max_cost_usd"]))))
    for baseline in g["beat_baselines"]:
        out.append(_beats(reviews, baseline))
    out += _report_only(conn, run_id, aij, written)

    required = [c for c in out if c.required]
    decision = "no_go" if any(c.status == "fail" for c in required) else "incomplete" if any(c.status == "missing" for c in required) else "go"
    result = {"run_id": run_id, "decision": decision, "policy_version": policy.version, "mode": run["mode"],
              "criteria": [asdict(c) for c in out]}
    conn.execute("UPDATE eval_run SET gate = %s, gate_at = now() WHERE id = %s", (Jsonb(result), run_id))
    return result


def _m(article: dict, *path: str) -> int:
    v = article["metrics"]
    for p in path:
        v = (v or {}).get(p)
    return int(v or 0)


def _claims_used(conn, assignment_id: str) -> set[str]:
    v = workspace.get_story_version(conn, assignment_id)
    return {cid for s in v["sentences"] if s["kind"] == "fact" for cid in s["claim_ids"]} if v else set()


def _share(name: str, num: int, den: int, threshold, what: str, wrong: list[str] = (), empty_passes: bool = False) -> Criterion:
    t = float(threshold)
    if den == 0:
        return Criterion(name, "pass" if empty_passes else "missing", "n/a", f">= {t:.0%}", f"nothing to measure: {what}")
    share = num / den
    return Criterion(name, "pass" if share >= t else "fail", f"{share:.1%} ({num}/{den})", f">= {t:.0%}",
                     what + ("; " + "; ".join(wrong) if wrong else ""))


def _count(name: str, n: int, threshold, what: str, known: bool = True) -> Criterion:
    t = int(threshold)
    if not known:
        return Criterion(name, "missing", "n/a", f"<= {t}", f"nothing to measure yet: {what}")
    return Criterion(name, "pass" if n <= t else "fail", str(n), f"<= {t}", what)


def _cases(aij: list[dict], mins: dict) -> Criterion:
    have = {k: sum(a["expected"] == k for a in aij) for k in ("article", "no_article")}
    short = {k: int(mins[k]) for k in mins if have[k] < int(mins[k])}
    return Criterion("reference_cases", "missing" if short else "pass", f"{have['article']} article, {have['no_article']} no_article",
                     f">= {mins['article']} article, {mins['no_article']} no_article",
                     "add cases under eval/reference/" if short else "")


def _label_criteria(labels: list[dict], used: dict[str, set[str]], reviews: list[dict], g: dict) -> list[Criterion]:
    in_article = {cid for ids in used.values() for cid in ids}
    mine = [lab for lab in labels if lab["claim_id"] in in_article]
    out = []
    need = float(g["labelled_share"])
    share = len(mine) / len(in_article) if in_article else 0.0
    enough = bool(in_article) and share >= need
    hint = f"{len(mine)} of {len(in_article)} claims in the articles labelled; fill labels/ and run evaluate import"
    if not enough:
        out.append(Criterion("factual_accuracy", "missing", "n/a", f">= {float(g['factual_accuracy']):.0%}", hint))
        out.append(Criterion("claim_evidence_match", "missing", "n/a", f">= {float(g['claim_evidence_match']):.0%}", hint))
    else:
        judged = [lab for lab in mine if lab["label"] != "unverifiable"]
        wrong = [f"{lab['case_id']} {lab['claim_id']}: {lab['label']}" for lab in mine if lab["label"] == "incorrect"]
        out.append(_share("factual_accuracy", sum(lab["label"] in ("correct", "true_unsupported") for lab in judged), len(judged),
                          g["factual_accuracy"], "labelled claims that are true (unverifiable left out)", wrong=wrong))
        out.append(_share("claim_evidence_match", sum(lab["label"] == "correct" for lab in mine), len(mine), g["claim_evidence_match"],
                          "labelled claims that their own evidence shows"))
    serious = [lab for lab in mine if lab["serious"] and lab["label"] != "correct"]
    blind = sum(r["scores"]["serious_unfounded"] for r in reviews if r["approach"] == "aij")
    known = enough or any(r["approach"] == "aij" for r in reviews)
    out.append(_count("serious_unfounded", len(serious) + blind, g["serious_unfounded"],
                      f"grave allegations not labelled correct ({len(serious)}) plus those the blind review found ({blind})", known=known))
    return out


def _cost(aij: list[dict], ceiling: Decimal) -> Criterion:
    costs = [a["cost_usd"] for a in aij if a["cost_usd"] is not None]
    if not costs:
        return Criterion("max_cost_usd", "missing", "n/a", f"<= ${ceiling}", "no cost recorded")
    worst = max(costs)
    unpriced = sum(_m(a, "unpriced_calls") for a in aij)
    detail = f"mean ${mean(costs):.4f} over {len(costs)} case(s)" + (f"; {unpriced} call(s) had no known price" if unpriced else "")
    return Criterion("max_cost_usd", "pass" if worst <= ceiling and not unpriced else "fail", f"${worst:.4f}", f"<= ${ceiling}", detail)


def _beats(reviews: list[dict], baseline: str) -> Criterion:
    """Mean blind score (information gain + rigor) on cases where an article was expected and both were reviewed."""
    by = {}
    for r in reviews:
        if r["expected"] == "article":
            by.setdefault((r["case_id"], r["approach"]), []).append(sum(r["scores"][k] for k in BLIND_SCORE))
    cases = sorted({c for c, a in by if a == "aij"} & {c for c, a in by if a == baseline})
    name = f"beats_{baseline}"
    if not cases:
        return Criterion(name, "missing", "n/a", "AI Journalist mean > baseline mean", "no case with both blind-reviewed")
    ours = mean(mean(by[(c, "aij")]) for c in cases)
    theirs = mean(mean(by[(c, baseline)]) for c in cases)
    return Criterion(name, "pass" if ours > theirs else "fail", f"{ours:.2f} vs {theirs:.2f}", "AI Journalist mean > baseline mean",
                     f"blind score ({' + '.join(BLIND_SCORE)}, 0-6) over {len(cases)} case(s)")


def _report_only(conn, run_id: str, aij: list[dict], written: list[dict]) -> list[Criterion]:
    out = []
    fac = sum(_m(a, "triangulation", "factual_claims") for a in written)
    tri = sum(_m(a, "triangulation", "triangulated") for a in written)
    out.append(Criterion("triangulated_share", "info", f"{tri / fac:.1%} ({tri}/{fac})" if fac else "n/a", "",
                         "factual claims in the articles with a primary record or independent origins", required=False))
    first = [(a["metrics"].get("review") or {}).get("first_outcome") for a in written]
    out.append(Criterion("first_review_ready", "info", f"{sum(f == 'ready_for_approval' for f in first)}/{len(first)}" if first else "n/a", "",
                         "articles the first review found ready for approval (PRD §27.1: measure and set a reference)", required=False))
    costs = [a["cost_usd"] for a in written if a["cost_usd"] is not None]
    out.append(Criterion("cost_per_article", "info", f"${sum(costs) / len(costs):.4f}" if costs else "n/a", "",
                         "mean cost of the cases that produced an article", required=False))
    times = [a["duration_ms"] for a in aij if a["duration_ms"]]
    out.append(Criterion("time_per_case", "info", f"{mean(times) / 1000:.0f} s" if times else "n/a", "", "mean wall time per case",
                         required=False))
    failing = [f"{c['skill']} {c['case_file']} ({c['source']}): {'; '.join(c['failures']) or c['detail']}"
               for c in components.latest(conn, run_id) if c["status"] in ("fail", "error")]
    out.append(Criterion("component_cases", "info", f"{len(failing)} failing", "", "; ".join(failing) or "all checked cases pass or were skipped",
                         required=False))
    return out


def report(result: dict, run: dict, articles: list[dict]) -> str:
    """The gate decision as Markdown, for the owner."""
    lines = [f"# Go/no-go: {result['decision'].upper().replace('_', '-')}", "",
             f"Run `{run['id']}`, {run['created_at']:%Y-%m-%d %H:%M}, mode `{run['mode']}`, model `{run['model']}`, policy {run['policy_version']} "
             f"(gate read with policy {result['policy_version']}), code `{run['code_version'] or 'unknown'}`.", "",
             "Go means: build REST/MCP and the workspace GUI on this method. No-go means a required criterion failed. "
             "Incomplete means nothing failed but something is not measured yet.", "",
             "## Criteria", "", "| Criterion | Status | Value | Threshold | Detail |", "|---|---|---|---|---|"]
    for c in result["criteria"]:
        if c["required"]:
            lines.append(f"| {c['name']} | {c['status']} | {c['value']} | {c['threshold']} | {_cell(c['detail'])} |")
    lines += ["", "## Reported, no threshold", "", "| Measure | Value | Detail |", "|---|---|---|"]
    for c in result["criteria"]:
        if not c["required"]:
            lines.append(f"| {c['name']} | {c['value']} | {_cell(c['detail'])} |")
    lines += ["", "## Cases", "", "| Case | Expected | Approach | Outcome | Final state | Cost | Calls |", "|---|---|---|---|---|---|---|"]
    for a in articles:
        cost = f"${a['cost_usd']:.4f}" if a["cost_usd"] is not None else "n/a"
        lines.append(f"| {a['case_id']} | {a['expected']} | {a['approach']} | {a['outcome']} | {a['final_state'] or ''} | {cost} | {a['model_calls']} |")
    lines.append("")
    return "\n".join(lines)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
