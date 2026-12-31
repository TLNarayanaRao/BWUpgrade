"""Where the test records are kept: on this computer, or in an Oracle database.

Both places offer the same calls, so the Testing screen does not know which one it uses.
The server upgrade and the app moves always keep their own progress on this computer. They must not
stop halfway because a database cannot be reached.
"""
import base64
import ctypes
import json
import os
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from .plan import Blocked

KINDS = ("testapps", "requirements", "cases", "cycles", "testruns", "defects", "files")
WAIT = 15_000              # milliseconds that one call to Oracle may take

TABLES = (
    "CREATE TABLE BWU_RECORDS (SCOPE VARCHAR2(12) NOT NULL, KIND VARCHAR2(20) NOT NULL, ID VARCHAR2(32) NOT NULL, "
    "ENV VARCHAR2(20) NOT NULL, SEQ NUMBER(12) NOT NULL, DATA CLOB NOT NULL, "
    "CONSTRAINT BWU_RECORDS_PK PRIMARY KEY (SCOPE, KIND, ID))",
    "CREATE TABLE BWU_FILES (SCOPE VARCHAR2(12) NOT NULL, ID VARCHAR2(32) NOT NULL, DATA BLOB NOT NULL, "
    "CONSTRAINT BWU_FILES_PK PRIMARY KEY (SCOPE, ID))",
    "CREATE TABLE BWU_LOCK (ID NUMBER(1) NOT NULL, CONSTRAINT BWU_LOCK_PK PRIMARY KEY (ID))",
)
SAY = {
    "ORA-01017": "Oracle refused the user name or password.",
    "ORA-28000": "This Oracle user is locked. Ask your database team to unlock it.",
    "ORA-28001": "The password of this Oracle user has expired. Ask your database team for a new one.",
    "ORA-01045": "This Oracle user may not sign in. It needs the CREATE SESSION right.",
    "ORA-01031": "This Oracle user may not create tables. It needs the CREATE TABLE right.",
    "ORA-01950": "This Oracle user has no space in its tablespace. It needs a quota.",
    "ORA-01536": "This Oracle user has used all of its space. It needs a larger quota.",
    "ORA-30006": "Someone else is saving at this moment. Try again.",
    "DPY-6001": "Oracle does not know this service name. Ask your database team for it.",
    "ORA-12514": "Oracle does not know this service name. Ask your database team for it.",
    "DPY-3001": "This database only accepts connections with Oracle's own encryption, which this tool does not support.",
    "DPY-3010": "This Oracle version is too old. The tool needs 12.1 or newer.",
}


class LocalRecords:
    kind = "local"

    def __init__(self, store, folder):
        self.store, self.folder = store, folder
        self.lock = store.lock
        self.get, self.put, self.patch, self.delete = store.get, store.put, store.patch, store.delete

    def all(self, kind, env=None):
        return [x for x in self.store.all(kind) if env in (None, x["env"])]

    def save_all(self, kind, recs):
        with self.lock:
            for r in recs:
                self.store.put(kind, r)

    def count(self):
        return sum(len(self.store.all(k)) for k in KINDS)

    def write_file(self, id_, data):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / id_).write_bytes(data)

    def read_file(self, id_):
        p = self.folder / id_
        return p.read_bytes() if p.is_file() else None

    def drop_file(self, id_):
        (self.folder / id_).unlink(missing_ok=True)


class OracleRecords:
    kind = "oracle"

    def __init__(self, cfg, password, scope):
        self.cfg, self._password, self.scope = cfg, password, scope
        self._lock = threading.RLock()
        self._con, self._depth, self._writing = None, 0, False

    # the connection ------------------------------------------------------
    def _connect(self):
        import oracledb
        if self._con:
            try:
                self._con.ping()
                return
            except oracledb.Error:
                self._con = None
        if not self._password:
            raise Blocked("The saved Oracle password can only be read by the Windows user who entered it. Enter it again in Settings.")
        c = self.cfg
        self._con = oracledb.connect(user=c["user"], password=self._password, host=c["host"], port=c["port"],
                                     service_name=c["service"], tcp_connect_timeout=8, retry_count=0)
        self._con.call_timeout = WAIT

    @contextmanager
    def _open(self, write=False):
        """A cursor. The outermost write holds one row, so that two copies of the tool never save at the same time,
        and everything inside it is saved together or not at all."""
        try:
            import oracledb
        except ImportError:
            raise Blocked(NO_DRIVER) from None
        with self._lock:
            began = False
            self._depth += 1
            try:
                if self._depth == 1:
                    self._connect()
                with self._con.cursor() as cur:
                    if write and not self._writing:
                        cur.execute("SELECT ID FROM BWU_LOCK WHERE ID = 1 FOR UPDATE WAIT 10")
                        cur.fetchone()
                        self._writing = began = True
                    yield cur
                if began:
                    self._con.commit()
            except BaseException as e:
                if began or self._depth == 1:
                    try:
                        self._con and self._con.rollback()
                    except oracledb.Error:
                        self._con = None
                if isinstance(e, oracledb.Error):
                    raise Blocked(explain(e)) from None
                raise
            finally:
                self._depth -= 1
                if began:
                    self._writing = False

    @property
    def lock(self):
        return self._open(write=True)

    def close(self):
        with self._lock:
            try:
                self._con and self._con.close()
            except Exception:      # it may be broken already
                pass
            self._con = None

    def tables(self):
        with self._open() as cur:
            cur.execute("SELECT TABLE_NAME FROM USER_TABLES WHERE TABLE_NAME IN ('BWU_RECORDS', 'BWU_FILES', 'BWU_LOCK')")
            return {r[0] for r in cur}

    def create_tables(self):
        have = self.tables()
        with self._open() as cur:
            for sql in TABLES:
                if sql.split()[2] not in have:
                    cur.execute(sql)
            cur.execute("INSERT INTO BWU_LOCK (ID) SELECT 1 FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM BWU_LOCK)")
            self._con.commit()

    def version(self):
        with self._open():
            return self._con.version

    # records -------------------------------------------------------------
    def all(self, kind, env=None):
        with self._open() as cur:
            _plain(cur)
            cur.execute("SELECT DATA FROM BWU_RECORDS WHERE SCOPE = :1 AND KIND = :2 AND (:3 IS NULL OR ENV = :4) ORDER BY SEQ",
                        [self.scope, kind, env, env])
            return [json.loads(r[0]) for r in cur]

    def get(self, kind, id_):
        with self._open() as cur:
            _plain(cur)
            cur.execute("SELECT DATA FROM BWU_RECORDS WHERE SCOPE = :1 AND KIND = :2 AND ID = :3", [self.scope, kind, id_])
            row = cur.fetchone()
        return json.loads(row[0]) if row else None

    def save_all(self, kind, recs):
        import oracledb
        if not recs:
            return
        for r in recs:
            r.setdefault("id", uuid.uuid4().hex[:12])
        with self._open(write=True) as cur:
            cur.execute("SELECT ID, SEQ FROM BWU_RECORDS WHERE SCOPE = :1 AND KIND = :2", [self.scope, kind])
            seq = dict(cur.fetchall())
            last = max(seq.values(), default=0)
            old = [(json.dumps(r), self.scope, kind, r["id"]) for r in recs if r["id"] in seq]
            new = [(json.dumps(r), self.scope, kind, r["id"], r["env"], last + n)
                   for n, r in enumerate((r for r in recs if r["id"] not in seq), 1)]
            for sql, rows in (("UPDATE BWU_RECORDS SET DATA = :1 WHERE SCOPE = :2 AND KIND = :3 AND ID = :4", old),
                              ("INSERT INTO BWU_RECORDS (DATA, SCOPE, KIND, ID, ENV, SEQ) VALUES (:1, :2, :3, :4, :5, :6)", new)):
                for i in range(0, len(rows), 200):
                    cur.setinputsizes(oracledb.DB_TYPE_CLOB)
                    cur.executemany(sql, rows[i:i + 200])

    def put(self, kind, rec):
        self.save_all(kind, [rec])
        return rec

    def patch(self, kind, id_, **changes):
        with self.lock:
            rec = self.get(kind, id_)
            if rec is None:
                raise KeyError(id_)
            return self.put(kind, {**rec, **changes})

    def delete(self, kind, id_):
        with self._open(write=True) as cur:
            cur.execute("DELETE FROM BWU_RECORDS WHERE SCOPE = :1 AND KIND = :2 AND ID = :3", [self.scope, kind, id_])

    def count(self):
        if "BWU_RECORDS" not in self.tables():
            return 0
        with self._open() as cur:
            cur.execute("SELECT COUNT(*) FROM BWU_RECORDS WHERE SCOPE = :1", [self.scope])
            return cur.fetchone()[0]

    # evidence ------------------------------------------------------------
    def write_file(self, id_, data):
        import oracledb
        with self._open(write=True) as cur:
            cur.setinputsizes(None, None, oracledb.DB_TYPE_BLOB)
            cur.execute("INSERT INTO BWU_FILES (SCOPE, ID, DATA) VALUES (:1, :2, :3)", [self.scope, id_, data])

    def read_file(self, id_):
        with self._open() as cur:
            _plain(cur)
            cur.execute("SELECT DATA FROM BWU_FILES WHERE SCOPE = :1 AND ID = :2", [self.scope, id_])
            row = cur.fetchone()
        return row[0] if row else None

    def drop_file(self, id_):
        with self._open(write=True) as cur:
            cur.execute("DELETE FROM BWU_FILES WHERE SCOPE = :1 AND ID = :2", [self.scope, id_])


def _plain(cur):
    """Give text and files as they are, without a second trip to the database for each one."""
    import oracledb

    def as_is(_, meta):
        if meta.type_code is oracledb.DB_TYPE_CLOB:
            return cur.var(oracledb.DB_TYPE_LONG, arraysize=cur.arraysize)
        if meta.type_code is oracledb.DB_TYPE_BLOB:
            return cur.var(oracledb.DB_TYPE_LONG_RAW, arraysize=cur.arraysize)
        return None
    cur.outputtypehandler = as_is
    cur.arraysize = 200


NO_DRIVER = ("Python needs the Oracle driver first. Stop the tool, run this in the backend folder, and start the tool again: "
             ".venv\\Scripts\\pip install -r requirements.txt" if os.name == "nt" else
             "Python needs the Oracle driver first. Stop the tool, run .venv/bin/pip install -r requirements.txt, and start it again.")


def explain(e):
    text = str(e)
    for code, words in SAY.items():
        if code in text:
            return words
    if any(c in text for c in ("DPY-6005", "DPY-4011", "DPY-1001", "DPY-4024", "DPY-6000", "ORA-12541")):
        return "The Oracle database did not answer. Check the host, the port and the firewall. Nothing was saved."
    return "Oracle reported a problem: " + text.splitlines()[0][:300]


class Records:
    """The place in use. What was chosen is in storage.json, outside the simulation's own data, so a reset keeps it."""

    def __init__(self, store, data, scope):
        self.local = LocalRecords(store, Path(data) / "evidence")
        self.path, self.scope = Path(data) / "storage.json", scope
        self.saved = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        self.place = self.local
        if self.saved.get("kind") == "oracle":
            try:
                password = unprotect(self.saved["secret"])
            except Exception:                # another Windows user, or another computer
                password = None
            self.place = OracleRecords(self.saved, password, scope)

    def __getattr__(self, name):             # all, get, put, patch, delete, save_all, lock and the file calls
        return getattr(self.__dict__["place"], name)

    def view(self):
        """For the screen: never the password."""
        return {k: self.saved.get(k) for k in ("kind", "host", "port", "service", "user")}

    def oracle(self, cfg, password):
        if not password and self.place.kind == "oracle" and all(self.saved.get(k) == cfg[k] for k in ("host", "port", "service", "user")):
            password = self.place._password
        if not password:
            raise Blocked("Enter the password of the Oracle user.")
        return OracleRecords(cfg, password, self.scope)

    def switch(self, new, cfg=None):
        """Use another place. Copies the records when the new place is empty. Returns how many were copied."""
        old, copied = self.place, 0
        if new.kind == "oracle":
            new.create_tables()
        if new.count() == 0:
            with new.lock:
                for k in KINDS:
                    recs = old.all(k)
                    new.save_all(k, recs)
                    copied += len(recs)
                    for f in recs if k == "files" else []:
                        data = old.read_file(f["id"])
                        if data is not None:
                            new.write_file(f["id"], data)
        self._keep({"kind": new.kind, **({**cfg, "secret": protect(new._password)} if new.kind == "oracle" else {})})
        self.place = new
        if old.kind == "oracle" and old is not new:
            old.close()
        return copied

    def _keep(self, saved):
        tmp = self.path.with_suffix(".tmp")
        tmp.touch(mode=0o600)
        tmp.write_text(json.dumps(saved), "utf-8")
        tmp.replace(self.path)
        self.saved = saved


# The saved password ------------------------------------------------------
def _windows(call, data):
    """Windows' own data protection: only this Windows user, on this computer, can read the result."""
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]
    buf, out = ctypes.create_string_buffer(data, len(data)), Blob()
    given = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    if not getattr(ctypes.windll.crypt32, call)(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError("Windows data protection failed")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def protect(text):
    data = text.encode()
    return base64.b64encode(_windows("CryptProtectData", data) if os.name == "nt" else data).decode()


def unprotect(text):
    data = base64.b64decode(text)
    return (_windows("CryptUnprotectData", data) if os.name == "nt" else data).decode()
