"""The editorial policy (PRD §19): a versioned YAML file, loaded once and checked for the parts code enforces."""

import copy
import string
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from journalist.workspace import STATES

POLICY_PATH = Path(__file__).resolve().parents[2] / "policy" / "editorial-policy.yaml"

DECISIONS = ("factual_news", "investigate", "explainer", "monitor", "aggregate", "route_to_human", "archive", "do_not_proceed")
STOP_REASONS = (
    "questions_resolved", "diminishing_returns", "sources_insufficient", "limit_reached", "cost_share_reached",
    "budget_exceeded", "needs_human_contact", "editorial_risk",
)
EPISTEMIC_CLASSES = ("documented_fact", "attributed", "estimate", "inference", "hypothesis", "contested", "unknown")   # PRD §15.2
REVIEW_OUTCOMES = (
    "ready_for_approval", "requires_research", "requires_corrections", "requires_specialist_review",
    "requires_human_investigation", "insufficient_evidence", "rejected",
)   # PRD §17.3
SEVERITIES = ("blocker", "major", "minor")
MODES = ("journalist", "no_journalist")
DIMENSIONS = (
    "public_interest", "impact", "novelty", "timeliness", "proximity",
    "explanatory_value", "investigative_value", "added_value", "evidence", "feasibility",
)


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Stage:
    model: str | None
    effort: str
    max_tokens: int


@dataclass(frozen=True)
class Policy:
    version: str
    data: dict[str, Any]          # the whole file, for skills to read

    @property
    def triggers(self) -> dict[str, str]:
        return self.data["autonomy"]["mandatory_human_review"]

    @property
    def max_cost_usd(self) -> Decimal:
        return Decimal(str(self.data["budget"]["max_cost_usd"]))

    def stage(self, name: str) -> Stage:
        s = self.data["stages"][name]
        return Stage(model=s.get("model"), effort=s["effort"], max_tokens=int(s["max_tokens"]))

    def apply_gates(self, decision: str, scores: dict[str, int]) -> tuple[str, list[str]]:
        """The decision after the policy's minimum-score gates, and one line per change made."""
        gates = self.data["assessment"]["gates"]
        adjustments: list[str] = []
        seen = set()
        while decision in gates and decision not in seen:
            seen.add(decision)
            short = {d: (scores.get(d, 0), m) for d, m in gates[decision]["min_scores"].items() if scores.get(d, 0) < m}
            if not short:
                break
            fallback = gates[decision]["fallback"]
            detail = ", ".join(f"{d} {got} < {need}" for d, (got, need) in short.items())
            adjustments.append(f"{decision} -> {fallback}: {detail}")
            decision = fallback
        return decision, adjustments

    @property
    def research(self) -> dict[str, Any]:
        return self.data["research"]

    def research_next_state(self, stop_reason: str) -> str:
        return self.data["research"]["next_state"][stop_reason]

    def next_state(self, decision: str) -> str:
        return self.data["assessment"]["next_state"][decision]

    def plannable(self, decision: str) -> bool:
        return decision in self.data["assessment"]["plannable"]

    @property
    def mode(self) -> str:
        return self.data["mode"]

    @property
    def no_journalist(self) -> bool:
        return self.data["mode"] == "no_journalist"

    @property
    def triangulation(self) -> dict[str, Any]:
        return self.data["triangulation"]

    @property
    def drafting(self) -> dict[str, Any]:
        return self.data["drafting"]

    @property
    def review(self) -> dict[str, Any]:
        return self.data["review"]

    @property
    def evaluation(self) -> dict[str, Any]:
        return self.data["evaluation"]

    def for_prompt(self) -> dict[str, Any]:
        """The parts of the policy a skill should reason with; the code-enforced sections stay out."""
        keys = (
            "version", "mission", "domains", "audiences", "public_interest_criteria", "judge_public_interest_apart_from_audience",
            "sources", "verification", "independence", "contraditorio", "autonomy", "publication", "corrections",
            "ai_transparency",
        )
        out = {k: self.data[k] for k in keys if k in self.data}
        t = self.data["triangulation"]
        out["mode"] = {
            "name": self.mode,
            "description": self.data["modes"][self.mode]["description"],
            "triangulation": {"enforced": self.no_journalist, "min_independent_origins": int(t["min_independent_origins"]),
                              "primary_kinds": list(t["primary_kinds"]), "required_for": list(t["required_for"])},
        }
        return out


def load_policy(path: Path = POLICY_PATH, *, mode: str | None = None) -> Policy:
    """Load the policy and apply its mode (the file's `mode`, unless `mode` is given): the mode's contraditório text and
    overrides replace the file's values before the rules are checked."""
    data = yaml.safe_load(path.read_text())
    return Policy(version=str(data["version"]), data=apply_mode(data, mode))


def apply_mode(data: dict, mode: str | None = None) -> dict:
    data = copy.deepcopy(data)
    if mode is not None:
        data["mode"] = mode
    if data.get("mode") not in MODES or set(data.get("modes", {})) != set(MODES):
        raise PolicyError(f"policy mode must be one of {MODES}, and modes must describe exactly those")
    chosen = data["modes"][data["mode"]]
    data["contraditorio"] = chosen["contraditorio"]
    for dotted, value in (chosen.get("overrides") or {}).items():
        *path, last = dotted.split(".")
        node = data
        for key in path:
            if not isinstance(node.get(key), dict):
                raise PolicyError(f"modes.{data['mode']}.overrides: {dotted} is not a path in the policy")
            node = node[key]
        if last not in node:
            raise PolicyError(f"modes.{data['mode']}.overrides: {dotted} is not a path in the policy")
        node[last] = value
    _check(data)
    return data


def _check(data: dict) -> None:
    for key in ("version", "mode", "modes", "triangulation", "autonomy", "assessment", "planning", "budget", "research", "analysis", "checks", "drafting",
                "article_checks", "review", "approval", "correction", "stages", "evaluation"):
        if key not in data:
            raise PolicyError(f"policy is missing {key}")
    a = data["assessment"]
    if set(a["next_state"]) != set(DECISIONS):
        raise PolicyError(f"assessment.next_state must map exactly {DECISIONS}")
    bad = {d: s for d, s in a["next_state"].items() if s not in STATES}
    if bad:
        raise PolicyError(f"assessment.next_state names unknown states {bad}")
    for decision, gate in a["gates"].items():
        if decision not in DECISIONS or gate["fallback"] not in DECISIONS:
            raise PolicyError(f"assessment.gates.{decision}: unknown decision")
        if set(gate["min_scores"]) - set(DIMENSIONS):
            raise PolicyError(f"assessment.gates.{decision}: unknown dimension")
    if set(a["plannable"]) - set(DECISIONS) or set(a["route_to_human_on"]) - set(data["autonomy"]["mandatory_human_review"]):
        raise PolicyError("assessment.plannable or route_to_human_on names something unknown")
    if Decimal(str(data["budget"]["max_cost_usd"])) <= 0:
        raise PolicyError("budget.max_cost_usd must be positive")
    r = data["research"]
    if set(r["next_state"]) != set(STOP_REASONS):
        raise PolicyError(f"research.next_state must map exactly {STOP_REASONS}")
    bad = {k: v for k, v in r["next_state"].items() if v not in STATES}
    if bad:
        raise PolicyError(f"research.next_state names unknown states {bad}")
    if not 0 < float(r["max_cost_share"]) <= 1:
        raise PolicyError("research.max_cost_share must be in (0, 1]")
    for key in ("max_steps_per_question", "stall_iterations", "document_chars", "max_documents_per_step", "search_results"):
        if int(r[key]) < 1:
            raise PolicyError(f"research.{key} must be at least 1")
    c = data["checks"]
    if set(c["next_state"]) != {"passed", "failed"} or set(c["next_state"].values()) - set(STATES):
        raise PolicyError("checks.next_state must map passed and failed to known states")
    if set(c["numbers_fail_for"]) - set(EPISTEMIC_CLASSES):
        raise PolicyError("checks.numbers_fail_for names an unknown epistemic class")
    for key in ("max_claims", "max_evidence", "quote_chars"):
        if int(data["analysis"][key]) < 1:
            raise PolicyError(f"analysis.{key} must be at least 1")
    d = data["drafting"]
    if not d["content_types"] or int(d["max_sentences"]) < 3:
        raise PolicyError("drafting needs content_types and max_sentences of at least 3")
    if set(d["contraditorio_on"]) - set(data["autonomy"]["mandatory_human_review"]):
        raise PolicyError("drafting.contraditorio_on names an unknown trigger")
    if "{targets}" not in d["response_statement"] or "{editor}" not in d["ai_disclosure"]:
        raise PolicyError("drafting.response_statement needs {targets} and drafting.ai_disclosure needs {editor}")
    if "{targets}" not in d["no_contact_statement"] or {"{targets}", "{questions}"} - set(_fields(d["open_questions_statement"])):
        raise PolicyError("drafting.no_contact_statement needs {targets}; drafting.open_questions_statement needs {targets} and {questions}")
    if not d["no_contact_disclosure"].strip():
        raise PolicyError("drafting.no_contact_disclosure must not be empty")
    t = data["triangulation"]
    if int(t["min_independent_origins"]) < 2:
        raise PolicyError("triangulation.min_independent_origins must be at least 2")
    if set(t["required_for"]) - set(EPISTEMIC_CLASSES):
        raise PolicyError("triangulation.required_for names an unknown epistemic class")
    if set(d["next_state"]) != {"passed", "failed"} or set(d["next_state"].values()) - set(STATES):
        raise PolicyError("drafting.next_state must map passed and failed to known states")
    if not 0 <= float(data["article_checks"]["max_unmapped_share"]) <= 1:
        raise PolicyError("article_checks.max_unmapped_share must be in [0, 1]")
    rv = data["review"]
    if set(rv["next_state"]) != set(REVIEW_OUTCOMES) or set(rv["next_state"].values()) - set(STATES):
        raise PolicyError(f"review.next_state must map exactly {REVIEW_OUTCOMES} to known states")
    if set(rv["blocking_severities"]) - set(SEVERITIES) or int(rv["max_rounds"]) < 1:
        raise PolicyError("review.blocking_severities names an unknown severity, or max_rounds is below 1")
    ap = data["approval"]
    if ap["reject_state"] not in STATES or set(ap["return_to"]) - set(STATES) or "approved" in ap["return_to"]:
        raise PolicyError("approval.reject_state and return_to must be known states other than approved")
    if data["correction"]["next_state"] not in STATES:
        raise PolicyError("correction.next_state must be a known state")
    for name in ("assess", "plan", "research", "search", "analyse", "draft", "review", "correct"):
        if name not in data["stages"]:
            raise PolicyError(f"stages.{name} missing")
    _check_evaluation(data["evaluation"])


GATE_SHARES = ("outcome_accuracy", "traceability", "calculations", "factual_accuracy", "claim_evidence_match",
               "no_contact_consistency", "human_review", "labelled_share")
GATE_COUNTS = ("invented_quotes", "serious_unfounded", "invented_sources")
BASELINES = ("baseline_1", "baseline_2")


def _check_evaluation(ev: dict) -> None:
    for key in ("max_analysis_rounds", "max_draft_rounds", "max_review_rounds"):
        if int(ev["pipeline"][key]) < 1:
            raise PolicyError(f"evaluation.pipeline.{key} must be at least 1")
    b = ev["baselines"]
    if int(b["max_tokens"]) < 1000 or int(b["search_max_uses"]) < 1:
        raise PolicyError("evaluation.baselines needs max_tokens of at least 1000 and search_max_uses of at least 1")
    g = ev["gate"]
    if set(g["min_cases"]) != {"article", "no_article"} or min(int(v) for v in g["min_cases"].values()) < 1:
        raise PolicyError("evaluation.gate.min_cases must give at least 1 article and 1 no_article case")
    for key in GATE_SHARES:
        if not 0 <= float(g[key]) <= 1:
            raise PolicyError(f"evaluation.gate.{key} must be a share in [0, 1]")
    for key in GATE_COUNTS:
        if int(g[key]) < 0:
            raise PolicyError(f"evaluation.gate.{key} must not be negative")
    if Decimal(str(g["max_cost_usd"])) <= 0:
        raise PolicyError("evaluation.gate.max_cost_usd must be positive")
    if set(g["beat_baselines"]) - set(BASELINES):
        raise PolicyError(f"evaluation.gate.beat_baselines may only name {BASELINES}")


def _fields(template: str) -> list[str]:
    return ["{" + f + "}" for _, f, _, _ in string.Formatter().parse(template) if f]
