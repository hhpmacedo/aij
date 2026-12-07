"""Contract tests against the local News Radar database. They fail when News Radar's schema or read layer moves."""

from decimal import Decimal

import psycopg
import pytest

from journalist.config import load_settings
from journalist.radar.db_adapter import DbRadarClient

EVORA_NIF = "504828576"
CONTRACT = "15525520"   # Unidade de Saúde Pública works (News Radar discovery); the Rossio slice case is 14783014


@pytest.fixture(scope="module")
def radar():
    try:
        client = DbRadarClient(load_settings().radar_database_url)
    except psycopg.OperationalError as exc:
        pytest.skip(f"News Radar database not reachable: {exc}")
    yield client
    client.close()


def test_entity_by_nif(radar):
    evora = radar.get_entity(EVORA_NIF)
    assert evora.identifiers["nif"] == EVORA_NIF
    assert evora.resolution == "identified"
    assert radar.get_entity(evora.id) == evora
    assert radar.get_entity("000000000") is None


def test_contract_has_statements_each_with_evidence(radar):
    contract = radar.get_contract(CONTRACT)
    assert contract.entity.identifiers["base_contract"] == CONTRACT
    assert contract.statements
    for s in contract.statements:
        assert s.evidence, f"{s.predicate} has no evidence"
        assert all(len(e.sha256) == 64 for e in s.evidence)
    assert Decimal(str(contract.value("contract_price"))) > 0
    assert {"AWARDED", "AWARDED_TO"} <= {s.predicate for s in contract.statements}
    assert radar.get_contract("0") is None


def test_contracts_by_buyer_include_the_contract(radar):
    found = radar.contracts(buyer=EVORA_NIF)
    assert CONTRACT in {c.base_id for c in found}
    assert radar.contracts(buyer="000000000") == []


def test_notice_items_point_into_their_document(radar):
    items = radar.search_items("Trabalhos a Menos")
    assert items
    item = items[0]
    notice = radar.get_notice(item.document_version_id)
    assert item.id in {i.id for i in notice.items}
    assert len(notice.sha256) == 64
    assert all({"page", "start", "end"} <= set(span) for span in item.spans)
    assert radar.get_notice("1900-01-01") is None


def test_item_by_id_matches_search(radar):
    item = radar.search_items("Trabalhos a Menos")[0]
    assert radar.get_item(item.id) == item
    assert radar.get_item("itm_missing") is None


def test_connection_is_read_only(radar):
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        radar._conn.execute("CREATE TABLE should_not_exist (x int)")
