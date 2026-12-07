"""Test doubles: a model that returns canned structured output, and an in-memory News Radar."""

import copy
from datetime import date, datetime, timezone
from decimal import Decimal

from journalist import llm
from journalist.radar.port import Contract, Entity, Evidence, NoticeItem, Statement


class FakeModel:
    """Returns the queued outputs in order, as structured output; records every request."""

    provider = "fake"

    def __init__(self, *outputs, usage=llm.Usage(2000, 800)):
        self.outputs = list(outputs)
        self.usage = usage
        self.requests = []

    def complete(self, **kwargs):
        self.requests.append(kwargs)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return llm.Completion(
            text="", data=copy.deepcopy(out), tool_calls=[], stop_reason="end_turn", served_model=kwargs["model"],
            usage=self.usage, request_id="req_fake",
        )


ITEM = NoticeItem(
    id="itm_a1", document_version_id="dv_1", meeting_date=date(2026, 9, 3), number="10.3", section="Obras",
    heading="Prorrogação de prazo", text="Prorrogação do prazo de execução da empreitada do Rossio de S. Brás, 1.ª fase.",
    spans=[{"page": 4, "start": 10, "end": 90}], official_url="https://example.invalid/aviso.pdf",
)


def _statement(predicate, value=None, obj=None):
    ev = Evidence("dv_c", "a" * 64, datetime(2026, 12, 5, tzinfo=timezone.utc), "base", "https://example.invalid/base/1", {}, None, "supports")
    return Statement(f"st_{predicate}", predicate, "ent_c", "Contrato", obj and "ent_s", obj, value, "observed", "documented", "accepted",
                     datetime(2026, 12, 5, tzinfo=timezone.utc), (ev,))


CONTRACT = Contract(
    base_id="14783014",
    entity=Entity("ent_c", "contract", "Rossio de S. Brás 1.ª fase", "identified", {"base_contract": "14783014"}, ()),
    statements=(_statement("contract_price", Decimal("3502899.90")), _statement("execution_days", 100), _statement("AWARDED_TO", obj="Empresa S.A.")),
)


class FakeRadar:
    def get_item(self, item_id):
        return ITEM if item_id == ITEM.id else None

    def get_contract(self, base_id):
        return CONTRACT if base_id == CONTRACT.base_id else None


def scores(**overrides):
    base = {d: 2 for d in ("public_interest", "impact", "novelty", "timeliness", "proximity", "explanatory_value",
                           "investigative_value", "added_value", "evidence", "feasibility")}
    base.update(overrides)
    return {d: {"score": s, "reason": f"razão para {d}"} for d, s in base.items()}


def assessment_output(decision="investigate", refs=("radar:item:itm_a1",), triggers=("named_company_contract_change",), **score_overrides):
    return {
        "scores": scores(**score_overrides),
        "decision": decision,
        "reason": "Prazo prorrogado sem causa pública.",
        "evidence_refs": list(refs),
        "open_questions": ["Qual a causa?"],
        "human_review_triggers": list(triggers),
        "aggregate_with": "",
    }


def brief_output(n_questions=3, fact_refs=("radar:item:itm_a1",)):
    return {
        "subject": "Rossio",
        "relevance": "Obra pública com prazo prorrogado.",
        "main_question": "Porque foi prorrogado o prazo?",
        "known_facts": [{"fact": "Foi aprovada uma prorrogação.", "refs": list(fact_refs)}],
        "unknowns": ["Data de consignação."],
        "hypotheses": [{"statement": "Atraso de materiais.", "would_support": ["Ata"], "would_refute": ["Outra causa na ata"]}],
        "questions": [
            {"text": f"Pergunta {i}", "category": "disconfirming" if i == 1 else "why", "priority": min(i, 5), "rationale": "r", "suggested_sources": ["Ata"]}
            for i in range(1, n_questions + 1)
        ],
        "potential_sources": [{"name": "Ata completa", "kind": "council_minutes", "why": "fundamentação"}],
        "methods": ["Cronologia"],
        "limitations": ["Consignação pode não ser pública."],
        "editorial_risks": ["Tratar atraso como irregularidade."],
        "completion_criteria": ["Causa documentada ou confirmada como não pública."],
    }
