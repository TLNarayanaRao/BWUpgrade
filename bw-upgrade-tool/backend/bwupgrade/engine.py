"""Plans and runs: what happens, in which order, and what happens when a step fails."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import groupby

from . import server_upgrade
from .commands import Side, app_state, copy_file, parse_csv, pick
from .console import source_of
from .plan import Blocked, Step, StepError
from .ssh import job_state
from .store import now

ENVS = ["DEV", "QA", "Pre-prod", "Prod"]
PREVIEW_ONLY = ("6.13.",)          # TIBCO licenses these for non-production use only
MISSED_AFTER = timedelta(minutes=30)
ACTIVE = ("queued", "running")


def by_hand_ok(step):
    """A person may finish a failed installation on the server. Every other step checks its own work."""
    return step["status"] == "failed" and step["key"].split(":")[-1].startswith(("install", "plugin"))


def how_it_resumes(key):
    """What a step does about its last, unfinished try."""
    word = key.split(":")[-1]
    if word.startswith(("install", "plugin")):
        return ("The tool first looks whether the installer still runs or has finished on the server. If so, it follows that one. "
                "If not, it runs the installer again.")
    return {"backup": "The unfinished backup is set aside, and a new one is made.",
            "structure": "If the domain was half built, that empty part is removed from the new servers and built again."
            }.get(word, "This step runs again from its beginning.")


class Ctx:
    """Runs commands for one step and writes down each one."""

    def __init__(self, engine, run, rec):
        self.engine, self.run_rec, self.rec, self.vars = engine, run, rec, run["vars"]

    def note(self, text):
        self.rec["log"].append({"note": self.engine.runner.clean(text)})
        self.engine.runner.note(text)
        self.engine.store.put("runs", self.run_rec)

    def run(self, cmd, stdin=None, check=True):
        line, seen = {**cmd.view(), "code": None, "out": "", "err": ""}, [0.0]
        if cmd.kind not in ("install", "plugin"):         # an installer is never started twice, whichever run asks for it
            cmd.token = self.vars.get("job") or self.run_rec["id"]      # stays the same when another run continues this one

        def progress(text):
            line["out"] = self.engine.runner.clean(text)[-4000:]
            if time.monotonic() - seen[0] > 2:
                seen[0] = time.monotonic()
                self.engine.store.put("runs", self.run_rec)

        if cmd.long:
            self.rec["log"].append(line)
            self.engine.store.put("runs", self.run_rec)
        with self.engine.runner.doing(asks=not check):       # here, "no" is an answer and not a failure
            res = self.engine.runner.run(cmd, stdin, **({"progress": progress} if cmd.long else {}))
        out = "(content not stored)" if cmd.kind.startswith("read") else self.engine.runner.clean(res.out)[-4000:]
        line.update(code=res.code, out=out, err=self.engine.runner.clean(res.err)[-4000:])
        if not cmd.long:
            self.rec["log"].append(line)
        self.engine.store.put("runs", self.run_rec)
        if check and not res.ok:
            raise StepError(self.engine.runner.clean((res.err or res.out).strip()[-600:]) or f"The command ended with code {res.code}.")
        return res

    def waiting(self, cmd):
        """Did an earlier try start this long command, and does it still run, or did it finish since? Then run() only follows it."""
        if cmd.kind not in ("install", "plugin"):
            cmd.token = self.vars.get("job") or self.run_rec["id"]
        state = self.run(job_state(cmd)).out.strip()
        if state in ("running", "done"):
            self.note("This command was started before and " + ("still runs" if state == "running" else "has finished since")
                      + f" on {cmd.host}. It is not started a second time.")
        return state in ("running", "done")

    def by_hand(self):
        """The name of the person who finished this installation on the server, or None."""
        return self.vars.get("by hand", {}).get(self.rec["key"])

    def wait(self, cmd, good, what):
        """Repeat a read-only command until good(output), or give up."""
        end = time.monotonic() + self.engine.wait_seconds
        while True:
            res = self.run(cmd, check=False)
            if res.ok and good(res.out):
                # Keep the first and last answers only, so that long waits stay readable.
                return res
            if time.monotonic() >= end:
                raise StepError(f"{what} This was not confirmed within {self.engine.wait_seconds} seconds."
                                + (f" Last answer: {self.engine.runner.clean(res.err.strip()[-300:])}" if res.err.strip() else ""))
            self.rec["log"].pop()
            time.sleep(self.engine.poll_seconds)


class Engine:
    def __init__(self, store, runner, vault, wait_seconds=300, poll_seconds=5):
        self.store, self.runner, self.vault = store, runner, vault
        self.wait_seconds, self.poll_seconds = wait_seconds, poll_seconds
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.gate = threading.RLock()
        self.recover()

    # ---------------------------------------------------------------- rules
    def recover(self):
        """After a crash or restart, nothing is assumed to have finished."""
        for table in ("servers", "domains"):
            for x in self.store.all(table):
                if x["status"] == "running":
                    self.store.patch(table, x["id"], status="failed")
        for r in self.store.all("runs"):
            if r["status"] in ACTIVE:
                for s in r["steps"]:
                    if s["status"] == "running":
                        s.update(status="failed", ended=now(),
                                 error="The tool stopped during this step. Its result is not known.")
                r.update(status="interrupted", ended=now())
                self.store.put("runs", r)
                self._mark(r, "interrupted")
                for a in self._apps_of(r):
                    if a["state"] == "moving":
                        self.store.patch("apps", a["id"], state="attention",
                                         note="The tool stopped while this app was moving. Retry or move it back.")

    def open_reason(self, env):
        """None if work may run in this environment, else the reason that it may not."""
        s = self.store.settings()
        for before in ENVS[:ENVS.index(env)]:
            if before not in s["signed_off"]:
                return f"Sign off {before} before you start on {env}."
        if env == "Prod" and s["target_version"].startswith(PREVIEW_ONLY) and not s["prod_clearance"].strip():
            return (f"TIBCO licenses {s['target_version']} for non-production use only. To open Prod, record "
                    "TIBCO's written confirmation in Settings. An activation key alone does not show this.")
        return None

    def env_ready(self, env):
        servers = [x for x in self.store.all("servers") if x["env"] == env]
        domains = [x for x in self.store.all("domains") if x["env"] == env]
        return bool(servers) and bool(domains) and all(x["status"] == "ready" for x in servers + domains)

    def sign_off(self, env, who):
        with self.gate:
            if reason := self.open_reason(env):
                raise Blocked(reason)
            if not self.env_ready(env):
                raise Blocked(f"Every {env} server and domain must be ready before you sign it off.")
            signed = self.store.settings()["signed_off"]
            signed[env] = {"by": who, "at": now()}
            self.store.set_settings(signed_off=signed)
            self.store.log(who, f"Signed off {env}")

    def reopen(self, env, who):
        """Take back a sign-off, for example to add a server that was forgotten."""
        with self.gate:
            signed = self.store.settings()["signed_off"]
            later = [e for e in ENVS[ENVS.index(env) + 1:] if e in signed
                     or any(x["env"] == e and x["status"] != "not started" for x in self.store.all("servers"))]
            if env not in signed:
                raise Blocked(f"{env} is not signed off.")
            if later:
                raise Blocked(f"Work has begun in {later[0]}, so the sign-off of {env} stays.")
            del signed[env]
            self.store.set_settings(signed_off=signed)
            self.store.log(who, f"Took back the sign-off of {env}")

    def wave_warnings(self, wave):
        """Things a person should know before a set of apps moves."""
        out = []
        apps = {a["id"]: a for a in self.store.all("apps")}
        for before in ENVS[:ENVS.index(wave["env"])]:
            for id_ in wave["app_ids"]:
                a = apps.get(id_)
                twin = a and next((x for x in apps.values() if x["env"] == before and x["name"] == a["name"]), None)
                if twin and twin["state"] != "moved":
                    out.append(f"{a['name']} has not moved in {before} yet.")
        return out

    def test_warnings(self, wave):
        """Set by the Testing part. What its records say about these apps in the environment before."""
        return []

    def all_warnings(self, wave):
        try:
            return self.wave_warnings(wave) + self.test_warnings(wave)
        except Blocked:           # the test records are in a database that does not answer. That never holds up a move.
            return self.wave_warnings(wave)

    # -------------------------------------------------------------- starting
    def _busy(self, env):
        return [r for r in self.store.all("runs") if r["status"] in ACTIVE and r["env"] == env]

    def start(self, kind, target_id, who, confirm="", early=False, accept_warnings=False, resume=None, by_hand=()):
        with self.gate:
            t = self.target(kind, target_id)
            if not t:
                raise Blocked("That item no longer exists.")
            env = t["env"]
            if kind not in ("rollback", "check") and (reason := self.open_reason(env)):
                raise Blocked(reason)     # moving back is always allowed, and a check only reads
            if env == "Prod" and confirm != "Prod":
                raise Blocked("Type Prod to confirm work on production.")
            busy = self._busy(env)
            if any(r["target_id"] == target_id for r in busy):
                raise Blocked("This is already running.")
            if busy:
                raise Blocked(f"Other work is still running in {env}. Wait for it to finish.")
            self._check_target(kind, t, early, accept_warnings)
            if resume:
                before = self.stopped_run(resume)
                if (before["kind"], before["target_id"]) != (kind, target_id):
                    raise Blocked("This is not the run that stopped.")
                stop = {"at": before["ended"], "status": before["status"], "resumed": now(), "by": who, "error": before.get("error"),
                        "steps": [{k: s[k] for k in ("label", "error", "ended")} for s in before["steps"] if s["status"] == "failed"]}
                can = {s["key"] for s in before["steps"] if by_hand_ok(s)}
                run = self._continue(before, kind, t, who)
                if by_hand and (run.get("id") != resume or not set(by_hand) <= can):
                    raise Blocked("Only an installation that failed can be marked as finished by hand, and only while the list of "
                                  "servers and files is unchanged.")
                run["vars"]["by hand"] = {k: who for k in by_hand}
                run["stops"] = [*run.get("stops", []), stop]
            else:
                steps = [s.record() for s in self.build(kind, t)]
                run = {"kind": kind, "target_id": target_id, "env": env, "title": self.title(kind, t),
                       "status": "queued", "by": who, "created": now(), "ended": None, "steps": steps, "vars": {}}
                last = next((r for r in reversed(self.store.all("runs")) if r["target_id"] == target_id and r["kind"] == kind), None)
                if last and last["status"] in ("failed", "interrupted"):     # what it left half built is still known
                    run["vars"] = {k: v for k, v in last["vars"].items() if k.startswith("building:")}
            self.store.put("runs", run)
            self._mark(run, "running")
            self.store.log(who, ("Resumed: " if resume else "Started: ") + run["title"])
        self.pool.submit(self._execute, run["id"])
        return run

    def _continue(self, run, kind, t, who):
        """The same run again, from the step that failed. If the list of servers, files or apps was changed
        since, a new run takes its place and keeps what is done."""
        steps = [s.record() for s in self.build(kind, t, run)]
        if [s["key"] for s in steps] == [s["key"] for s in run["steps"]]:
            for s in run["steps"]:
                if s["status"] != "done":
                    s.update(status="pending", error=None, log=[], started=None, ended=None)
            run["vars"].setdefault("job", run["id"])
            run.update(status="queued", ended=None, error=None)
            return run
        done = {(s["key"], s["label"]): s for s in run["steps"] if s["status"] == "done"}
        steps = [done.get((s["key"], s["label"]), s) for s in (x.record() for x in self.build(kind, t))]
        run["vars"].setdefault("job", run["id"])
        return {**{k: run[k] for k in ("kind", "target_id", "env", "title", "vars")}, "stops": run.get("stops", []), "status": "queued", "by": who,
                "created": now(), "ended": None, "steps": steps}

    def stopped_run(self, id_):
        """The run, if it is one that can be resumed."""
        run = self.store.get("runs", id_)
        newest = run and [r for r in self.store.all("runs") if r["target_id"] == run["target_id"] and r["kind"] != "check"][-1]
        if not run or newest["id"] != id_ or run["status"] not in ("failed", "interrupted") or run["kind"] not in ("upgrade", "prepare"):
            raise Blocked("Only the latest upgrade or preparation that failed can be resumed.")
        return run

    def resume_plan(self, id_):
        """What a resume would keep and do, for each server, domain or app. Changes nothing."""
        run = self.stopped_run(id_)
        t = self.target(run["kind"], run["target_id"])
        if not t:
            raise Blocked("That item no longer exists.")
        was = {s["key"]: s for s in run["steps"]}
        broken = {k: (s["error"], by_hand_ok(s)) for k, s in was.items() if s["status"] == "failed"}
        fresh = self._continue(run, run["kind"], t, "")
        lanes = {}
        for s in fresh["steps"]:
            lane = lanes.setdefault(s["item"] or s["app_id"] or "", {"id": s["item"] or s["app_id"] or "", "name": s["label"].split(": ")[0],
                                                                      "kept": 0, "left": 0, "next": None})
            if s["status"] == "done":
                lane["kept"] += 1
                continue
            lane["left"] += 1
            if not lane["next"]:
                error, hand = broken.get(s["key"], (None, False))
                lane["next"] = {"key": s["key"], "label": s["label"], "phase": s["phase"], "error": error,
                                "by_hand": hand and fresh.get("id") == id_, "how": how_it_resumes(s["key"]) if error else ""}
        if "" in lanes:
            lanes[""]["name"] = "Oracle user"
        return {"id": id_, "kind": run["kind"], "env": run["env"], "title": run["title"], "target_id": run["target_id"],
                "kept": sum(x["kept"] for x in lanes.values()), "changed": fresh.get("id") != id_, "lanes": list(lanes.values()),
                "steps": [{k: s[k] for k in ("key", "label", "phase", "preview")} for s in fresh["steps"] if s["status"] != "done"]}

    def redo(self, env, which):
        """Something that a stopped upgrade already used was changed. Do those steps again when it continues."""
        runs = [r for r in self.store.all("runs") if r["kind"] == "upgrade" and r["env"] == env]
        if runs and runs[-1]["status"] in ("failed", "interrupted"):
            for s in runs[-1]["steps"]:
                if s["status"] == "done" and which(s):
                    s.update(status="pending", error=None, log=[], started=None, ended=None)
            self.store.put("runs", runs[-1])

    def _check_target(self, kind, t, early, accept):
        if kind in ("upgrade", "check"):
            server_upgrade.check(self, t["env"])
        if kind in ("prepare", "cutover"):
            if not self.env_ready(t["env"]):
                raise Blocked(f"The new {t['env']} servers and domains are not ready yet.")
            if not t["app_ids"]:
                raise Blocked("This move has no apps.")
        if kind == "prepare" and t["status"] not in ("planned", "failed", "rolled back"):
            raise Blocked("This move is already prepared.")
        if kind == "cutover":
            apps = self._wave_apps(t)
            if any(a["state"] == "attention" for a in apps):
                raise Blocked("An app in this move needs attention. Move it back before you try again.")
            left = [a for a in apps if a["state"] != "moved"]
            if not left:
                raise Blocked("Every app in this move is already on the new servers.")
            if any(a["state"] != "prepared" for a in left):
                raise Blocked("Prepare every app before you move them.")
            if not early and datetime.fromisoformat(t["planned_at"]) > datetime.now(timezone.utc):
                raise Blocked("The planned time has not come yet. Confirm that you want to start early.")
            warnings = self.all_warnings(t)
            if warnings and not accept:
                raise Blocked("Confirm these first: " + " ".join(warnings))
        if kind == "rollback" and not any(a["state"] in ("moved", "attention") for a in self._wave_apps(t)):
            raise Blocked("No app in this move is on the new servers.")

    def title(self, kind, t):
        if kind in ("upgrade", "check"):
            return f"{'Upgrade' if kind == 'upgrade' else 'Check'} the {t['env']} servers"
        return {"prepare": "Prepare {name}", "cutover": "Move {name}", "rollback": "Move back {name}"
                }[kind].format(**t) + f" ({t['env']})"

    def target(self, kind, id_):
        """What a run works on: a whole environment for a server upgrade, else one planned move."""
        if kind in ("upgrade", "check"):
            return {"id": id_, "env": id_, "name": id_} if id_ in ENVS else None
        return self.store.get("waves", id_)

    def _wave_apps(self, wave):
        return [a for a in (self.store.get("apps", i) for i in wave["app_ids"]) if a]

    def _apps_of(self, run):
        w = self.store.get("waves", run["target_id"]) if run["kind"] in ("prepare", "cutover", "rollback") else None
        return self._wave_apps(w) if w else []

    def _mark(self, run, status):
        kind, id_ = run["kind"], run["target_id"]
        if kind == "check":
            return
        if kind == "upgrade":
            server_upgrade.settle(self.store, run)
        elif self.store.get("waves", id_):
            word = {"running": {"prepare": "preparing", "cutover": "moving", "rollback": "moving back"}[kind],
                    "done": {"prepare": "prepared", "cutover": "moved", "rollback": "rolled back"}[kind]
                    }.get(status, "failed")
            self.store.patch("waves", id_, status=word)

    # ------------------------------------------------------------- execution
    def _execute(self, run_id):
        run = self.store.get("runs", run_id)
        try:
            target = self.target(run["kind"], run["target_id"])
            plan = self.build(run["kind"], target, run)
            if [p.key for p in plan] != [s["key"] for s in run["steps"]]:
                raise StepError("The inventory changed since this run was planned. Start a new run.")
            run["status"] = "running"
            self.store.put("runs", run)
            error = None
            for _, stage in groupby(zip(plan, run["steps"]), key=lambda x: x[0].phase):
                error = self._stage(run, list(stage))
                if error:
                    break
            run.update(status="failed" if error else "done", ended=now())
        except Exception as e:  # a bug must never leave a run looking active
            run.update(status="failed", ended=now(), error=f"{type(e).__name__}: {self.runner.clean(str(e))}")
            for a in self._apps_of(run):
                if a["state"] == "moving":
                    self.store.patch("apps", a["id"], state="attention", note="The move stopped unexpectedly.")
        self._mark(run, run["status"])
        self.store.put("runs", run)
        self.store.log("tool", f"{'Finished' if run['status'] == 'done' else 'Failed'}: {run['title']}")

    def _stage(self, run, pairs):
        """Run one stage. All its servers go at the same time. Everything else goes in order."""
        lanes = {}
        for step, rec in pairs:
            lanes.setdefault(step.lane, []).append((step, rec))

        def lane(items):
            for step, rec in items:
                if rec["status"] == "done":
                    continue
                error = self._do(run, step, rec)
                if error:
                    if run["kind"] == "cutover":
                        self._auto_back(run, step)
                    elif run["kind"] == "rollback" and self.store.get("apps", step.app_id)["state"] == "moving":
                        self.store.patch("apps", step.app_id, state="attention",
                                         note="Moving back stopped part way, so the app may be down. Check both servers now.")
                    return error
            return None

        if len(lanes) == 1:
            return lane(pairs)
        with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
            return next((x for x in list(pool.map(lane, lanes.values())) if x), None)

    def _do(self, run, step, rec):
        rec.update(status="running", started=now())
        self.store.put("runs", run)
        try:
            with self.runner.doing(env=run["env"], run_id=run["id"], title=run["title"], by=run["by"], step=rec["label"],
                                   phase=rec["phase"], **source_of(step.fn)), self.runner.step(rec["label"]) as shown:
                try:
                    step.fn(Ctx(self, run, rec))
                    rec["status"] = "done"
                except Exception as e:
                    rec.update(status="failed", error=self.runner.clean(str(e) if isinstance(e, StepError) else f"{type(e).__name__}: {e}"))
                    shown["error"] = rec["error"]
        except Exception as e:                   # the console itself must not leave a step looking active
            rec.update(status="failed", error=f"{type(e).__name__}: {e}")
        rec["ended"] = now()
        self.store.put("runs", run)
        if run["kind"] == "upgrade":
            server_upgrade.settle(self.store, run)
        return rec["error"] if rec["status"] == "failed" else None

    def _auto_back(self, run, failed):
        """A move failed part way. Put this one app back on the old servers."""
        a = self.store.get("apps", failed.app_id)
        if a["state"] != "moving":
            return              # nothing had been touched
        old, new = self.sides(a)
        for step in self.back_steps(a, old, new, "auto-"):
            rec = step.record()
            run["steps"].insert(self._last(run) + 1, rec)
            if self._do(run, step, rec):
                self.store.patch("apps", a["id"], state="attention",
                                 note="The move failed and the app could not be put back. Check both servers now.")
                return
        self.store.patch("apps", a["id"], state="prepared", note="The last move failed. The app is back on the old servers.")

    @staticmethod
    def _last(run):
        return max(i for i, s in enumerate(run["steps"]) if s["status"] in ("done", "failed", "running"))

    # ----------------------------------------------------------------- plans
    def build(self, kind, t, run=None):
        return getattr(self, "plan_" + kind)(t, run)

    def server_sides(self, sv):
        s = self.store.settings()
        return (Side(sv["old_host"], sv["old_home"], s["source_version"], "old"),
                Side(sv["new_host"], sv["new_home"], s["target_version"], "new"))

    def sides(self, item):
        """Old and new sides for a domain or an app, through the domain's lead server."""
        d = self.store.get("domains", item.get("domain_id", item["id"]))
        lead = self.store.get("servers", d["lead_id"])
        if not lead:
            raise StepError(f"Domain {d['name']} has no lead server.")
        return self.server_sides(lead)

    def plan_upgrade(self, t, run):
        return server_upgrade.plan(self, t["env"], run)

    def plan_check(self, t, run):
        return server_upgrade.readiness(self, t["env"])

    def undo_domain(self, id_, who, confirm=""):
        """Remove a domain from the new servers. Refused once any app is there."""
        with self.gate:
            d = self.store.get("domains", id_)
            if not d or d["status"] not in ("ready", "failed"):
                raise Blocked("There is nothing to undo.")
            if d["env"] == "Prod" and confirm != "Prod":
                raise Blocked("Type Prod to confirm work on production.")
            if self._busy(d["env"]):
                raise Blocked(f"Other work is still running in {d['env']}.")
            if d["env"] in self.store.settings()["signed_off"]:
                raise Blocked(f"{d['env']} is signed off, so its domains can no longer be removed here.")
            if any(a["domain_id"] == id_ and a["state"] != "on old" for a in self.store.all("apps")):
                raise Blocked("Apps are already deployed in this domain on the new servers.")
            _, new = self.sides(d)
            there = self.runner.run(new.show("domains"))
            if not there.ok:
                raise Blocked("The new server did not answer, so nothing was removed: " + self.runner.clean(there.err.strip()[-300:]))
            if d["name"] in [pick(r, "name", "domain", "domainname") for r in parse_csv(there.out)]:
                res = self.runner.run(new.show("apps", d["name"]))
                if not res.ok:
                    raise Blocked("The apps in this domain could not be read, so it was not removed: " + self.runner.clean(res.err.strip()[-300:]))
                if parse_csv(res.out):
                    raise Blocked("Apps are already deployed in this domain on the new servers.")
                res = self.runner.run(new.delete_domain(d["name"]))
                if not res.ok:
                    raise Blocked("The domain could not be removed: " + self.runner.clean(res.err.strip()[-300:]))
            self.redo(d["env"], lambda s: s["item"] == id_ and s["phase"] == server_upgrade.IMPORT)
            self.store.patch("domains", id_, status="not started")
            self.store.log(who, f"Removed domain {d['name']} from the new {d['env']} servers")

    # apps ----------------------------------------------------------------
    def _paths(self, a):
        lead = self.store.get("servers", self.store.get("domains", a["domain_id"])["lead_id"])
        folder = f"{lead['backup_dir'].rstrip('/')}/apps/{a['id']}"
        return folder, f"{folder}/{a['ear']}"

    def plan_prepare(self, w, run):
        steps = []
        for a in self._wave_apps(w):
            if a["state"] == "moved":
                continue
            steps += self._prepare_steps(a)
        return steps

    def _prepare_steps(self, a):
        old, new = self.sides(a)
        folder, ear = self._paths(a)
        id_, d = a["id"], a["domain"]
        profile = f"{folder}/<profile>.substvar"

        def check(c):
            state = app_state(c.run(old.app_status(a)).out, a)
            if state != "running":
                raise StepError(f"{a['name']} {a['version']} is {state} on the old servers. It must be running.")
            state = app_state(c.run(new.app_status(a)).out, a)
            if state not in ("absent", "stopped"):
                raise StepError(f"{a['name']} is already {state} on the new servers.")

        def carry(c):
            c.run(old.mkdir(folder))
            c.run(new.mkdir(folder))
            name = c.run(old.export_profile(folder, a)).out.strip().splitlines()
            if not name or not name[-1].endswith(".substvar") or "/" in name[-1]:
                raise StepError("bwadmin did not write a profile file.")
            c.vars[id_ + ":profile"] = name[-1]
            for src, dst in ((old.ear(d, a["ear"]), ear), (f"{folder}/{name[-1]}",) * 2):
                c.run(copy_file(old, src, new, dst))
                if c.run(old.sha(src)).out.strip() != c.run(new.sha(dst)).out.strip():
                    raise StepError(f"{dst} is not identical to the original.")

        def deploy(c):
            if app_state(c.run(new.app_status(a)).out, a) == "stopped":
                c.note("Already deployed and stopped.")
            else:
                c.run(new.upload(d, ear))
                c.run(new.deploy(a))
            c.run(new.apply_profile(a, f"{folder}/{c.vars[id_ + ':profile']}"))

        def confirm(c):
            state = app_state(c.run(new.app_status(a)).out, a)
            if state != "stopped":
                raise StepError(f"{a['name']} should be stopped on the new servers but is {state}. Check it now: "
                                "it may be running in both places.")
            if app_state(c.run(old.app_status(a)).out, a) != "running":
                raise StepError(f"{a['name']} is no longer running on the old servers.")
            self.store.patch("apps", id_, state="prepared", note="")

        n = a["name"]
        return [
            Step(f"{id_}:check", f"{n}: check both servers", check, [old.app_status(a), new.app_status(a)], id_),
            Step(f"{id_}:carry", f"{n}: copy the archive and profile", carry,
                 [old.export_profile(folder, a), copy_file(old, old.ear(d, a["ear"]), new, ear),
                  copy_file(old, profile, new, profile)], id_),
            Step(f"{id_}:deploy", f"{n}: deploy without starting", deploy,
                 [new.upload(d, ear), new.deploy(a), new.apply_profile(a, profile)], id_),
            Step(f"{id_}:confirm", f"{n}: confirm it is stopped on new, running on old", confirm,
                 [new.app_status(a), old.app_status(a)], id_),
        ]

    def plan_cutover(self, w, run):
        # On execution the plan must match the one recorded, whatever has moved since.
        ids = {s["app_id"] for s in run["steps"]} if run else None
        steps = []
        for a in self._wave_apps(w):
            if (ids is None and a["state"] != "moved") or (ids and a["id"] in ids):
                steps += self._move_steps(a)
        return steps

    def _move_steps(self, a):
        old, new = self.sides(a)
        id_, d, n = a["id"], a["domain"], a["name"]
        on_old, on_new = old.app_status(a), new.app_status(a)

        def check(c):
            if app_state(c.run(on_new).out, a) != "stopped":
                raise StepError(f"{n} is not deployed and stopped on the new servers. Prepare it again.")
            if app_state(c.run(on_old).out, a) != "running":
                raise StepError(f"{n} is not running on the old servers.")

        def stop(c):
            self.store.patch("apps", id_, state="moving", note="")
            c.run(old.stop_app(a))
            c.wait(on_old, lambda out: app_state(out, a) == "stopped", f"{n} did not stop on the old servers.")

        def start(c):
            if app_state(c.run(on_old).out, a) != "stopped":
                raise StepError(f"{n} is running again on the old servers, so it was not started on the new ones.")
            c.run(new.start_app(a))
            c.wait(on_new, lambda out: app_state(out, a) == "running", f"{n} did not start on the new servers.")
            self.store.patch("apps", id_, state="moved", note="", moved_at=now())

        return [Step(f"{id_}:check", f"{n}: check both servers", check, [on_new, on_old], id_),
                Step(f"{id_}:stop", f"{n}: stop on the old servers", stop, [old.stop_app(a), on_old], id_),
                Step(f"{id_}:start", f"{n}: start on the new servers", start, [new.start_app(a), on_new], id_)]

    def back_steps(self, a, old, new, prefix=""):
        id_, d, n = a["id"], a["domain"], a["name"]
        on_old, on_new = old.app_status(a), new.app_status(a)

        def stop(c):
            if not prefix:
                self.store.patch("apps", id_, state="moving", note="")
            if app_state(c.run(on_new).out, a) not in ("stopped", "absent"):
                c.run(new.stop_app(a))
            c.wait(on_new, lambda out: app_state(out, a) in ("stopped", "absent"),
                   f"{n} did not stop on the new servers, so it was not started on the old ones.")

        def start(c):
            if app_state(c.run(on_old).out, a) != "running":
                c.run(old.start_app(a))
            c.wait(on_old, lambda out: app_state(out, a) == "running", f"{n} did not start on the old servers.")
            if not prefix:
                self.store.patch("apps", id_, state="prepared", note="Moved back to the old servers.")

        return [Step(f"{prefix}{id_}:back_stop", f"{n}: put back, stop on the new servers", stop,
                     [new.stop_app(a), on_new], id_),
                Step(f"{prefix}{id_}:back_start", f"{n}: put back, start on the old servers", start,
                     [old.start_app(a), on_old], id_)]

    def plan_rollback(self, w, run):
        ids = {s["app_id"] for s in run["steps"]} if run else None
        steps = []
        for a in reversed(self._wave_apps(w)):
            if (ids is None and a["state"] in ("moved", "attention")) or (ids and a["id"] in ids):
                steps += self.back_steps(a, *self.sides(a))
        return steps

    # -------------------------------------------------------------- schedule
    def tick(self):
        """Start moves whose planned time has come, if a person asked for that."""
        for w in self.store.all("waves"):
            if not w.get("auto_start") or w["status"] != "prepared":
                continue
            late = datetime.now(timezone.utc) - datetime.fromisoformat(w["planned_at"])
            if late < timedelta(0):
                continue
            self.store.patch("waves", w["id"], auto_start=False)
            if late > MISSED_AFTER:
                self.store.patch("waves", w["id"], note="The planned time passed while the tool was closed. "
                                                        "Nothing was started.")
                self.store.log("tool", f"Missed the planned time for {w['name']}")
                continue
            try:
                self.start("cutover", w["id"], w.get("approved_by") or "schedule", confirm=w["env"],
                           accept_warnings=bool(w.get("accepted_warnings")))
            except Blocked as e:
                self.store.patch("waves", w["id"], note=f"Did not start on time. {e}")
                self.store.log("tool", f"Did not start {w['name']}: {e}")

    def run_schedule(self, stop):
        while not stop.wait(10):
            try:
                self.tick()
            except Exception as e:
                self.store.log("tool", f"Schedule check failed: {type(e).__name__}: {e}")
