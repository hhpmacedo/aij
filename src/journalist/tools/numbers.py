"""Numbers as written in Portuguese text, and whether one number stands for another.

Used by the deterministic checks (technical-discovery §4.4): every number in a claim must match a number in its
evidence, in a claim it depends on, or in its calculation. Written forms handled:

    3.502.899,90   3 502 899,90   3502899.90   85,4%   100   3,5 milhões   2026-05-05

A comma is always the decimal mark. A dot is a thousands separator when it groups digits in threes
(4.100.000), else a decimal point (3502899.90, as News Radar renders values). Digits glued to letters
(C04-I02, art.º 370) are kept as identifiers, not numbers. A rounded number matches the value it rounds:
"3,5 milhões" matches 3502899.90 and "85,4" matches 85.4357.
"""

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_SEP = "[.   ]"
_TOKEN = re.compile(
    rf"(?<![\w.,])(\d{{1,3}}(?:{_SEP}\d{{3}})+(?:,\d+)?|\d+,\d+|\d+\.\d+|\d+)(?![\w])"
    r"(?:\s+(mil milhões|milhões|milhão|mil)\b)?"
)
_SCALE = {None: Decimal(1), "mil": Decimal(1000), "milhão": Decimal(10) ** 6, "milhões": Decimal(10) ** 6,
          "mil milhões": Decimal(10) ** 9}


@dataclass(frozen=True)
class Number:
    raw: str              # as written, scale word included
    written: Decimal      # the digits' value, before scale
    decimals: int         # decimal places as written
    scale: Decimal

    @property
    def value(self) -> Decimal:
        return self.written * self.scale


def parse_token(token: str) -> tuple[Decimal, int]:
    t = re.sub(r"[   ]", "", token)
    if "," in t:
        whole, frac = t.replace(".", "").split(",", 1)
        return Decimal(f"{whole}.{frac}"), len(frac)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        return Decimal(t.replace(".", "")), 0
    if "." in t:
        return Decimal(t), len(t.split(".", 1)[1])
    return Decimal(t), 0


def extract(text: str) -> list[Number]:
    out = []
    for m in _TOKEN.finditer(text):
        try:
            written, decimals = parse_token(m.group(1))
        except InvalidOperation:
            continue
        out.append(Number(m.group(0), written, decimals, _SCALE[m.group(2)]))
    return out


def stands_for(written: Number, value: Decimal) -> bool:
    """True if `written` is `value`, exactly or rounded to the places it was written with."""
    if written.value == value:
        return True
    step = Decimal(1).scaleb(-written.decimals)
    try:
        return (value / written.scale).quantize(step, rounding=ROUND_HALF_UP) == written.written
    except InvalidOperation:
        return False


def unmatched(text: str, values: list[Decimal]) -> list[str]:
    """Numbers written in `text` that stand for none of `values`."""
    return [n.raw for n in extract(text) if not any(stands_for(n, v) for v in values)]


def values(*texts: str) -> list[Decimal]:
    return [n.value for t in texts for n in extract(t)]
