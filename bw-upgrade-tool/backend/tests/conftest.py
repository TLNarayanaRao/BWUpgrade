import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bwupgrade.api import create_app  # noqa: E402

H = {"x-bw-upgrade": "1", "x-person": "Tester"}


class Tool:
    def __init__(self, app):
        self.app, self.http = app, TestClient(app, headers=H)
        self.store, self.engine, self.sim = app.state.store, app.state.engine, app.state.sim
        self.records = app.state.records

    def state(self):
        return self.http.get("/api/state").json()

    def find(self, kind, **kv):
        return next(x for x in self.store.all(kind) if all(x[k] == v for k, v in kv.items()))

    def start(self, kind, id_, ok=True, **kw):
        r = self.http.post("/api/runs", json={"kind": kind, "target_id": id_, **kw})
        assert (r.status_code == 200) == ok, r.text
        return self.wait(r.json()["id"]) if ok else r.json()["error"]

    def wait(self, id_):
        for _ in range(3000):
            r = self.store.get("runs", id_)
            if r["status"] not in ("queued", "running"):
                return r
            time.sleep(0.01)
        raise AssertionError("run did not end")

    def env_up(self, env):
        r = self.start("upgrade", env, confirm=env)
        assert r["status"] == "done", [s["error"] for s in r["steps"]]
        return r

    def sign(self, env):
        r = self.http.post(f"/api/envs/{env}/sign-off")
        assert r.status_code == 200, r.text

    def net(self, env, side):
        return next(iter(self.sim.load()["nets"][f"{env}:{side}"].values()))["apps"]

    def fault(self, kind, name=None):
        assert self.http.post("/api/simulation/fault", json={"kind": kind, "name": name}).status_code == 200


# To run the Testing tests against a real, empty Oracle user as well, set BWU_TEST_ORACLE to
# {"host": "...", "port": 1521, "service": "...", "user": "...", "password": "..."}. Its BWU_ tables are dropped each time.
ORACLE = json.loads(os.environ.get("BWU_TEST_ORACLE", "null"))


def clean_oracle():
    import oracledb
    with oracledb.connect(user=ORACLE["user"], password=ORACLE["password"], host=ORACLE["host"], port=ORACLE["port"],
                          service_name=ORACLE["service"]) as con, con.cursor() as cur:
        for t in ("BWU_RECORDS", "BWU_FILES", "BWU_LOCK"):
            cur.execute(f"BEGIN EXECUTE IMMEDIATE 'DROP TABLE {t} PURGE'; EXCEPTION WHEN OTHERS THEN IF SQLCODE != -942 THEN RAISE; END IF; END;")


def new_tool(path):
    return Tool(create_app(path, delay=0, wait_seconds=0.2, poll_seconds=0.01))


@pytest.fixture
def tool(tmp_path, request):
    t = new_tool(tmp_path)
    if ORACLE and request.node.fspath.basename == "test_testing.py":
        clean_oracle()
        r = t.http.put("/api/storage", json={"kind": "oracle", **ORACLE})
        assert r.status_code == 200, r.text
    yield t
    t.records.place.kind == "oracle" and t.records.close()
