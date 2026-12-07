"""What AI Journalist needs from News Radar, independent of how it is reached.

The shapes follow News Radar's planned operations (its PRD §16 and §17). Today they are served by
`db_adapter.DbRadarClient`; when News Radar ships REST/MCP, an HTTP client implements the same protocol.
Everything returned is a reference into News Radar: ids, official URLs and hashes, never an independent copy.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol


@dataclass(frozen=True)
class Entity:
    id: str
    type: str
    name: str | None
    resolution: str                      # identified | unresolved
    identifiers: dict[str, str]          # scheme -> value, e.g. {"nif": "504828576"}
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class NoticeItem:
    id: str
    document_version_id: str
    meeting_date: date | None
    number: str | None
    section: str | None
    heading: str | None
    text: str
    spans: list[dict]                    # [{page, start, end}] into the archived document text
    official_url: str | None


@dataclass(frozen=True)
class Notice:
    document_version_id: str
    title: str | None
    official_url: str | None
    meeting_date: date | None
    meeting_type: str | None
    parse_status: str                    # ok | review | unreliable
    sha256: str
    fetched_at: datetime
    items: tuple[NoticeItem, ...]


@dataclass(frozen=True)
class ContractSummary:
    base_id: str
    entity_id: str
    title: str | None
    signed_on: str | None
    contract_price: Decimal | None
    suppliers: str | None


@dataclass(frozen=True)
class Evidence:
    document_version_id: str
    sha256: str
    fetched_at: datetime
    document: str
    official_url: str | None
    locator: Any
    quote: str | None
    stance: str                          # supports | contradicts


@dataclass(frozen=True)
class Statement:
    id: str
    predicate: str
    subject_id: str
    subject_name: str | None
    object_id: str | None
    object_name: str | None
    value: Any
    origin: str                          # observed | extracted | inferred
    support: str                         # documented | corroborated | unverified | contested
    review_status: str
    recorded_at: datetime
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class Contract:
    base_id: str
    entity: Entity
    statements: tuple[Statement, ...]

    def value(self, predicate: str) -> Any:
        """The literal value of a single-valued predicate, or None."""
        return next((s.value for s in self.statements if s.predicate == predicate and s.object_id is None), None)


class RadarClient(Protocol):
    def get_entity(self, ref: str) -> Entity | None: ...
    def search_items(self, text: str) -> list[NoticeItem]: ...
    def get_item(self, item_id: str) -> NoticeItem | None: ...
    def get_notice(self, ref: str) -> Notice | None: ...
    def contracts(
        self, *, buyer: str | None = None, supplier: str | None = None, search: str | None = None, year: int | None = None
    ) -> list[ContractSummary]: ...
    def get_contract(self, base_id: str) -> Contract | None: ...
