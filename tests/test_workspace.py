import pytest

from journalist import db, workspace


def test_migrate_is_idempotent(conn):
    assert db.migrate(conn) == []


def test_manual_assignment_starts_discovered_with_history(conn):
    a = workspace.create_assignment(conn, "Obras no Rossio", actor="ana")
    assert (a["origin"], a["state"], a["radar_ref"]) == ("manual", "discovered", None)
    assert [(h["from_state"], h["to_state"], h["actor"]) for h in workspace.history(conn, a["id"])] == [(None, "discovered", "ana")]


def test_radar_assignment_keeps_reference(conn):
    a = workspace.create_assignment(conn, "x", actor="ana", radar_ref={"kind": "contract", "id": "15525520"})
    assert a["origin"] == "radar"
    assert a["radar_ref"] == {"kind": "contract", "id": "15525520"}


def test_transition_records_from_and_to_and_can_go_back(conn):
    a = workspace.create_assignment(conn, "x", actor="ana")
    workspace.transition(conn, a["id"], "verifying", "claims ready", "engine@0")
    back = workspace.transition(conn, a["id"], "researching", "claim failed verification", "engine@0")
    assert back["state"] == "researching"
    assert [(h["from_state"], h["to_state"]) for h in workspace.history(conn, a["id"])] == [
        (None, "discovered"), ("discovered", "verifying"), ("verifying", "researching"),
    ]


def test_transition_rejects_unknown_state_and_closed_assignment(conn):
    a = workspace.create_assignment(conn, "x", actor="ana")
    with pytest.raises(ValueError):
        workspace.transition(conn, a["id"], "done", "r", "ana")
    workspace.transition(conn, a["id"], "closed", "no story", "ana")
    with pytest.raises(ValueError):
        workspace.transition(conn, a["id"], "researching", "r", "ana")
    with pytest.raises(LookupError):
        workspace.transition(conn, "asg_missing", "triaged", "r", "ana")
