import shutil

import pytest

from journalist import skills
from journalist.policy import load_policy
from tests.fakes import assessment_output


def test_shipped_skills_load_with_examples_and_cases():
    assert skills.available() == ["adversarial-review", "analysis", "correction", "editorial-writing", "newsworthiness", "research-planning", "research-step"]
    for name in skills.available():
        s = skills.load(name)
        assert s.examples and s.cases, name
        prompt = s.system_prompt(load_policy())
        assert "Política editorial" in prompt and "Exemplo 1" in prompt


def test_example_outputs_pass_their_own_cases_shape():
    # The newsworthiness example output meets the expectations format used by cases.
    ex = skills.load("newsworthiness").examples[0]["output"]
    assert skills.check_case(ex, {"decision_in": ["investigate"], "min_scores": {"public_interest": 3}}) == []


def test_check_case_reports_each_failure():
    out = assessment_output(decision="factual_news", evidence=2) | {"questions": [{"category": "why"}]}
    failures = skills.check_case(out, {
        "decision_not_in": ["factual_news"],
        "max_scores": {"evidence": 1},
        "includes": {"human_review_triggers": ["accusation"]},
        "min_items": {"questions": 2},
        "any_item": {"questions": {"category": "disconfirming"}},
        "bogus": 1,
    })
    assert len(failures) == 6


def test_malformed_skill_is_rejected(tmp_path):
    shutil.copytree(skills.SKILLS_DIR / "newsworthiness", tmp_path / "newsworthiness")
    (tmp_path / "newsworthiness" / "examples" / "municipio-x-iluminacao.yaml").write_text("input: {subject: x}\noutput: {}\n")
    with pytest.raises(skills.SkillError, match="example"):
        skills.load("newsworthiness", tmp_path)
    with pytest.raises(skills.SkillError, match="no skill"):
        skills.load("missing", tmp_path)
