"""What a skill is told about a subject before research: the News Radar records behind it, as documents.

Each document carries a `ref` that skills cite and code checks, so a fact in a brief can always be traced to
the record it came from.
"""

from journalist.radar.port import Contract, NoticeItem, RadarClient


def documents(radar: RadarClient | None, radar_ref: dict | None) -> list[dict]:
    if not radar_ref:
        return []
    if radar is None:
        raise ValueError("this assignment refers to News Radar, but no News Radar client is available")
    kind, ref_id = radar_ref.get("kind"), radar_ref.get("id")
    if kind == "notice_item":
        item = radar.get_item(ref_id)
        if item is None:
            raise LookupError(f"News Radar has no notice item {ref_id}")
        return [notice_item_document(item)]
    if kind == "contract":
        contract = radar.get_contract(ref_id)
        if contract is None:
            raise LookupError(f"News Radar has no contract {ref_id}")
        return [contract_document(contract)]
    raise ValueError(f"unknown News Radar reference kind {kind!r}")


def refs(docs: list[dict]) -> set[str]:
    return {d["ref"] for d in docs}


def notice_item_document(item: NoticeItem) -> dict:
    title = " · ".join(p for p in (
        f"Reunião de {item.meeting_date.isoformat()}" if item.meeting_date else None,
        f"ponto {item.number}" if item.number else None,
        item.heading,
    ) if p)
    return {
        "ref": f"radar:item:{item.id}",
        "kind": "notice_item",
        "date": item.meeting_date.isoformat() if item.meeting_date else "",
        "title": title,
        "text": item.text,
        "url": item.official_url or "",
    }


def contract_document(contract: Contract) -> dict:
    lines = []
    for s in sorted(contract.statements, key=lambda s: (s.predicate, s.id)):
        value = (s.object_name or s.object_id) if s.object_id else s.value
        lines.append(f"{s.predicate}: {value} ({s.support})")
    url = next((e.official_url for s in contract.statements for e in s.evidence if e.official_url), None)
    signed = contract.value("signed_on")
    return {
        "ref": f"radar:contract:{contract.base_id}",
        "kind": "contract",
        "date": str(signed) if signed else "",
        "title": str(contract.value("title") or contract.entity.name or f"Contrato {contract.base_id}"),
        "text": "\n".join(lines),
        "url": url or "",
    }


def document_for_ref(radar: RadarClient | None, ref: str) -> dict | None:
    """The News Radar document behind a `radar:item:<id>` or `radar:contract:<id>` ref, as skills were shown it."""
    parts = ref.split(":", 2)
    if radar is None or len(parts) != 3 or parts[0] != "radar":
        return None
    if parts[1] == "item":
        item = radar.get_item(parts[2])
        return notice_item_document(item) if item else None
    if parts[1] == "contract":
        contract = radar.get_contract(parts[2])
        return contract_document(contract) if contract else None
    return None
