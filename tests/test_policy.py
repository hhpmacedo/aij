from decimal import Decimal

import pytest
import yaml

from journalist import policy as pol


def test_shipped_policy_loads():
    p = pol.load_policy()
    assert p.version
    assert p.max_cost_usd == Decimal("5.00")
    assert p.stage("plan").max_tokens > 0
    assert "named_company_contract_change" in p.triggers
    assert "assessment" not in p.for_prompt()   # code-enforced rules are not shown to the model


def test_gates_fall_back_until_met():
    p = pol.load_policy()
    s = dict.fromkeys(pol.DIMENSIONS, 2)
    assert p.apply_gates("factual_news", s) == ("factual_news", [])
    decision, why = p.apply_gates("factual_news", s | {"evidence": 0})
    assert decision == "investigate" and why == ["factual_news -> investigate: evidence 0 < 2"]
    decision, why = p.apply_gates("factual_news", s | {"evidence": 0, "investigative_value": 1})
    assert decision == "monitor" and len(why) == 2
    assert p.apply_gates("archive", dict.fromkeys(pol.DIMENSIONS, 0)) == ("archive", [])


def test_closed_is_never_the_default_outcome():
    p = pol.load_policy()
    assert "closed" not in {p.next_state(d) for d in pol.DECISIONS}
    assert "closed" not in {p.research_next_state(r) for r in pol.STOP_REASONS}
    assert "closed" not in set(p.review["next_state"].values()) | {p.data["approval"]["reject_state"]}
    assert "approved" not in set(p.review["next_state"].values())     # only a person approves


@pytest.mark.parametrize("mutate", [
    lambda d: d["assessment"]["next_state"].pop("archive"),
    lambda d: d["assessment"]["next_state"].update(archive="gone"),
    lambda d: d["assessment"]["gates"]["investigate"]["min_scores"].update(charisma=1),
    lambda d: d["assessment"]["route_to_human_on"].append("unknown_trigger"),
    lambda d: d["budget"].update(max_cost_usd="0"),
    lambda d: d["research"]["next_state"].pop("editorial_risk"),
    lambda d: d["research"]["next_state"].update(questions_resolved="publishing"),
    lambda d: d["research"].update(max_cost_share=1.5),
    lambda d: d["research"].update(stall_iterations=0),
    lambda d: d["stages"].pop("search"),
    lambda d: d["review"]["next_state"].pop("rejected"),
    lambda d: d["review"].update(blocking_severities=["fatal"]),
    lambda d: d["drafting"].update(response_statement="Sem resposta."),
    lambda d: d["drafting"]["contraditorio_on"].append("gossip"),
    lambda d: d["approval"]["return_to"].append("approved"),
    lambda d: d["stages"].pop("review"),
])
def test_bad_policy_is_rejected(tmp_path, mutate):
    data = yaml.safe_load(pol.POLICY_PATH.read_text())
    mutate(data)
    path = tmp_path / "policy.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    with pytest.raises(pol.PolicyError):
        pol.load_policy(path)
