"""The reference set (PRD §28.2): cases under eval/reference/, each a subject from News Radar and what should come of it.

    id, name, subject
    radar_ref: {kind: contract, id} | {kind: notice_item, id} | {kind: notice_item, notice: YYYY-MM-DD, number}
    expected: article | no_article
    traits: [...]            what the case exercises
    reviewer_notes: ...      for the person labelling and reviewing; not machine-checked
"""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from journalist.radar.port import RadarClient

EVAL_DIR = Path(__file__).resolve().parents[3] / "eval"
REFERENCE_DIR = EVAL_DIR / "reference"
EXPECTED = ("article", "no_article")


class ReferenceError(ValueError):
    pass


@dataclass(frozen=True)
class Case:
    id: str
    name: str
    subject: str
    radar_ref: dict
    expected: str
    traits: tuple[str, ...] = ()
    reviewer_notes: str = ""
    file: str = field(default="", compare=False)


def load(reference_dir: Path = REFERENCE_DIR) -> list[Case]:
    cases = []
    for path in sorted(reference_dir.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text())
        missing = [k for k in ("id", "subject", "radar_ref", "expected") if not raw.get(k)]
        if missing:
            raise ReferenceError(f"{path.name}: missing {', '.join(missing)}")
        if raw["expected"] not in EXPECTED:
            raise ReferenceError(f"{path.name}: expected must be one of {EXPECTED}")
        if raw["id"] != path.stem:
            raise ReferenceError(f"{path.name}: id {raw['id']!r} must match the file name")
        cases.append(Case(raw["id"], raw.get("name", raw["id"]), raw["subject"], dict(raw["radar_ref"]), raw["expected"],
                          tuple(raw.get("traits", [])), raw.get("reviewer_notes", ""), path.name))
    return cases


def select(cases: list[Case], ids: list[str] | None) -> list[Case]:
    if not ids:
        return cases
    known = {c.id: c for c in cases}
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise ReferenceError(f"no reference case {', '.join(unknown)}; known: {', '.join(known)}")
    return [known[i] for i in ids]


def resolve(radar: RadarClient | None, ref: dict) -> dict:
    """The ref as an assignment stores it: {kind, id}. A notice item named by meeting date and number is looked up."""
    if ref.get("id"):
        return {"kind": ref["kind"], "id": str(ref["id"])}
    if ref.get("kind") != "notice_item" or not ref.get("notice") or not ref.get("number"):
        raise ReferenceError(f"cannot resolve {ref}: give an id, or a notice date and item number")
    if radar is None:
        raise ReferenceError(f"{ref} needs News Radar to resolve")
    notice = radar.get_notice(str(ref["notice"]))
    if notice is None:
        raise ReferenceError(f"News Radar has no notice {ref['notice']}")
    item = next((i for i in notice.items if i.number == str(ref["number"])), None)
    if item is None:
        raise ReferenceError(f"notice {ref['notice']} has no item {ref['number']}")
    return {"kind": "notice_item", "id": item.id}
