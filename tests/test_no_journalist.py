"""Increment 5b: operating without a journalist. Nobody contacts people to verify; facts need triangulation signals
(a primary record or independent origins), and the article says plainly what was not verified with the people involved."""

import copy

import pytest
import yaml

from journalist import workspace
from journalist.engine import story
from journalist.policy import POLICY_PATH, PolicyError, apply_mode, load_policy
from tests.test_analyse import by_subject, calculation, case, claim, good_claims, output, results  # noqa: F401  (fixtures)
from tests.test_analyse import run as run_analysis
from tests.test_story import S, article, do_draft, drafting  # noqa: F401  (fixtures)


@pytest.fixture()
def policy():
    return load_policy()


# --- Policy ----------------------------------------------------------------------------------------------


def test_the_default_mode_is_no_journalist_and_applies_its_overrides():
    p = load_policy()
    assert p.mode == "no_journalist" and p.no_journalist
    assert p.research_next_state("needs_human_contact") == "analysing"
    assert "não foram contactadas" in p.data["contraditorio"]
    prompt = p.for_prompt()
    assert prompt["mode"]["name"] == "no_journalist" and prompt["mode"]["triangulation"]["enforced"] is True
    assert prompt["contraditorio"] == p.data["contraditorio"]

    j = load_policy(mode="journalist")
    assert not j.no_journalist and j.research_next_state("needs_human_contact") == "awaiting_human_review"
    assert "pedido de informação para um humano enviar" in j.data["contraditorio"]
    assert j.for_prompt()["mode"]["triangulation"]["enforced"] is False


def test_mode_and_overrides_are_checked():
    raw = yaml.safe_load(POLICY_PATH.read_text())
    with pytest.raises(PolicyError, match="mode must be one of"):
        apply_mode(raw, "robot")
    bad = copy.deepcopy(raw)
    bad["modes"]["no_journalist"]["overrides"] = {"research.next_state.no_such_reason": "analysing"}
    with pytest.raises(PolicyError, match="not a path"):
        apply_mode(bad)
    bad = copy.deepcopy(raw)
    bad["modes"]["no_journalist"]["overrides"] = {"research.next_state.needs_human_contact": "nowhere"}
    with pytest.raises(PolicyError, match="unknown states"):
        apply_mode(bad)
    bad = copy.deepcopy(raw)
    bad["triangulation"]["min_independent_origins"] = 1
    with pytest.raises(PolicyError, match="at least 2"):
        apply_mode(bad)
    assert raw["mode"] == "no_journalist"          # apply_mode does not change what it is given


# --- Claim checks ----------------------------------------------------------------------------------------


def test_a_fact_resting_on_one_press_report_fails_triangulation(conn, policy, case):
    a, ev = case
    claims = good_claims(ev) + [claim("C7", "A câmara aprovou a prorrogação do prazo da obra por 45 dias.", evidence=[(ev["news"], "supports")])]
    out, _ = run_analysis(conn, policy, a, output(claims, [calculation()]))
    tri = by_subject(out.check_run, "triangulation")
    assert tri["C7"]["status"] == "fail" and "1 independent origin" in tri["C7"]["detail"]
    assert tri["C1"]["status"] == "pass" and tri["C1"]["detail"] == "primary record"            # the council minutes
    assert "C3" not in tri                                         # computed from C1 and C2, which are checked themselves
    assert "C5" not in tri and "C6" not in tri                     # attributed and inference are not required to triangulate
    assert out.state == "verifying"


def test_the_same_report_classed_attributed_passes(conn, policy, case):
    a, ev = case
    claims = good_claims(ev) + [claim("C7", "Segundo o Jornal de Évora, a câmara aprovou a prorrogação do prazo da obra por 45 dias.",
                                      "attributed", evidence=[(ev["news"], "supports")], attributed_to="Jornal de Évora")]
    out, _ = run_analysis(conn, policy, a, output(claims, [calculation()]))
    assert out.check_run["passed"] and out.state == "drafting"


def test_journalist_mode_does_not_run_the_triangulation_check(conn, case):
    policy = load_policy(mode="journalist")
    a, ev = case
    claims = good_claims(ev) + [claim("C7", "A câmara aprovou a prorrogação do prazo da obra por 45 dias.", evidence=[(ev["news"], "supports")])]
    out, _ = run_analysis(conn, policy, a, output(claims, [calculation()]))
    assert results(out.check_run, "triangulation") == [] and out.check_run["passed"]


# --- Article ---------------------------------------------------------------------------------------------


def test_the_article_says_who_was_not_contacted_and_what_stayed_open(conn, policy, drafting):
    a, _ = drafting
    out, model = do_draft(conn, policy, a, article())
    v = out.story_version
    assert out.state == "reviewing" and out.check_run["passed"], results(out.check_run, status="fail")
    assert v["verification_mode"] == "no_journalist"
    responses = [s["text"] for s in v["sentences"] if s["kind"] == "response"]
    assert len(responses) == 2
    assert responses[0].startswith("Câmara Municipal de Évora e Empresa S.A. não foram contactados para esta versão")
    assert responses[1] == "Ficou por esclarecer junto de Câmara Municipal de Évora e Empresa S.A.: Qual a data de consignação."
    assert "pedido não tinha sido enviado" not in " ".join(responses)
    contra = results(out.check_run, "contraditorio")[0]
    assert contra["status"] == "pass" and contra["detail"].startswith("not contacted (no_journalist)")

    from tests.test_story import sent
    assert sent(model)["contraditorio"]["mode"] == "no_journalist"

    md = story.render(conn, a["id"], policy)
    assert policy.drafting["no_contact_disclosure"] in md


def test_without_targets_the_disclosure_still_says_nobody_was_contacted(conn, policy, drafting):
    a, _ = drafting
    out, _ = do_draft(conn, policy, a, article(targets=()))
    # The policy's triggers apply to this analysis, so leaving out who is concerned still fails.
    assert results(out.check_run, "contraditorio")[0]["status"] == "fail"
    assert not [s for s in out.story_version["sentences"] if s["kind"] == "response"]
    assert policy.drafting["no_contact_disclosure"] in story.render(conn, a["id"], policy)


def test_a_sentence_claiming_contact_fails_and_contact_between_others_warns(conn, policy, drafting):
    a, _ = drafting
    body = [{"sentences": [
        S("O contrato foi celebrado por 3.502.899,90 euros, 85,4% do preço base de 4,1 milhões de euros.", ["C1", "C2", "C3"]),
        S("Contactada pelo AI Journalist, a empresa não quis comentar.", [], "transition"),
        S("Segundo a ata, a prorrogação deve-se a atrasos no fornecimento de materiais, e a câmara não respondeu à oposição.", ["C5"]),
    ]}]
    out, _ = do_draft(conn, policy, a, article(body=body))
    nc = {r["subject"]: r["status"] for r in results(out.check_run, "no_contact_claims")}
    assert nc == {"S4": "fail", "S5": "warn"}
    assert out.state == "drafting"


def test_a_correction_keeps_the_mode_its_version_was_written_in(conn, drafting):
    """A version drafted in journalist mode stays so after a correction made under the no_journalist default, since its
    response sentence is carried over unchanged."""
    from tests.test_story import approved
    from journalist.engine import correct
    from tests.fakes import FakeModel, ResearchRadar
    from tests.test_research import MODEL
    a, ev = drafting
    journalist = load_policy(mode="journalist")
    approved(conn, journalist, a)
    assert workspace.get_story_version(conn, a["id"])["verification_mode"] == "journalist"
    model = FakeModel({"replacements": [], "notice": "A notícia deixou de ser citada.", "summary": "Sem alterações."})
    out = correct.correct(conn, model, ResearchRadar(), a["id"], policy=load_policy(), default_model=MODEL, actor="Hugo",
                          reason="Notícia retirada.", evidence=ev["news"])
    assert out.story_version["verification_mode"] == "journalist"
    assert workspace.get_story_version(conn, a["id"])["kind"] == "correction"
