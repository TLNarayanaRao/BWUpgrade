"""HTTP API for the React screens. It listens on this computer only."""
import csv
import io
import re
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .access import add_access
from .commands import HOST, NAME, ORA_NAME, ORA_USER, PATH, VERSION, parse_csv, pick
from .console import Console, source_of
from .engine import ACTIVE, ENVS, Engine
from .plan import Blocked, StepError
from .runners import SimRunner
from .seed import complete_sample, sample_database, sample_install, seed
from .records import Records
from .ssh import SshRunner
from .store import Store
from .testing import add_testing
from .vault import Vault

WORK = ("upgrade", "check", "prepare", "cutover", "rollback")
BUILD = 6                   # the screens ask for a restart when they are newer than the running server; raise both together
LOCAL = ("127.0.0.1", "localhost", "[::1]", "testserver")
SERVER_FIELDS = {"old_host": HOST, "new_host": HOST, "old_home": PATH, "new_home": PATH, "old_agent": NAME,
                 "new_agent": NAME, "backup_dir": PATH, "installer_dir": PATH, "response_file": PATH,
                 "agent_config": PATH}


class ServerIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    env: str
    old_host: str
    new_host: str
    old_home: str = "/opt/tibco/esb"
    new_home: str = "/opt/tibco/esb"
    old_agent: str
    new_agent: str
    backup_dir: str = "/opt/tibco/tmp/BackupDomain"
    installer_dir: str
    response_file: str = ""       # empty: the tool fills in TIBCO's own sample
    agent_config: str = ""        # empty: the same for the bwagent file


class DomainIn(BaseModel):
    name: str
    env: str
    lead_id: str


class DatabaseIn(BaseModel):
    host: str
    port: int = Field(1521, ge=1, le=65535)
    service: str
    user: str
    driver_jar: str


class PluginIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    folder: str
    response: str = ""


class InstallIn(BaseModel):
    network: str
    plugins: list[PluginIn] = Field(max_length=12)
    ems_dir: str
    jars_dir: str = ""
    accept_license: bool = False
    activation: str = Field("", max_length=600)        # kept with the passwords


class WaveIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    team: str = Field(max_length=60)
    env: str
    planned_at: datetime
    app_ids: list[str]
    auto_start: bool = False


class StartIn(BaseModel):
    kind: str
    target_id: str
    confirm: str = ""
    early: bool = False
    accept_warnings: bool = False
    resume: str | None = None
    by_hand: list[str] = []


class AutoIn(BaseModel):
    on: bool
    confirm: str = ""
    accept_warnings: bool = False


class StorageIn(BaseModel):
    kind: str
    host: str = Field("", max_length=200)
    port: int = Field(1521, ge=1, le=65535)
    service: str = Field("", max_length=100)
    user: str = Field("", max_length=130)
    password: str = Field("", max_length=200)
    use_existing: bool = False         # the new place has records already, and the person has seen that


class SettingsIn(BaseModel):
    target_version: str | None = None
    source_version: str | None = None
    prod_clearance: str | None = Field(None, max_length=400)


def need(ok, message):
    if not ok:
        raise Blocked(message)


def create_app(data_dir, live=False, delay=0.25, wait_seconds=None, poll_seconds=None, runner=None):
    data = Path(data_dir) / ("live" if live else "simulation")
    store = Store(data / "upgrade.db")
    sim = None
    vault = Vault(data)
    if live:
        runner = runner or SshRunner(store, vault, data)
    else:
        sim = runner = SimRunner(store, data / "servers.json", delay)
        if not store.all("servers"):
            seed(store)
            sim.reset()
        complete_sample(store, vault)
        # Records from before the one-button upgrade have no database details.
        store.set_settings(databases={**{e: sample_database(e) for e in ENVS}, **store.settings()["databases"]},
                           installs={**{e: sample_install(e) for e in ENVS}, **store.settings()["installs"]})
    store.set_settings(mode="live" if live else "simulation")
    store.pin_target()
    runner = Console(runner, store, vault, data, live)
    engine = Engine(store, runner, vault, wait_seconds or (300 if live else 5), poll_seconds or (5 if live else 0.5))
    records = Records(store, data, "live" if live else "simulation")
    runner.more_secrets = lambda: [p for p in (getattr(records.place, "_password", None),) if p]
    stop = threading.Event()

    @asynccontextmanager
    async def life(_):
        threading.Thread(target=engine.run_schedule, args=(stop,), daemon=True).start()
        yield
        stop.set()

    app = FastAPI(title="BusinessWorks upgrade tool", lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.engine, app.state.sim, app.state.records = store, engine, sim, records
    app.state.console = runner

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Stops other web pages in the person's browser from driving this tool.
        host = request.headers.get("host", "").rsplit(":", 1)[0]
        if host not in LOCAL:
            return JSONResponse({"error": "This tool answers only on this computer."}, 403)
        if request.method != "GET" and request.headers.get("x-bw-upgrade") != "1":
            return JSONResponse({"error": "Request refused."}, 403)
        return await call_next(request)

    @app.exception_handler(Blocked)
    async def blocked(_, e):
        return JSONResponse({"error": str(e)}, 409)

    @app.exception_handler(StepError)
    async def step_error(_, e):
        return JSONResponse({"error": str(e)}, 409)

    def who(request):
        name = (request.headers.get("x-person") or "").strip()[:60]
        need(name, "Enter your name first, so that the activity log shows who did this.")
        return name

    def idle(env):
        need(not any(r["status"] in ACTIVE and r["env"] == env for r in store.all("runs")),
             f"Work is running in {env}. Wait for it to finish.")

    def tail(step):
        """The newest line that the running command printed, so that people see it move."""
        lines = [ln.strip() for ln in (step["log"][-1].get("out") or step["log"][-1].get("note") or "").splitlines() if ln.strip()] if step["log"] else []
        return lines[-1][:160] if lines else ""

    @app.get("/api/state")
    def state():
        runs = store.all("runs")
        lane = lambda r: (r["target_id"], r["kind"] == "check")  # noqa: E731
        newest = {lane(r): r["id"] for r in runs}
        for r in runs:
            if newest[lane(r)] == r["id"]:       # enough to draw live progress, without the commands
                r["progress"] = [{k: s.get(k) for k in ("key", "label", "phase", "item", "app_id", "status", "error",
                                                        "started", "ended")} | ({"tail": tail(s)} if s["status"] == "running" else {})
                                 for s in r["steps"]]
            r["done"] = sum(s["status"] == "done" for s in r["steps"])
            r["total"] = len(r["steps"])
            r["now"] = next((s["label"] for s in r["steps"] if s["status"] == "running"), None)
            r["error"] = r.get("error") or next((s["error"] for s in r["steps"] if s["error"]), None)
            del r["steps"], r["vars"]
        waves = store.all("waves")
        for w in waves:
            w["warnings"] = engine.wave_warnings(w)
        settings = store.settings()
        domains = store.all("domains")
        if sim:
            for d in domains:
                d["appnodes"] = sim.nodes(d)
        return {"envs": [{"name": e, "blocked": engine.open_reason(e), "ready": engine.env_ready(e),
                          "signed_off": settings["signed_off"].get(e)} for e in ENVS],
                "servers": store.all("servers"), "domains": domains, "apps": store.all("apps"),
                "waves": waves, "runs": runs[::-1][:200], "settings": settings,
                "storage": records.view(), "build": BUILD, "saved": vault.names()}

    @app.get("/api/runs/{id_}")
    def run(id_: str):
        r = store.get("runs", id_)
        need(r, "That run no longer exists.")
        return r

    @app.get("/api/console")
    def console(after: int = 0):
        """What changed in the live console since the last question."""
        return runner.since(after)

    @app.get("/api/console/{id_}")
    def console_entry(id_: int):
        e = runner.one(id_)
        need(e, "This entry is no longer kept.")
        return e

    @app.get("/api/console-text")
    def console_text(env: str = "", hosts: str = ""):
        name = re.sub(r"[^A-Za-z0-9.-]", "", f"console-{env}-{hosts}".strip("-").lower()) or "console"
        return Response(runner.text(env, hosts), media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}.txt"'})

    @app.get("/api/audit")
    def audit():
        return store.audit()

    @app.get("/api/preview/{kind}/{id_}")
    def preview(kind: str, id_: str):
        need(kind in WORK, "Unknown kind of work.")
        t = engine.target(kind, id_)
        need(t, "That item no longer exists.")
        return [{k: s.record()[k] for k in ("label", "phase", "preview")} for s in engine.build(kind, t)]

    @app.post("/api/runs")
    def start(body: StartIn, request: Request):
        need(body.kind in WORK, "Unknown kind of work.")
        r = engine.start(body.kind, body.target_id, who(request), body.confirm, body.early, body.accept_warnings,
                         body.resume, body.by_hand)
        return {"id": r["id"]}

    @app.post("/api/envs/{env}/sign-off")
    def sign_off(env: str, request: Request):
        need(env in ENVS, "Unknown environment.")
        engine.sign_off(env, who(request))
        return {}

    @app.delete("/api/envs/{env}/sign-off")
    def reopen(env: str, request: Request):
        need(env in ENVS, "Unknown environment.")
        engine.reopen(env, who(request))
        return {}

    @app.get("/api/waves/{id_}/warnings")
    def warnings(id_: str):
        """What a person should know before this move. Asked only when it is needed, because it reads the test records."""
        w = store.get("waves", id_)
        need(w, "That move no longer exists.")
        return engine.all_warnings(w)

    @app.get("/api/runs/{id_}/resume")
    def resume_plan(id_: str):
        """Where each server, domain or app continues, and which steps are left."""
        return engine.resume_plan(id_)

    @app.get("/api/runs/{id_}/report")
    def run_report(id_: str):
        """Every command of a run with its result, as text, for a change ticket."""
        r = store.get("runs", id_)
        need(r, "That run no longer exists.")
        out = [r["title"], f"Status: {r['status']}", f"Started by {r['by']} at {r['created']}", f"Ended at {r['ended'] or '-'} (UTC)",
               "Simulation: no real server was contacted" if sim else "Real servers", ""]
        for x in r.get("stops", []):
            out += [f"Stopped at {x['at']} ({x['status']}), resumed by {x['by']} at {x['resumed']}"]
            out += [f"   {s['label']}: {s['error']}" for s in x["steps"]] + ([f"   {x['error']}"] if x["error"] else []) + [""]
        for n, s in enumerate(r["steps"], 1):
            out += [f"{n}. {s['label']}: {s['status']}", f"   {s['started'] or '-'} to {s['ended'] or '-'}"]
            out += [f"   Problem: {s['error']}"] if s["error"] else []
            for c in s["log"]:
                if "note" in c:
                    out.append(f"   Note: {c['note']}")
                    continue
                out.append(f"   [{c['host']}] {c['command']}")
                out += [f"      {ln}" for ln in (c["out"] + c["err"]).splitlines()] + ([f"      ended with code {c['code']}"] if c["code"] else [])
            out.append("")
        day = r["created"][:10]
        return Response("\r\n".join(out), media_type="text/plain; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="{r["env"].lower()}-{r["kind"]}-{day}.txt"'})

    # inventory -----------------------------------------------------------
    def check_server(body, id_=None):
        need(body.env in ENVS, "Unknown environment.")
        for f, rule in SERVER_FIELDS.items():
            need(f in ("response_file", "agent_config") and not getattr(body, f) or rule.match(getattr(body, f)), f"{f.replace('_', ' ').capitalize()} has characters that are not allowed.")
        for f in ("old_home", "new_home", "backup_dir", "installer_dir", "response_file", "agent_config"):
            need(".." not in getattr(body, f), f"{f.replace('_', ' ').capitalize()} must not contain '..'.")
        need(body.old_host != body.new_host,
             "The old and new host must differ. Two versions on one server is not supported yet.")
        for s in store.all("servers"):
            if s["id"] != id_:
                need(not {body.old_host, body.new_host} & {s["old_host"], s["new_host"]},
                     f"{s['name']} already uses one of these hosts.")
                need(s["env"] != body.env or (s["old_agent"] != body.old_agent and s["new_agent"] != body.new_agent),
                     f"{s['name']} already uses one of these agent names.")

    @app.post("/api/servers")
    def add_server(body: ServerIn, request: Request):
        name = who(request)
        check_server(body)
        need(body.env not in store.settings()["signed_off"], f"{body.env} is already signed off.")
        s = store.put("servers", {**body.model_dump(), "status": "not started"})
        store.log(name, f"Added server {s['name']}")
        return s

    @app.put("/api/servers/{id_}")
    def edit_server(id_: str, body: ServerIn, request: Request):
        name = who(request)
        old = store.get("servers", id_)
        need(old, "That server no longer exists.")
        idle(old["env"])
        need(old["status"] != "ready", "This server is already set up, so its details are fixed.")
        need(old["env"] == body.env, "A server cannot change environment. Remove it and add it again.")
        check_server(body, id_)
        moved = any(old[k] != getattr(body, k) for k in ("old_host", "new_host", "old_home", "new_home"))
        if any(old[k] != getattr(body, k) for k in SERVER_FIELDS):
            engine.redo(old["env"], lambda s: s["item"] == id_ and (moved or s["phase"] != "Install"))
        store.log(name, f"Changed server {body.name}")
        return store.put("servers", {**old, **body.model_dump()})

    @app.delete("/api/servers/{id_}")
    def drop_server(id_: str, request: Request):
        name = who(request)
        s = store.get("servers", id_)
        need(s, "That server no longer exists.")
        idle(s["env"])
        need(s["status"] != "ready", "This server is already set up. Removing it here would hide it.")
        need(not any(d["lead_id"] == id_ for d in store.all("domains")), "A domain uses this as its lead server.")
        store.delete("servers", id_)
        store.log(name, f"Removed server {s['name']} from the list")
        return {}

    @app.post("/api/domains")
    def add_domain(body: DomainIn, request: Request):
        name = who(request)
        need(NAME.match(body.name), "The domain name has characters that are not allowed.")
        lead = store.get("servers", body.lead_id)
        need(lead and lead["env"] == body.env, "Choose a lead server in the same environment.")
        need(not any(d["env"] == body.env and d["name"] == body.name for d in store.all("domains")),
             "This domain is already in the list.")
        need(body.env not in store.settings()["signed_off"], f"{body.env} is already signed off.")
        store.log(name, f"Added domain {body.name}")
        return store.put("domains", {**body.model_dump(), "status": "not started"})

    @app.delete("/api/domains/{id_}")
    def drop_domain(id_: str, request: Request):
        name = who(request)
        d = store.get("domains", id_)
        need(d, "That domain no longer exists.")
        idle(d["env"])
        need(d["status"] == "not started", "This domain is on the new servers. Undo it there first.")
        mine = [a["id"] for a in store.all("apps") if a["domain_id"] == id_]
        free(mine)
        for i in mine:
            store.delete("apps", i)
        store.delete("domains", id_)
        store.log(name, f"Removed domain {d['name']} and its {len(mine)} apps from the list")
        return {}

    def free(ids):
        planned = {i: w["name"] for w in store.all("waves") for i in w["app_ids"]}
        for i in ids:
            a = store.get("apps", i)
            need(i not in planned, f"{a['name']} is part of {planned.get(i)}. Take it out of that move first.")
            need(a["state"] == "on old", f"{a['name']} is already on the new servers, so it stays in the list.")

    @app.put("/api/envs/{env}/database")
    def set_database(env: str, body: DatabaseIn, request: Request):
        name = who(request)
        need(env in ENVS, "Unknown environment.")
        idle(env)
        need(not any(s["env"] == env and s["status"] == "ready" for s in store.all("servers")),
             f"The new {env} servers already use this database, so its details are fixed.")
        db = {**body.model_dump(), "user": body.user.upper()}
        for f, rule in {"host": HOST, "service": ORA_NAME, "user": ORA_USER, "driver_jar": PATH}.items():
            need(rule.match(db[f]), f"{f.replace('_', ' ').capitalize()} is empty or has characters that are not allowed.")
        need(".." not in db["driver_jar"], "Driver jar must not contain '..'.")
        saved = store.settings()["databases"]
        same = lambda x: (x["host"].lower(), x["service"].lower(), x["user"])  # noqa: E731
        for other, x in saved.items():
            need(other == env or same(x) != same(db), f"{other} already uses this database user. Each environment needs its own.")
        store.set_settings(databases={**saved, env: db})
        if saved.get(env) != db:
            engine.redo(env, lambda s: s["key"] == "database" or s["key"].split(":")[-1] in ("check_new", "configure", "driver"))
        store.log(name, f"Changed the Oracle details for {env}")
        return db

    @app.put("/api/envs/{env}/install")
    def set_install(env: str, body: InstallIn, request: Request):
        name = who(request)
        need(env in ENVS, "Unknown environment.")
        idle(env)
        need(not any(s["env"] == env and s["status"] == "ready" for s in store.all("servers")),
             f"The new {env} servers already use these files, so they are fixed.")
        need(NAME.match(body.network), "The network name is empty or has characters that are not allowed.")
        need(not any(e != env and x["network"] == body.network for e, x in store.settings()["installs"].items()),
             "Another environment already uses this network name. Each one needs its own.")
        for p in (*(x for i in body.plugins for x in (i.folder, *filter(None, (i.response,)))), body.ems_dir, *filter(None, (body.jars_dir,))):
            need(PATH.match(p) and ".." not in p, f"This path is not allowed: {p or '(empty)'}")
        old, new = store.settings()["installs"].get(env), body.model_dump(exclude={"activation"})
        activation = body.activation.strip()
        if activation:
            need(activation.startswith("/") or activation.lower().startswith(("http://", "https://")), "The activation is the address of "
                 "your TIBCO Activation Service, or the full path of the folder with the license file on the new servers.")
            vault.set(f"activation:{env}", activation)
        store.set_settings(installs={**store.settings()["installs"], env: new})
        if old != new or activation:
            engine.redo(env, lambda s: s["key"].split(":")[-1] in ("check_new", "configure", "ems", "jars"))
        store.log(name, f"Changed the installation files for {env}")
        return new

    add_access(app, store, engine, vault, runner, who, idle, live)

    @app.post("/api/domains/{id_}/undo")
    def undo_domain(id_: str, request: Request, confirm: str = ""):
        name, d = who(request), store.get("domains", id_)
        with runner.doing(env=d and d["env"], title=f"Remove {d['name'] if d else 'a domain'} from the new servers", by=name, **source_of(engine.undo_domain)):
            engine.undo_domain(id_, name, confirm)
        return {}

    def add_apps(d, rows, team=""):
        """Add apps that are not listed yet. Returns how many were added and why others were not."""
        known = {(a["domain_id"], a["name"], a["version"], a["appspace"]) for a in store.all("apps")}
        added, skipped = 0, []
        for name, version, space, ear, t, *more in rows:
            nodes = [n.strip() for n in (more[0] if more else "").split(";") if n.strip()]
            if not all(NAME.match(x or "") for x in (name, version, space, ear, *nodes)):
                skipped.append(f"{name or '(no name)'}: a value is missing or has characters that are not allowed")
            elif (d["id"], name, version, space) in known:
                skipped.append(f"{name}: already in the list")
            else:
                known.add((d["id"], name, version, space))
                a = store.put("apps", {"name": name, "version": version, "ear": ear, "team": (t or team or "Unassigned")[:60],
                                   "env": d["env"], "domain_id": d["id"], "domain": d["name"], "appspace": space,
                                   "appnodes": nodes, "state": "on old", "note": ""})
                if sim:
                    sim.add_app(a)
                added += 1
        return {"added": added, "skipped": skipped}

    @app.post("/api/domains/{id_}/scan")
    def scan(id_: str, request: Request):
        """Read the list of apps from the old servers. Changes nothing there."""
        name = who(request)
        d = store.get("domains", id_)
        need(d, "That domain no longer exists.")
        old, _ = engine.sides(d)
        with runner.doing(env=d["env"], title=f"Read apps from {d['name']}", by=name, **source_of(scan)):
            res = runner.run(old.show("apps", d["name"]))
            seen = runner.run(old.show("appnodes", d["name"])) if res.ok else res
        need(res.ok, "The old server did not answer: " + runner.clean(res.err.strip()[-300:]))
        rows = []
        for r in parse_csv(res.out):
            n, v = pick(r, "name", "application", "applicationname", "appname"), pick(r, "version", "applicationversion")
            ear = pick(r, "archive", "archivename", "ear") or f"{n}_{v}{'.0' if v.count('.') == 1 else ''}.ear"
            rows.append((n, v, pick(r, "appspace", "appspacename"), ear, ""))
        # The names of the AppNodes are only shown to people, so the apps are kept even without them.
        res, nodes = seen, {}
        for r in parse_csv(res.out) if res.ok else []:
            nodes.setdefault(pick(r, "appspace", "appspacename"), []).append(pick(r, "name", "appnode", "appnodename"))
        if nodes:
            store.patch("domains", id_, appnodes=nodes)
        out = add_apps(d, rows)
        store.log(name, f"Read apps from {d['name']}: {out['added']} added")
        return out

    @app.post("/api/apps/import")
    async def import_apps(request: Request):
        name = who(request)
        text = (await request.body()).decode("utf-8-sig", errors="replace")
        need(len(text) < 2_000_000, "This file is too large.")
        rows = list(csv.DictReader(io.StringIO(text)))
        want = {"environment", "domain", "appspace", "application", "version", "ear", "team"}
        need(rows and want <= {(k or "").strip().lower() for k in rows[0]},
             "The first line must name these columns: " + ", ".join(sorted(want)) + ".")
        total = {"added": 0, "skipped": []}
        domains = {(d["env"], d["name"]): d for d in store.all("domains")}
        for n, raw in enumerate(rows, 2):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if isinstance(v, (str, type(None)))}
            d = domains.get((r["environment"], r["domain"]))
            if not d:
                total["skipped"].append(f"Line {n}: add domain {r['domain']} in {r['environment']} first")
                continue
            one = add_apps(d, [(r["application"], r["version"], r["appspace"], r["ear"], r["team"], r.get("appnode") or "")])
            total["added"] += one["added"]
            total["skipped"] += [f"Line {n}: {x}" for x in one["skipped"]]
        store.log(name, f"Imported apps: {total['added']} added")
        return total

    @app.get("/api/apps/example")
    def example():
        return FileResponse(Path(__file__).resolve().parents[2] / "apps-example.csv", media_type="text/csv",
                            filename="apps-example.csv")

    @app.post("/api/apps/team")
    async def set_team(request: Request):
        name, body = who(request), await request.json()
        team = str(body.get("team", "")).strip()[:60]
        need(team, "Enter a team name.")
        ids = [i for i in body.get("ids", []) if store.get("apps", i)]
        for i in ids:
            store.patch("apps", i, team=team)
        store.log(name, f"Set team {team} on {len(ids)} apps")
        return {}

    @app.post("/api/apps/remove")
    async def remove_apps(request: Request):
        """Take apps off the list, such as a wrong line of a CSV file. Nothing changes on any server."""
        name = who(request)
        ids = [i for i in (await request.json()).get("ids", []) if store.get("apps", i)]
        for env in {store.get("apps", i)["env"] for i in ids}:
            idle(env)
        free(ids)
        for i in ids:
            store.delete("apps", i)
        store.log(name, f"Removed {len(ids)} apps from the list")
        return {"removed": len(ids)}

    # moves ---------------------------------------------------------------
    def check_wave(body, id_=None):
        need(body.env in ENVS, "Unknown environment.")
        need(body.app_ids, "Choose at least one app.")
        need(body.planned_at.tzinfo, "The planned time needs a time zone.")
        taken = {i: w["name"] for w in store.all("waves") if w["id"] != id_ for i in w["app_ids"]}
        for i in body.app_ids:
            a = store.get("apps", i)
            need(a and a["env"] == body.env, f"Every app must be in {body.env}.")
            need(i not in taken, f"{a['name']} is already part of {taken.get(i)}.")

    def wave_rec(body):
        return {**body.model_dump(exclude={"planned_at", "auto_start"}),
                "app_ids": list(dict.fromkeys(body.app_ids)),
                "planned_at": body.planned_at.astimezone(timezone.utc).isoformat(timespec="seconds")}

    @app.post("/api/waves")
    def add_wave(body: WaveIn, request: Request):
        name = who(request)
        check_wave(body)
        store.log(name, f"Planned {body.name} in {body.env}")
        return store.put("waves", {**wave_rec(body), "auto_start": False, "status": "planned", "note": ""})

    @app.put("/api/waves/{id_}")
    def edit_wave(id_: str, body: WaveIn, request: Request):
        name = who(request)
        w = store.get("waves", id_)
        need(w, "That move no longer exists.")
        idle(w["env"])
        need(body.env == w["env"], "A move cannot change environment.")
        same_apps = set(body.app_ids) == set(w["app_ids"])
        need(same_apps or w["status"] == "planned", "Apps can be changed only before the move is prepared.")
        check_wave(body, id_)
        # A new date needs a new go-ahead for an automatic start.
        store.log(name, f"Changed {body.name}")
        return store.put("waves", {**w, **wave_rec(body), "auto_start": False, "note": ""})

    @app.delete("/api/waves/{id_}")
    def drop_wave(id_: str, request: Request):
        name = who(request)
        w = store.get("waves", id_)
        need(w, "That move no longer exists.")
        idle(w["env"])
        need(not any(a["state"] in ("moved", "moving", "attention") for a in engine._wave_apps(w)),
             "Apps in this move are on the new servers. Move them back first.")
        store.delete("waves", id_)
        store.log(name, f"Removed {w['name']}")
        return {}

    @app.post("/api/waves/{id_}/auto")
    def auto(id_: str, body: AutoIn, request: Request):
        name = who(request)
        w = store.get("waves", id_)
        need(w, "That move no longer exists.")
        if body.on:
            need(w["status"] == "prepared", "Prepare the apps first.")
            need(datetime.fromisoformat(w["planned_at"]) > datetime.now(timezone.utc), "The planned time has passed.")
            need(w["env"] != "Prod" or body.confirm == "Prod", "Type Prod to confirm work on production.")
            warnings = engine.all_warnings(w)
            need(not warnings or body.accept_warnings, "Confirm these first: " + " ".join(warnings))
        store.log(name, f"Turned {'on' if body.on else 'off'} automatic start for {w['name']}")
        store.patch("waves", id_, auto_start=body.on, approved_by=name, accepted_warnings=body.accept_warnings, note="")
        return {}

    remember_apps, engine.test_warnings = add_testing(app, store, records, who)

    # settings ------------------------------------------------------------
    @app.put("/api/settings")
    def settings(body: SettingsIn, request: Request):
        name = who(request)
        new = {k: v for k, v in body.model_dump().items() if v is not None}
        now_ = store.settings()
        for k in ("target_version", "source_version"):
            if k in new and new[k] != now_[k]:
                need(VERSION.match(new[k]), "Write the version as three numbers, such as 6.12.0.")
                need(all(s["status"] == "not started" for s in store.all("servers")),
                     "The version is fixed once the first server has been started.")
        merged = {**now_, **new}
        need(tuple(map(int, merged["target_version"].split("."))) > tuple(map(int, merged["source_version"].split("."))),
             "The target version must be newer than the current version.")
        store.set_settings(**new)
        store.log(name, "Changed settings: " + ", ".join(f"{k.replace('_', ' ')} = {v}" for k, v in new.items()))
        return store.settings()

    # where the test records are kept ---------------------------------------
    def place(body):
        if body.kind == "local":
            return records.local, None
        need(body.kind == "oracle", "Choose where to keep the records.")
        cfg = {"host": body.host.strip(), "port": body.port, "service": body.service.strip(), "user": body.user.strip()}
        need(HOST.match(cfg["host"]) and cfg["service"] and cfg["user"], "Enter the host, the service name and the user.")
        return records.oracle(cfg, body.password), cfg

    def asking(body):
        return runner.python(f"oracledb.connect(user={body.user!r}, dsn='{body.host}:{body.port}/{body.service}'); SELECT COUNT(*) FROM BWU_RECORDS"
                             if body.kind == "oracle" else "open the test records on this computer", body.host if body.kind == "oracle" else "")

    @app.post("/api/storage/check")
    def check_storage(body: StorageIn, request: Request):
        """Sign in and count. Changes nothing."""
        name = who(request)
        with runner.doing(title="Check the place for the test records", by=name, **source_of(check_storage)), asking(body) as box:
            new, _ = place(body)
            out = {"there": new.count(), "here": records.count()}
            if new.kind == "oracle":
                out["version"] = new.version()
                new.close()
            box["out"] = f"{'Oracle ' + out['version'] if 'version' in out else 'This computer'}: {out['there']} records there now"
        return out

    @app.put("/api/storage")
    def set_storage(body: StorageIn, request: Request):
        name = who(request)
        new, cfg = place(body)
        there = new.count()
        same = new.kind == records.place.kind and (new.kind == "local" or cfg == {k: records.view()[k] for k in cfg})
        need(same or not there or not records.count() or body.use_existing,
             f"That place already holds {there} test records. Confirm that you want to use those.")
        if not same and not there:
            remember_apps()
        with runner.doing(title="Choose the place for the test records", by=name, **source_of(records.switch)), \
                runner.python("create the tables if they are missing, then copy the test records" if cfg else "copy the test records to this computer", body.host) as box:
            copied = records.switch(new, cfg)
            box["out"] = f"{0 if same else copied} records copied"
        store.log(name, "Test records are kept " + (f"in Oracle, {cfg['user']} in {cfg['service']} on {cfg['host']}" if cfg else "on this computer")
                  + (f". {copied} copied" if copied and not same else ""))
        return {"copied": 0 if same else copied, "there": there}

    @app.post("/api/simulation/reset")
    def reset(request: Request):
        name = who(request)
        need(sim, "This works only in simulation.")
        for e in ENVS:
            idle(e)
        seed(store)
        complete_sample(store, vault)
        store.set_settings(mode="simulation")
        store.pin_target()
        runner.reset()
        store.log(name, "Reset the simulation")
        return {}

    @app.post("/api/simulation/fault")
    async def fault(request: Request):
        who(request)
        need(sim, "This works only in simulation.")
        body = await request.json()
        kinds = ("install", "plugin", "db_login", "start_agent", "restore_structure", "copy", "stop_app", "start_app")
        need(body.get("kind") in (None, *kinds), "Unknown failure.")
        store.set_settings(sim_fault={"kind": body["kind"], "name": body.get("name") or None} if body.get("kind") else None)
        return {}

    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/")
        def index():
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})
    return app
