"""RadarClient over News Radar's own read layer and database, read-only.

This is the only module that imports `radar`. News Radar is unreleased and its schema moves; when it does,
this file and tests/test_radar_adapter.py are where it shows.
"""

import psycopg
from psycopg.rows import dict_row
from radar import queries

from journalist.radar.port import Contract, ContractSummary, Entity, Evidence, Notice, NoticeItem, Statement


class DbRadarClient:
    def __init__(self, database_url: str):
        self._conn = psycopg.connect(
            database_url, row_factory=dict_row, autocommit=True, options="-c default_transaction_read_only=on"
        )

    def close(self) -> None:
        self._conn.close()

    def get_entity(self, ref: str) -> Entity | None:
        row = queries.entity_detail(self._conn, ref)
        return _entity(row) if row else None

    def search_items(self, text: str) -> list[NoticeItem]:
        return [
            NoticeItem(
                id=r["id"], document_version_id=r["version_id"], meeting_date=r["meeting_date"], number=r["number"],
                section=r["section"], heading=r["heading"], text=r["text"], spans=r["spans"], official_url=r["official_url"],
            )
            for r in queries.search_items(self._conn, text)
        ]

    def get_item(self, item_id: str) -> NoticeItem | None:
        """One notice item by id. `radar.queries` has no lookup by item id, so the item's notice is found here."""
        row = self._conn.execute("SELECT document_version_id FROM document_item WHERE id = %s", (item_id,)).fetchone()
        notice = self.get_notice(row["document_version_id"]) if row else None
        return next((i for i in notice.items if i.id == item_id), None) if notice else None

    def get_notice(self, ref: str) -> Notice | None:
        """`ref` is a meeting date (YYYY-MM-DD) or a document version id. The first match is returned."""
        found = queries.notice_items(self._conn, ref)
        if not found:
            return None
        n = found[0]
        return Notice(
            document_version_id=n["version_id"], title=n["title"], official_url=n["official_url"],
            meeting_date=n["meeting_date"], meeting_type=n["meeting_type"], parse_status=n["status"],
            sha256=n["sha256"], fetched_at=n["fetched_at"],
            items=tuple(
                NoticeItem(
                    id=i["id"], document_version_id=n["version_id"], meeting_date=n["meeting_date"], number=i["number"],
                    section=i["section"], heading=i["heading"], text=i["text"], spans=i["spans"], official_url=n["official_url"],
                )
                for i in n["items"]
            ),
        )

    def contracts(self, *, buyer=None, supplier=None, search=None, year=None) -> list[ContractSummary]:
        return [
            ContractSummary(
                base_id=r["base_id"], entity_id=r["entity_id"], title=r["title"], signed_on=r["signed_on"],
                contract_price=r["contract_price"], suppliers=r["suppliers"],
            )
            for r in queries.contracts(self._conn, buyer=buyer, supplier=supplier, search=search, year=year)
        ]

    def get_contract(self, base_id: str) -> Contract | None:
        detail = queries.contract_detail(self._conn, base_id)
        if detail is None:
            return None
        entity = queries.entity_detail(self._conn, detail["entity"]["id"])
        return Contract(
            base_id=base_id,
            entity=_entity(entity),
            statements=tuple(
                Statement(
                    id=s["id"], predicate=s["predicate"], subject_id=s["subject_id"], subject_name=s["subject_name"],
                    object_id=s["object_id"], object_name=s["object_name"], value=s["value"], origin=s["origin"],
                    support=s["support"], review_status=s["review_status"], recorded_at=s["recorded_at"],
                    evidence=tuple(
                        Evidence(
                            document_version_id=e["document_version_id"], sha256=e["sha256"], fetched_at=e["fetched_at"],
                            document=e["document"], official_url=e["official_url"], locator=e["locator"],
                            quote=e["quote"], stance=e["stance"],
                        )
                        for e in s["evidence"]
                    ),
                )
                for s in detail["statements"]
            ),
        )


def _entity(row: dict) -> Entity:
    return Entity(
        id=row["id"], type=row["type"], name=row["name"], resolution=row["resolution"],
        identifiers={i["scheme"]: i["value"] for i in row["identifiers"]},
        aliases=tuple(row["aliases"]),
    )
