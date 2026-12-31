"""Small SQLite store. Each record is a JSON document with an id."""
import copy
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

KINDS = ("servers", "domains", "apps", "waves", "runs",
         "requirements", "cases", "cycles", "testruns", "defects", "files", "testapps")      # the Testing screen

DEFAULT_SETTINGS = {
    "mode": "simulation",        # simulation | live
    "target_version": "6.13.0",
    "source_version": "6.10.0",
    "prod_clearance": "",        # reference to TIBCO's written confirmation
    "signed_off": {},            # env -> {"by":, "at":}
    "databases": {},             # env -> the Oracle details for the new agent network
    "installs": {}, "agents": {}, "ssh": {},              # env -> plugins, drivers and jars, as in the 6.10 scripts
    "sim_fault": None,           # simulation only: {"kind":, "name":}
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        with self.lock, self.db:
            for k in KINDS:
                self.db.execute(
                    f"CREATE TABLE IF NOT EXISTS {k} (id TEXT PRIMARY KEY, seq INTEGER, data TEXT)")
            self.db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS audit (n INTEGER PRIMARY KEY, at TEXT, who TEXT, what TEXT)")

    def all(self, kind):
        with self.lock:
            rows = self.db.execute(f"SELECT data FROM {kind} ORDER BY seq").fetchall()
        return [json.loads(r[0]) for r in rows]

    def get(self, kind, id_):
        with self.lock:
            row = self.db.execute(f"SELECT data FROM {kind} WHERE id=?", (id_,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, kind, rec):
        rec.setdefault("id", uuid.uuid4().hex[:12])
        with self.lock, self.db:
            row = self.db.execute(f"SELECT seq FROM {kind} WHERE id=?", (rec["id"],)).fetchone()
            seq = row[0] if row else self.db.execute(
                f"SELECT COALESCE(MAX(seq),0)+1 FROM {kind}").fetchone()[0]
            self.db.execute(f"INSERT OR REPLACE INTO {kind} VALUES (?,?,?)",
                            (rec["id"], seq, json.dumps(rec)))
        return rec

    def patch(self, kind, id_, **changes):
        with self.lock:
            rec = self.get(kind, id_)
            if rec is None:
                raise KeyError(id_)
            rec.update(changes)
            return self.put(kind, rec)

    def delete(self, kind, id_):
        with self.lock, self.db:
            self.db.execute(f"DELETE FROM {kind} WHERE id=?", (id_,))

    def settings(self):
        with self.lock:
            rows = self.db.execute("SELECT key, value FROM settings").fetchall()
        return {**copy.deepcopy(DEFAULT_SETTINGS), **{k: json.loads(v) for k, v in rows}}

    def pin_target(self):
        """Write the target down, so a later default never changes work that has begun."""
        with self.lock:
            stored = self.db.execute("SELECT 1 FROM settings WHERE key='target_version'").fetchone()
            if not stored:
                begun = any(s["status"] != "not started" for s in self.all("servers"))
                # The first release of this tool used 6.12.0 and did not store it.
                self.set_settings(target_version="6.12.0" if begun else DEFAULT_SETTINGS["target_version"])

    def set_settings(self, **kv):
        with self.lock, self.db:
            for k, v in kv.items():
                self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, json.dumps(v)))
        return self.settings()

    def log(self, who, what):
        with self.lock, self.db:
            self.db.execute("INSERT INTO audit (at, who, what) VALUES (?,?,?)", (now(), who, what))

    def audit(self, limit=300):
        with self.lock:
            rows = self.db.execute(
                "SELECT at, who, what FROM audit ORDER BY n DESC LIMIT ?", (limit,)).fetchall()
        return [{"at": a, "who": w, "what": t} for a, w, t in rows]

    def clear(self):
        with self.lock, self.db:
            for k in KINDS:
                self.db.execute(f"DELETE FROM {k}")
            self.db.execute("DELETE FROM settings")
