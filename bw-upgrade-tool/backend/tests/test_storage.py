"""Where the test records are kept. The Oracle tests need BWU_TEST_ORACLE, see conftest.py."""
import json
import threading

import pytest
from conftest import ORACLE, clean_oracle, new_tool

from bwupgrade.records import LocalRecords, protect, unprotect

T = "/api/testing/DEV"
CASE = {"name": "Order flow", "steps": [{"do": "Send"}]}
oracle = pytest.mark.skipif(not ORACLE, reason="BWU_TEST_ORACLE is not set")


def fill(tool):
    a = tool.find("apps", env="DEV")
    tool.http.post(f"{T}/cases", json={**CASE, "app_id": a["id"], "description": "é" * 4000})
    tool.http.post(f"{T}/cycles", json={"name": "R", "start": "2027-01-04", "end": "2027-01-08", "fill": True})
    f = tool.http.post(f"{T}/files", params={"name": "a.pdf", "app_id": a["id"]}, content=b"%PDF" + bytes(3_000_000)).json()
    run = tool.http.get(T).json()["testruns"][0]
    assert tool.http.post(f"{T}/results", json={"run_ids": [run["id"]], "result": "Passed"}).status_code == 200
    return a, f


def test_choice_is_asked_once_and_survives_a_reset(tool, tmp_path):
    assert tool.state()["storage"]["kind"] is None
    assert tool.http.put("/api/storage", json={"kind": "local"}).json()["copied"] == 0
    tool.http.post("/api/simulation/reset")
    assert tool.state()["storage"]["kind"] == "local"
    assert new_tool(tmp_path).state()["storage"]["kind"] == "local"


def test_bad_details_are_explained(tool):
    body = {"kind": "oracle", "host": "127.0.0.1", "port": 1, "service": "X", "user": "U"}
    assert "Enter the password" in tool.http.post("/api/storage/check", json=body).json()["error"]
    r = tool.http.put("/api/storage", json={**body, "password": "hunter2"})
    assert r.status_code == 409 and "did not answer" in r.json()["error"] and "hunter2" not in r.text
    assert tool.state()["storage"]["kind"] is None, "a failed choice changes nothing"


def test_password_is_kept_but_not_shown():
    kept = protect("p@ss wörd")
    assert unprotect(kept) == "p@ss wörd" and "p@ss" not in kept


def test_app_details_stay_with_the_tests(tool):
    """On another computer the Apps tab is empty, or gives the same app another id."""
    a, _ = fill(tool)
    tool.store.delete("apps", a["id"])
    mine = next(x for x in tool.http.get(T).json()["apps"] if x["id"] == a["id"])
    assert (mine["name"], mine["state"]) == (a["name"], None)
    tool.store.put("apps", {**a, "id": "other", "state": "moved"})
    same = [x for x in tool.http.get(T).json()["apps"] if x["name"] == a["name"]]
    assert [(x["id"], x["state"]) for x in same] == [(a["id"], "moved")]


@oracle
def test_records_move_to_oracle_and_stay_there(tool, tmp_path):
    clean_oracle()
    a, f = fill(tool)
    before = tool.http.get(T).json()
    assert tool.http.post("/api/storage/check", json={"kind": "oracle", **ORACLE}).json()["there"] == 0
    out = tool.http.put("/api/storage", json={"kind": "oracle", **ORACLE}).json()
    assert out["copied"] == 5
    assert tool.http.get(T).json() == before
    assert len(tool.http.get(f"{T}/files/{f['id']}").content) == 3_000_004
    saved = (tmp_path / "simulation" / "storage.json").read_text()
    assert ORACLE["password"] not in saved and "secret" not in json.dumps(tool.state()["storage"])
    # After a restart it signs in by itself.
    again = new_tool(tmp_path)
    assert again.http.get(T).json() == before
    # A second computer finds the same records, without a copy.
    other = new_tool(tmp_path / "other")
    assert other.http.put("/api/storage", json={"kind": "oracle", **ORACLE}).json() == {"copied": 0, "there": 5}
    assert [c["name"] for c in other.http.get(T).json()["cases"]] == ["Order flow"]
    # Going back needs a clear yes, because this computer still has its older records.
    assert tool.http.put("/api/storage", json={"kind": "local"}).status_code == 409
    assert tool.http.put("/api/storage", json={"kind": "local", "use_existing": True}).status_code == 200
    assert isinstance(tool.records.place, LocalRecords)
    for t in (again, other):
        t.records.close()


@oracle
def test_two_copies_never_give_the_same_number(tmp_path):
    clean_oracle()
    tools = [new_tool(tmp_path / str(n)) for n in range(2)]
    for t in tools:
        t.http.put("/api/storage", json={"kind": "oracle", **ORACLE})

    def work(t):
        for n in range(10):
            assert t.http.post(f"{T}/requirements", json={"title": f"R{n}"}).status_code == 200
    threads = [threading.Thread(target=work, args=(t,)) for t in tools]
    [x.start() for x in threads]
    [x.join() for x in threads]
    numbers = [r["number"] for r in tools[0].http.get(T).json()["requirements"]]
    assert len(numbers) == len(set(numbers)) == 20
    for t in tools:
        t.records.close()


@oracle
def test_a_failed_save_leaves_nothing_behind_and_a_lost_connection_comes_back(tool):
    clean_oracle()
    tool.http.put("/api/storage", json={"kind": "oracle", **ORACLE})
    with pytest.raises(ZeroDivisionError):
        with tool.records.lock:
            tool.records.put("cycles", {"env": "DEV", "number": "CY-1"})
            1 / 0
    assert tool.records.all("cycles") == []
    tool.records.place._con.close()
    assert tool.http.get(T).status_code == 200
    wrong = tool.http.post("/api/storage/check", json={"kind": "oracle", **ORACLE, "password": "wrong"})
    assert wrong.json()["error"] == "Oracle refused the user name or password."
