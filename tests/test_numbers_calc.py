from decimal import Decimal as D

import pytest

from journalist.tools import calc, numbers


@pytest.mark.parametrize("text, expected", [
    ("preço de 3.502.899,90 euros", [D("3502899.90")]),
    ("3 502 899,90 €", [D("3502899.90")]),
    ("contract_price: 3502899.90 (documented)", [D("3502899.90")]),
    ("preço base de 4.100.000 euros", [D("4100000")]),
    ("85,4% do preço base", [D("85.4")]),
    ("cerca de 3,5 milhões de euros", [D("3500000")]),
    ("2 mil milhões", [D("2000000000")]),
    ("assinado em 2026-05-05", [D("2026"), D("5"), D("5")]),
    ("5 de maio de 2026, por 100 dias.", [D("5"), D("2026"), D("100")]),
    ("pontos 10.2 e 10.3 da 1.ª fase", [D("10.2"), D("10.3"), D("1")]),
    ("medida C04-I02 do PRR e art.º370", []),           # digits glued to letters are identifiers
    ("sem números", []),
])
def test_numbers_are_read_as_written_in_portuguese(text, expected):
    assert [n.value for n in numbers.extract(text)] == expected


def test_a_rounded_number_stands_for_the_value_it_rounds():
    (millions,) = numbers.extract("3,5 milhões")
    assert numbers.stands_for(millions, D("3502899.90"))
    assert not numbers.stands_for(millions, D("3560000"))
    (pct,) = numbers.extract("85,4%")
    assert numbers.stands_for(pct, D("85.43658292"))
    assert not numbers.stands_for(pct, D("85.46"))
    (exact,) = numbers.extract("3.502.899,90")
    assert numbers.stands_for(exact, D("3502899.9")) and not numbers.stands_for(exact, D("3502899.91"))


def test_unmatched_lists_the_numbers_with_no_value_behind_them():
    values = numbers.values("prorrogação por 45 dias", "contract_price: 3502899.90")
    assert numbers.unmatched("Prorrogado por 45 dias; preço de 3,5 milhões de euros.", values) == []
    assert numbers.unmatched("Prorrogado por 60 dias em 2026.", values) == ["60", "2026"]


def test_calculator_evaluates_arithmetic_over_named_inputs_in_decimal():
    inputs = {"preco": D("3502899.90"), "base": D("4100000")}
    assert calc.rounded(calc.evaluate("preco / base * 100", inputs), 1) == D("85.4")
    assert calc.evaluate("round(base - preco, 0)", inputs) == D("597100")
    assert calc.evaluate("-(2 ** 3) + abs(-1) + max(1, 2) + min(3, 4)", {}) == D("-2")
    assert calc.evaluate("0.1 + 0.2", {}) == D("0.3")            # decimal, not binary floating point
    assert calc.names("round(preco / base * 100, 1)") == {"preco", "base"}


@pytest.mark.parametrize("expression", [
    "__import__('os').system('true')", "preco.real", "outro + 1", "1 / 0", "2 ** 0.5", "2 ** 99", "[1, 2]", "1 if 1 else 2",
    "lambda: 1", "'a' * 3", "1 +", "pow(2, 3)", "1 // 2", "1 < 2",
])
def test_calculator_refuses_anything_but_arithmetic(expression):
    with pytest.raises(calc.CalcError):
        calc.evaluate(expression, {"preco": D(1)})
