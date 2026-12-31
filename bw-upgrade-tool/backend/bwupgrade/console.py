"""The live console: every command and Python step that the tool runs, with its output, while it runs.

It sits between the tool and the runner (ssh.py, or the simulation in runners.py), so nothing can run
on a server without showing up here. Saved passwords are hidden before anything is kept or shown.
Finished entries are also written to console.jsonl, so that they are still there after a restart.
"""
import contextvars
import json
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from .commands import mask
from .store import now

KEEP = 1500                # entries in memory
OUTPUT = 200_000           # characters of output of one command
FIRST = 300                # entries for a screen that has just opened
TAIL = 6000                # characters of each output in the list. The whole output is asked for by id.
FILE = 20_000_000          # start a new file beyond this
HIDDEN = "(Not shown, because this file can hold passwords.)"

_doing = contextvars.ContextVar("doing", default={})


def source_of(fn):
    """Which Python file and function does this step."""
    code = getattr(fn, "__code__", None)
    if not code:
        return {}
    if fn.__name__ == "<lambda>":                # name the function that it calls
        inner = next((x for x in (c.cell_contents for c in fn.__closure__ or ()) if getattr(x, "__code__", None)), None)
        if inner:
            return source_of(inner)
    names = [n for n in code.co_qualname.split(".") if not n.startswith("<")] if hasattr(code, "co_qualname") \
        else [n for n in fn.__qualname__.split(".") if not n.startswith("<")]
    return {"script": "backend/bwupgrade/" + Path(code.co_filename).name, "function": names[-1], "line": code.co_firstlineno}


class Console:
    def __init__(self, inner, store, vault, folder, live):
        self.inner, self.store, self.vault, self.live = inner, store, vault, live
        self.path, self.lock = Path(folder) / "console.jsonl", threading.RLock()
        self.items, self.rev, self.last = OrderedDict(), 0, 0
        self.more_secrets = lambda: []
        self._secrets, self._stamp = [], None
        self._load()

    def __getattr__(self, name):                 # require, forget, nodes and the rest go straight to the runner
        return getattr(self.__dict__["inner"], name)

    # secrets -------------------------------------------------------------
    def secrets(self):
        try:
            stamp = self.vault.file.stat().st_mtime_ns
        except OSError:
            stamp = 0
        with self.lock:
            if stamp != self._stamp:
                out = []
                for name in self.vault.names():
                    try:
                        out.append(self.vault.get(name))
                    except Exception:            # saved by another Windows account, so the tool cannot use it either
                        continue
                self._secrets, self._stamp = out, stamp
            found = {x for x in (*self._secrets, *self.more_secrets()) if x and len(x) > 2}
        if not self.live:
            found.discard("simulated")           # the pretend password of the simulation is an ordinary word
        # The same secret looks different inside JSON, XML, a shell quote or an address.
        forms = {f for x in found for f in (x, json.dumps(x)[1:-1], json.dumps(json.dumps(x)[1:-1])[1:-1], escape(x),
                                            x.replace("'", "'\"'\"'"), quote(x, safe=""))}
        return sorted(forms, key=len, reverse=True)

    def clean(self, text):
        text = text or ""
        for x in self.secrets():
            text = text.replace(x, "****")
        return mask(text)

    # writing down ----------------------------------------------------------
    @contextmanager
    def doing(self, **what):
        """Everything that runs inside belongs to this piece of work: env, title, step, by, script and function."""
        token = _doing.set({**_doing.get(), **what})
        try:
            yield
        finally:
            _doing.reset(token)

    def _touch(self, e, **changes):
        with self.lock:
            self.rev += 1
            e.update(changes, rev=self.rev)

    def begin(self, kind, text, host="", **more):
        about = _doing.get()
        e = {"kind": kind, "text": self.clean(text), "host": host, "at": now(), "ended": None, "state": "running", "code": None,
             "out": "", "err": "", "writes": False, "tries": 1,
             **{k: about.get(k) for k in ("env", "run_id", "title", "step", "phase", "by", "script", "function", "line")}, **more}
        with self.lock:
            self.last += 1
            e["id"] = self.last
            self.items[e["id"]] = e
            while len(self.items) > KEEP:
                old = next((i for i, x in self.items.items() if x["state"] != "running"), None)
                if old is None:
                    break
                del self.items[old]
            self._touch(e)
        return e

    def end(self, e, state, code=None, out=None, err=""):
        self._touch(e, state=state, code=code, ended=now(), err=self.clean(err)[-OUTPUT:],
                    out=e["out"] if out is None else self.clean(out)[-OUTPUT:])
        with self.lock:
            try:
                if self.path.exists() and self.path.stat().st_size > FILE:
                    self.path.replace(self.path.with_suffix(".old.jsonl"))
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(e) + "\n")
            except OSError:
                pass                             # a full disk must not stop an upgrade. The screen still shows it.

    def note(self, text):
        self.end(self.begin("note", text), "done")

    def _load(self):
        try:
            lines = self.path.read_text("utf-8").splitlines()[-KEEP:]
        except OSError:
            return
        for ln in lines:
            try:
                e = json.loads(ln)
            except ValueError:
                continue                         # the tool stopped while it wrote this line
            self.last += 1
            self.rev += 1
            e.update(id=self.last, rev=self.rev)
            self.items[e["id"]] = e

    def reset(self):
        """The simulation starts again. In the simulation, this also builds its servers."""
        with self.lock:
            self.items.clear()
            self.path.unlink(missing_ok=True)
        return self.inner.reset()

    # the runner --------------------------------------------------------------
    def _way(self, host):
        """How this computer gets there, in words."""
        if not self.live:
            return "simulation"
        env = next((s["env"] for s in self.store.all("servers") if host in (s["old_host"], s["new_host"])), None)
        c = self.store.settings()["ssh"].get(env) or {}
        return f"SSH as {c.get('user', '?')}" + (f", then sudo su - {c['run_as']}" if c.get("run_as") else "")

    def run(self, cmd, stdin=None, progress=None):
        view = cmd.view()
        hidden = cmd.kind.startswith("read")
        e = self._again(cmd, view) or self.begin(
            "command", view["command"], cmd.host, writes=cmd.writes, source=view["source"], way=self._way(cmd.host),
            input=stdin is not None, to=cmd.copy_to[0] if cmd.copy_to else None)
        said = [0.0]

        def live(text):
            if time.monotonic() - said[0] > .4 and not hidden:
                said[0] = time.monotonic()
                self._touch(e, out=self.clean(text)[-OUTPUT:])
            if progress:
                progress(text)
        try:
            res = self.inner.run(cmd, stdin, progress=live)
        except BaseException as x:
            self.end(e, "failed", None, None, f"{type(x).__name__}: {x}")
            raise
        self.end(e, "done" if res.ok else "no" if _doing.get().get("asks") else "failed", res.code, HIDDEN if hidden and res.out else res.out, res.err)
        return res

    def _again(self, cmd, view):
        """A question that is asked every few seconds stays one entry with a counter."""
        about = _doing.get()
        with self.lock:
            e = next((x for x in reversed(self.items.values()) if x["kind"] == "command" and x["host"] == cmd.host), None)
            if not e or cmd.writes or e["state"] == "running" or not about.get("run_id") or e["text"] != self.clean(view["command"]) \
                    or (e["run_id"], e["step"]) != (about["run_id"], about.get("step")):
                return None
            self._touch(e, state="running", tries=e["tries"] + 1, ended=None)
            return e

    def test(self, env):
        about = _doing.get()

        def watch(host, text):
            token = _doing.set(about)            # the servers are tested in threads of their own
            try:
                e = self.begin("command", text, host, way=self._way(host))
            finally:
                _doing.reset(token)
            return lambda ok, out="", err="": self.end(e, "done" if ok else "failed", None, out, err)
        return self.inner.test(env, watch)

    @contextmanager
    def python(self, text, host=""):
        """Work that this computer does itself, without a command on a server."""
        e = self.begin("python", text, host, way="this computer")
        box = {}
        try:
            yield box
        except Exception as x:
            self.end(e, "failed", None, None, str(x))
            raise
        self.end(e, "done", None, box.get("out", ""))

    @contextmanager
    def step(self, label):
        e = self.begin("step", label)
        box = {}
        try:
            yield box
        finally:
            self.end(e, "failed" if box.get("error") else "done", None, "", box.get("error") or "")

    # the screen --------------------------------------------------------------
    def since(self, rev):
        with self.lock:
            new = [e for e in self.items.values() if e["rev"] > rev]
            if not rev:
                new = [e for e in new[:-FIRST] if e["state"] == "running"] + new[-FIRST:]
            # After a reset or a restart the numbers start again, and the screen must drop what it has.
            return {"rev": self.rev, "first": next(iter(self.items), 0), "entries": [
                {**e, "out": e["out"][-TAIL:], "err": e["err"][-TAIL:], "cut": len(e["out"]) > TAIL or len(e["err"]) > TAIL} for e in new]}

    def one(self, id_):
        with self.lock:
            e = self.items.get(id_)
            return e and dict(e)

    def text(self, env="", hosts=""):
        """Everything as plain text, or only what belongs to an environment or to some servers."""
        want = set(hosts.split(",")) - {""}
        with self.lock:
            some = [dict(e) for e in self.items.values() if not env or e["env"] == env]
        if want:
            spot = lambda e: (e["run_id"], e["step"])  # noqa: E731
            steps = {spot(e) for e in some if want & {e["host"], e.get("to")} and e["run_id"]}
            some = [e for e in some if want & {e["host"], e.get("to")} or not e["host"] and spot(e) in steps]
        out = []
        for e in some:
            at = e["at"][:19].replace("T", " ")
            if e["kind"] == "step":
                out.append(f"\n=== {at} UTC  {e['env'] or ''}  {e['title'] or ''}\n=== Step: {e['text']}  [{e['script']}, {e['function']}(), line {e['line']}]")
            elif e["kind"] == "note":
                out.append(f"# {e['text']}")
            else:
                out.append(f"\n{at} UTC  {e['host']}  ({e.get('way') or ''})\n$ {e['text']}")
                out += [x.rstrip("\n") for x in (e["out"], e["err"]) if x]
                out.append(f"[{'the step goes on' if e['state'] == 'no' else e['state']}{'' if e['code'] is None else f', code ' + str(e['code'])}]")
            if e["kind"] == "step" and e["err"]:
                out.append(f"=== Failed: {e['err']}")
        return "\n".join(out).strip() + "\n"
