"""The Testing screen of DEV, QA and Pre-prod: a record of who tested what, and the result.

This tool does not run tests. People test, and write down here what they saw. The sections follow
qTest: requirements, test cases with steps, test cycles, test runs, defects and reports.

A result is never changed or deleted. A correction is a new entry, and the newest one counts.
"""
import csv
import io
import re
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import quote

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .excel import read_sheets
from .plan import Blocked
from .store import now
from .test_library import CORE, LIBRARY
from .test_report import build

TEST_ENVS = ("DEV", "QA", "Pre-prod")
RESULTS = ("Passed", "Failed", "Blocked", "Incomplete")
LEVELS = ("Critical", "High", "Medium", "Low")
TYPES = ("Smoke", "Functional", "Integration", "Regression", "Performance", "Other")
DEFECT_STATES = ("New", "In progress", "Ready to retest", "Closed")
MAX_FILE = 10_000_000
# Files that a browser may show by itself. Anything else, such as HTML, could run code, so it is only downloaded.
VIEW = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
        **dict.fromkeys((".txt", ".log", ".csv", ".json", ".xml", ".md"), "text/plain; charset=utf-8")}

# The columns of the Excel sheet, and the headings that are understood for each.
COLUMNS = {
    "name": ("Application Name", "application", "applicationname", "app", "appname", "applications"),
    "appnode": ("AppNode Name", "appnode", "appnodename", "appnodes", "appnodenames"),
    "appspace": ("AppSpace Name", "appspace", "appspacename"),
    "team": ("DeliveryTeam", "deliveryteam", "deliveryteamname", "team", "teamname"),
    "domain": ("Domain", "domain", "domainname"),
    "version": ("Version", "version", "appversion", "applicationversion"),
    "assigned": ("Assigned to", "assignedto", "assigned", "tester"),
    "env": ("Environment", "environment", "env"),
}
MUST = ("name", "appspace")
# The same for a sheet of test cases, with one row for each step.
CASE_COLUMNS = {
    "app": COLUMNS["name"],
    "appspace": COLUMNS["appspace"],
    "name": ("Test Case", "testcase", "testcasename", "test", "testname", "name"),
    "do": ("Step", "step", "teststep", "stepdescription", "teststepdescription", "whattodo", "action"),
    "expect": ("Expected Result", "expectedresult", "expectedresults", "expected", "teststepexpectedresult"),
    "description": ("Description", "description", "testcasedescription"),
    "precondition": ("Precondition", "precondition", "preconditions"),
    "data": ("Test Data", "testdata", "data"),
    "type": ("Type", "type", "testtype", "testcasetype"),
    "priority": ("Priority", "priority", "testcasepriority"),
    "assigned": COLUMNS["assigned"],
    "needs": ("Requirements", "requirements", "requirement", "requirementnumber", "requirementid"),
}
CASE_MUST = ("app", "name", "do")

CYCLE_KINDS = ("After the server upgrade", "After the app moves", "Regression", "Performance", "Baseline on the old version", "Other")
DECISIONS = ("Go", "Go with known problems", "No go")
OPEN_BAD = lambda d: d["status"] != "Closed" and d["severity"] in ("Critical", "High")  # noqa: E731


class Step(BaseModel):
    do: str = Field(min_length=1, max_length=2000)
    expect: str = Field("", max_length=2000)


class RequirementIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field("", max_length=4000)
    priority: str = "Medium"
    app_id: str | None = None          # None: it concerns every app


class CaseIn(BaseModel):
    app_id: str
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    precondition: str = Field("", max_length=4000)
    data: str = Field("", max_length=4000)
    type: str = "Functional"
    priority: str = "Medium"
    assigned: str = Field("", max_length=60)
    steps: list[Step] = Field(min_length=1, max_length=60)
    requirement_ids: list[str] = []


class Point(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    done: bool = False


class SignIn(BaseModel):
    decision: str
    note: str = Field("", max_length=2000)


class CopyIn(BaseModel):
    source: str


class AssignIn(BaseModel):
    run_ids: list[str] = Field(min_length=1, max_length=2000)
    assigned: str = Field("", max_length=60)


class CycleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = "Other"
    goal: str = Field("", max_length=2000)
    lead: str = Field("", max_length=60)
    testers: str = Field("", max_length=400)
    teams: list[str] = Field([], max_length=100)       # empty: every delivery team
    out_of_scope: str = Field("", max_length=2000)
    setup: str = Field("", max_length=4000)
    risks: str = Field("", max_length=4000)
    entry: list[Point] = Field([], max_length=30)
    exit: list[Point] = Field([], max_length=30)
    pass_rate: int = Field(100, ge=0, le=100)
    start: date
    end: date
    closed: bool = False
    fill: bool = False                 # on creation: add every test case of this environment


class DefectIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field("", max_length=4000)
    severity: str = "Medium"
    status: str = "New"
    app_id: str
    assigned: str = Field("", max_length=60)
    link: str = Field("", max_length=400)
    comment: str = Field("", max_length=2000)       # added to its history


class RunsIn(BaseModel):
    cycle_id: str
    case_ids: list[str]
    assigned: str = Field("", max_length=60)


class StepResult(BaseModel):
    result: str = ""
    actual: str = Field("", max_length=2000)


class NewDefect(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    severity: str = "Medium"
    link: str = Field("", max_length=400)


class ResultIn(BaseModel):
    run_ids: list[str] = Field(min_length=1, max_length=500)
    result: str
    actual: str = Field("", max_length=4000)
    link: str = Field("", max_length=400)
    file_ids: list[str] = Field([], max_length=20)
    version: str = ""                  # only for an app that is not on the Apps tab
    steps: list[StepResult] = []
    defect: NewDefect | None = None
    close_defects: list[str] = Field([], max_length=50)      # defects of this run that the retest shows to be fixed


# What records from an earlier version of the tool do not have.
ADDED = {
    "cycles": lambda: {"kind": "Other", "lead": "", "testers": "", "teams": [], "out_of_scope": "", "setup": "", "risks": "", "entry": [], "exit": [],
                       "pass_rate": 100, "signoffs": []},
    "cases": lambda: {"data": "", "priority": "Medium"},
    "defects": lambda: {"history": []},
}
KINDS = {"requirements": (RequirementIn, "RQ"), "cases": (CaseIn, "TC"), "cycles": (CycleIn, "CY"), "defects": (DefectIn, "DF")}


def need(ok, message):
    if not ok:
        raise Blocked(message)


def app_key(a):
    return tuple(a[k].lower() for k in ("domain", "appspace", "name"))


def read_apps(data, env, domain):
    """The apps in an Excel file: [{line, name, ..., problem}]. Rows for one app on several AppNodes become one.

    The sheet has no Domain column as a rule, so its apps go to the domain that the person chose.
    """
    rows, heads = find_table(data, COLUMNS, MUST)
    return _rows(rows, heads, env, domain)


def find_table(data, columns, must):
    """The rows below the first heading row that has the columns in must, and which column holds what."""
    seen = []
    for _, rows in read_sheets(data):
        for n, cells in list(rows.items())[:20]:
            heads = {}
            for c, text in cells.items():
                plain = re.sub(r"[^a-z]", "", text.lower())
                k = next((k for k, (_, *words) in columns.items() if plain in words), None)
                if k and k not in heads.values():
                    heads[c] = k
            if set(must) <= set(heads.values()):
                return [(i, r) for i, r in rows.items() if i > n], heads
            seen.append([columns[k][0] for k in must if k not in heads.values()])
    missing = min(seen, key=len, default=[columns[k][0] for k in must])
    raise Blocked(f"The sheet needs a heading row. Missing: {', '.join(missing)}. The template shows every column.")


def read_cases(data):
    """The test cases in an Excel file, one row for each step. A row without a test case adds a step to the one above."""
    rows, heads = find_table(data, CASE_COLUMNS, CASE_MUST)
    out = []
    for line, cells in rows:
        r = {k: "" for k in CASE_COLUMNS} | {k: cells.get(c, "") for c, k in heads.items()}
        if not any(r.values()):
            continue
        step = {"do": r.pop("do"), "expect": r.pop("expect")}
        last = out[-1] if out else None
        # Merged cells and sheets that repeat the name on every row both mean the same test case.
        if last and (not r["name"] and r["app"].lower() in ("", last["app"].lower()) or
                     r["name"] and (r["app"].lower() or last["app"].lower(), r["name"].lower()) == (last["app"].lower(), last["name"].lower())
                     and r["appspace"].lower() in ("", last["appspace"].lower())):
            if any(step.values()):
                last["steps"].append(step)
            for k, v in r.items():
                last[k] = last[k] or v
            continue
        out.append({**r, "line": line, "steps": [step] if any(step.values()) else []})
    need(out, "There are no test cases below the headings.")
    return out


def _rows(rows, heads, env, domain):
    out, by_key = [], {}
    for line, cells in rows:
        r = {k: "" for k in COLUMNS} | {k: cells.get(c, "") for c, k in heads.items()}
        if not any(r.values()):
            continue                                   # only a serial number, or nothing
        nodes = [x.strip() for x in re.split(r"[;,]", r.pop("appnode")) if x.strip()]
        at = r.pop("env")
        r["domain"] = r["domain"] or domain
        lost = [COLUMNS[k][0] for k in (*MUST, "domain") if not r[k]]
        r |= {"line": line, "appnodes": nodes, "problem": ""}
        if at and re.sub(r"[^a-z]", "", at.lower()) != re.sub(r"[^a-z]", "", env.lower()):
            r["problem"] = f"For {at[:40]}, not {env}"
        elif lost:
            r["problem"] = "Missing: " + ", ".join(lost)
        elif any(len(x) > 100 for x in (r["name"], r["appspace"], r["domain"], r["version"], *nodes)) or len(r["team"]) > 60 or len(r["assigned"]) > 60:
            r["problem"] = "A value is too long"
        elif app_key(r) in by_key:
            first = by_key[app_key(r)]
            first["appnodes"] += [x for x in nodes if x not in first["appnodes"]]
            for k in ("team", "version", "assigned"):
                first[k] = first[k] or r[k]
            continue
        else:
            by_key[app_key(r)] = r
        out.append(r)
    need(out, "There are no apps below the headings.")
    return out


def add_testing(app, store, records, who):
    def here(kind, env):
        if kind == "apps":
            return apps_of(env)
        return [{**ADDED[kind](), **x} for x in records.all(kind, env)] if kind in ADDED else records.all(kind, env)

    def apps_of(env):
        """The apps to test: those on the Apps tab, and those imported here from Excel.

        An imported app stays out of the server upgrade and the app moves. If the same app is on the
        Apps tab as well, it is shown once, and its place in the moves says which version it runs on.
        An app of the Apps tab that has tests is found by its id, or else by its domain, AppSpace and name.
        """
        real = [a for a in store.all("apps") if a["env"] == env]
        out, shown = [], set()
        for a in records.all("testapps", env):
            same = [x for x in real if app_key(x) == app_key(a)]
            now_ = next((x for x in same if x["id"] == a["id"]), None) or next((x for x in same if x["version"] == a["version"]), None) \
                or (same[-1] if same else None)
            shown.add(now_ and now_["id"])
            if a.get("listed"):
                out.append({**a, "state": None, **(now_ or {}), "id": a["id"]})
            else:
                out.append({**a, "imported": True, "state": now_ and now_["state"]})
        return [a for a in real if a["id"] not in shown] + out

    def remember(env, ids):
        """Keep a copy of an app of the Apps tab beside its tests, so that they still make sense on another computer."""
        have = {a["id"] for a in records.all("testapps", env)}
        records.save_all("testapps", [
            {**{k: a[k] for k in ("id", "env", "domain", "appspace", "name", "version", "team")}, "appnodes": a.get("appnodes") or [], "listed": True}
            for a in store.all("apps") if a["env"] == env and a["id"] in ids and a["id"] not in have])

    def app_of(env, id_):
        return next((a for a in apps_of(env) if a["id"] == id_), None)

    def known(env):
        need(env in TEST_ENVS, "Testing is recorded in DEV, QA and Pre-prod.")

    def own(kind, env, id_, what):
        x = records.get(kind, id_)
        need(x and x["env"] == env, f"That {what} no longer exists.")
        return {**ADDED[kind](), **x} if kind in ADDED else x

    def scope(cycle, apps):
        return [a for a in apps if not cycle["teams"] or a["team"] in cycle["teams"]]

    def judge(cycle, d):
        """Is this round of testing done? Every rule with its answer. People add their own rules under exit."""
        settings = store.settings()
        want = settings["source_version" if cycle["kind"] == "Baseline on the old version" else "target_version"]
        apps = scope(cycle, d["apps"])
        ids = {a["id"] for a in apps}
        runs = [r for r in d["testruns"] if r["cycle_id"] == cycle["id"]]
        last = {r["case_id"]: r["logs"][-1] if r["logs"] else None for r in runs}
        good = lambda x: bool(x) and x["result"] == "Passed" and x["version"] == want  # noqa: E731
        bare = [a["name"] for a in apps if not any(r["app_id"] == a["id"] for r in runs)]
        open_ = sum(not x or x["result"] == "Incomplete" for x in last.values())
        passed = sum(good(x) for x in last.values())
        rate = 100 * passed / len(runs) if runs else 0
        bugs = [x["number"] for x in d["defects"] if x["app_id"] in ids and OPEN_BAD(x)]
        due = [q for q in d["requirements"] if q["priority"] in ("Critical", "High") and (not q["app_id"] or q["app_id"] in ids)]
        proof = {q["id"]: [last.get(c["id"]) for c in d["cases"] if q["id"] in c["requirement_ids"] and c["app_id"] in ids] for q in due}
        weak = [q["number"] for q in due if not proof[q["id"]] or not all(map(good, proof[q["id"]]))]
        few = lambda x: ", ".join(x[:6]) + (f" and {len(x) - 6} more" if len(x) > 6 else "")  # noqa: E731
        rules = [("Every app in scope has a test", bool(apps) and not bare, f"Without a test: {few(bare)}" if bare else f"{len(apps)} apps"),
                 ("Every test has a result", bool(runs) and not open_, f"{len(runs) - open_} of {len(runs)}"),
                 (f"At least {cycle['pass_rate']}% passed on {want}", bool(runs) and rate >= cycle["pass_rate"], f"{passed} of {len(runs)}"),
                 ("No critical or high defect is open", not bugs, f"Open: {few(bugs)}" if bugs else "None open")]
        if due:
            rules.append(("Every critical or high requirement is proved", not weak, f"Not proved yet: {few(weak)}" if weak else f"{len(due)} proved"))
        return [{"text": t, "ok": ok, "note": n} for t, ok, n in rules] + [
            {"text": p["text"], "ok": p["done"], "note": "Ticked by hand" if p["done"] else "Not ticked"} for p in cycle["exit"]]

    def gather(env):
        d = {k: here(k, env) for k in ("apps", "requirements", "cases", "cycles", "testruns", "defects")}
        d["evidence"] = [f for f in here("files", env) if f.get("app_id")]
        for c in d["cycles"]:
            c["rules"] = judge(c, d)
        return d

    def warnings_for(wave):
        """Before apps move here: how did they test on the new version, in the environment before this one?"""
        order = [*TEST_ENVS, "Prod"]
        n = order.index(wave["env"])
        if not n:
            return []
        env, target, out = order[n - 1], store.settings()["target_version"], []
        spot = lambda a: (a["appspace"].lower(), a["name"].lower())  # noqa: E731
        names = {spot(a): a["name"] for a in store.all("apps") if a["id"] in wave["app_ids"]}
        mine = {a["id"]: a["name"] for a in apps_of(env) if spot(a) in names}
        newest = {}
        for e, r in sorted(((e, r) for r in here("testruns", env) if r["app_id"] in mine for e in r["logs"] if e["version"] == target), key=lambda x: x[0]["at"]):
            newest.setdefault(r["app_id"], {})[r["case_id"]] = e["result"]
        bugs = {d["app_id"] for d in here("defects", env) if OPEN_BAD(d)}
        for text, pick_ in ((f"Not tested on {target} in {env}", lambda i: i not in newest),
                            (f"The newest test in {env} did not pass", lambda i: any(x != "Passed" for x in newest.get(i, {}).values())),
                            (f"Critical or high defects are open in {env}", lambda i: i in bugs)):
            hit = [name for i, name in mine.items() if pick_(i)]
            if hit:
                out.append(f"{text}: {', '.join(hit[:5])}{f' and {len(hit) - 5} more' if len(hit) > 5 else ''}.")
        return out

    def add_all(kind, prefix, env, recs):
        """Save new records with the next numbers of their kind in this environment."""
        if not recs:
            return []
        with records.lock:
            last = max((int(x["number"].split("-")[1]) for x in here(kind, env)), default=0)
            recs = [{"id": uuid.uuid4().hex[:12], **x, "env": env, "number": f"{prefix}-{last + n}"} for n, x in enumerate(recs, 1)]
            remember(env, {x["app_id"] for x in recs if x.get("app_id")})
            records.save_all(kind, recs)
        return recs

    def add(kind, prefix, env, rec):
        return add_all(kind, prefix, env, [rec])[0]

    def check(kind, env, rec, old=None):
        if rec.get("app_id"):
            need(app_of(env, rec["app_id"]), f"Choose an app in {env}.")
        elif kind != "requirements" and kind != "cycles":
            raise Blocked("Choose an app.")
        if kind == "requirements":
            need(rec["priority"] in LEVELS, "Unknown priority.")
        if kind == "cases":
            need(rec["type"] in TYPES and rec["priority"] in LEVELS, "Unknown type or priority.")
            ids = {r["id"] for r in here("requirements", env)}
            need(set(rec["requirement_ids"]) <= ids, "A linked requirement no longer exists.")
            need(not old or old["app_id"] == rec["app_id"] or not any(r["case_id"] == old["id"] for r in here("testruns", env)),
                 "This test case is already part of a cycle, so its app is fixed.")
        if kind == "cycles":
            need(rec["start"] <= rec["end"], "The end date is before the start date.")
            need(rec["kind"] in CYCLE_KINDS, "Unknown kind of test cycle.")
        if kind == "defects":
            need(rec["severity"] in LEVELS and rec["status"] in DEFECT_STATES, "Unknown severity or status.")

    def add_runs(env, cycle, cases, assigned=""):
        with records.lock:
            have = {r["case_id"] for r in here("testruns", env) if r["cycle_id"] == cycle["id"]}
            new = [c for c in cases if c["id"] not in have]
            add_all("testruns", "TR", env, [{"cycle_id": cycle["id"], "case_id": c["id"], "app_id": c["app_id"],
                                             "assigned": assigned or c["assigned"], "logs": []} for c in new])
        return len(new)

    def step_of(name, status, note=""):
        return {"at": now(), "by": name, "status": status, "note": note}

    async def body_of(request):
        """Read in pieces, so that a file that is too large is refused before it fills the memory."""
        data = bytearray()
        async for part in request.stream():
            data += part
            need(len(data) <= MAX_FILE, "This file is larger than 10 MB.")
        need(data, "This file is empty.")
        return bytes(data)

    @app.get("/api/testing/{env}")
    def everything(env: str):
        known(env)
        return gather(env)

    @app.get("/api/test-library")
    def library():
        return LIBRARY

    @app.get("/api/testing/{env}/cycles/{id_}/report")
    def report(env: str, id_: str):
        """A page to print or to save as PDF. It holds no scripts."""
        known(env)
        own("cycles", env, id_, "test cycle")
        d = gather(env)
        cycle = next(c for c in d["cycles"] if c["id"] == id_)
        return Response(build(env, cycle, d, scope(cycle, d["apps"]), store.settings()), media_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})

    @app.post("/api/testing/{env}/cycles/{id_}/sign-off")
    def sign_cycle(env: str, id_: str, body: SignIn, request: Request):
        """A decision about a round of testing, with the state it was based on. It is added, never changed."""
        name = who(request)
        known(env)
        need(body.decision in DECISIONS, "Choose a decision.")
        with records.lock:
            d = gather(env)
            c = next((x for x in d["cycles"] if x["id"] == id_), None)
            need(c, "That test cycle no longer exists.")
            need(not c["closed"], "This test cycle is closed. Reopen it first.")
            missed = [r["text"] for r in c.pop("rules") if not r["ok"]]
            need(body.decision == "Go" and not missed or body.note.strip(), "Write why, because this is not a plain Go." if body.decision != "Go"
                 else "Write why it is a Go, because not every rule is met.")
            c["signoffs"] = [*c["signoffs"], {"at": now(), "by": name, "decision": body.decision, "note": body.note.strip(), "missed": missed}]
            c["closed"] = True
            records.put("cycles", c)
        store.log(name, f"Signed off {c['number']} in {env}: {body.decision}")
        return {}

    @app.post("/api/testing/{env}/copy")
    def copy_tests(env: str, body: CopyIn, request: Request):
        """Bring the requirements and test cases of another environment here, for the apps that are in both."""
        name = who(request)
        known(env)
        known(body.source)
        need(body.source != env, "Choose another environment.")
        with records.lock:
            spot = lambda a: (a["appspace"].lower(), a["name"].lower())  # noqa: E731   the domain has another name in each environment
            mine = {spot(a): a["id"] for a in here("apps", env)}
            to = {a["id"]: mine[spot(a)] for a in here("apps", body.source) if spot(a) in mine}
            have = {(q["app_id"], q["title"]): q["id"] for q in here("requirements", env)}
            plain = lambda x, *drop: {k: v for k, v in x.items() if k not in ("id", "env", "number", *drop)}  # noqa: E731
            theirs = [q for q in here("requirements", body.source) if not q["app_id"] or q["app_id"] in to]
            at = lambda q: (q["app_id"] and to[q["app_id"]], q["title"])  # noqa: E731
            new = add_all("requirements", "RQ", env, [{**plain(q), "app_id": at(q)[0], "by": name, "at": now()} for q in theirs if at(q) not in have])
            have |= {(q["app_id"], q["title"]): q["id"] for q in new}
            link = {q["id"]: have[at(q)] for q in theirs}
            there = {(c["app_id"], c["name"]) for c in here("cases", env)}
            cases = [c for c in here("cases", body.source) if c["app_id"] in to and (to[c["app_id"]], c["name"]) not in there]
            add_all("cases", "TC", env, [{**plain(c), "app_id": to[c["app_id"]], "by": name, "at": now(),
                                          "requirement_ids": [link[i] for i in c["requirement_ids"] if i in link]} for c in cases])
        store.log(name, f"Copied {len(cases)} test cases and {len(new)} requirements from {body.source} to {env}")
        return {"cases": len(cases), "requirements": len(new)}

    @app.post("/api/testing/{env}/assign")
    def assign(env: str, body: AssignIn, request: Request):
        name = who(request)
        known(env)
        with records.lock:
            ids = set(body.run_ids)
            runs = [r for r in here("testruns", env) if r["id"] in ids]
            records.save_all("testruns", [{**r, "assigned": body.assigned.strip()} for r in runs])
        store.log(name, f"Gave {len(runs)} test runs in {env} to {body.assigned.strip() or 'nobody'}")
        return {"assigned": len(runs)}

    @app.post("/api/testing/{env}/standard")
    async def standard(env: str, request: Request):
        """Give each chosen app the chosen ready-made test cases that it does not have yet. Without a choice: the core set."""
        name = who(request)
        known(env)
        body = await request.json()
        n = await run_in_threadpool(add_standard, env, set(body.get("app_ids", [])), None, body.get("tests"))
        store.log(name, f"Added {n} ready-made test cases in {env}")
        return {"added": n}

    def add_standard(env, ids, assigned=None, tests=None):
        want = set(CORE if tests is None else tests)
        with records.lock:
            have = {(c["app_id"], c["name"]) for c in here("cases", env)}
            new = [{**{k: v for k, v in t.items() if k not in ("group", "core")}, "app_id": a["id"],
                    "assigned": (assigned or {}).get(a["id"], ""), "requirement_ids": []}
                   for a in here("apps", env) if a["id"] in ids
                   for t in LIBRARY if t["name"] in want and (a["id"], t["name"]) not in have]
            return len(add_all("cases", "TC", env, new))

    @app.get("/api/test-apps-template")
    def template():
        return FileResponse(Path(__file__).resolve().parents[2] / "test-apps-template.xlsx", filename="test-apps-template.xlsx",
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.get("/api/test-cases-template")
    def cases_template():
        return FileResponse(Path(__file__).resolve().parents[2] / "test-cases-template.xlsx", filename="test-cases-template.xlsx",
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.post("/api/testing/{env}/import-cases")
    async def import_cases(env: str, request: Request, save: bool = False):
        """Without save, only says what the file would do."""
        name = who(request)
        known(env)
        data = await body_of(request)
        return await run_in_threadpool(bring_cases, name, env, data, save)

    def bring_cases(name, env, data, save):
        rows = read_cases(data)
        with records.lock:
            by_name = {}
            for a in apps_of(env):
                by_name.setdefault(a["name"].lower(), []).append(a)
            have = {(c["app_id"], c["name"].lower()) for c in here("cases", env)}
            wants = {q["number"].lower(): q["id"] for q in here("requirements", env)}
            count, new = {"new": 0, "same": 0, "skipped": 0}, []
            for r in rows:
                a = [x for x in by_name.get(r["app"].lower(), []) if r["appspace"].lower() in ("", x["appspace"].lower())]
                kind, level = ((next((w for w in words if w.lower() == r[k].lower()), None) if r[k] else plain)
                               for k, words, plain in (("type", TYPES, "Functional"), ("priority", LEVELS, "Medium")))
                links = [x.strip() for x in re.split(r"[;,]", r.pop("needs")) if x.strip()]
                lost = [CASE_COLUMNS[k][0] for k in ("app", "name") if not r[k]]
                r["problem"] = (
                    "Missing: " + ", ".join(lost) if lost
                    else f"{r['app'][:60]} is not in Test design here" if not a
                    else "This app is in more than one AppSpace. Fill in AppSpace Name" if len(a) > 1
                    else "It has no steps" if not r["steps"]
                    else f"Step {next(n for n, s in enumerate(r['steps'], 1) if not s['do'])} does not say what to do" if not all(s["do"] for s in r["steps"])
                    else f"Type is one of {', '.join(TYPES)}" if not kind
                    else f"Priority is one of {', '.join(LEVELS)}" if not level
                    else f"There is no requirement {', '.join(x[:20] for x in links if x.lower() not in wants)}" if any(x.lower() not in wants for x in links)
                    else "")
                if not r["problem"]:
                    rec = {"app_id": a[0]["id"], "type": kind, "priority": level, "requirement_ids": list(dict.fromkeys(wants[x.lower()] for x in links)),
                           **{k: r[k] for k in ("name", "description", "precondition", "data", "assigned", "steps")}}
                    try:
                        rec = CaseIn(**rec).model_dump(mode="json")
                    except ValueError:
                        r["problem"] = "A value is too long, or there are more than 60 steps"
                r["status"] = "skipped" if r["problem"] else "same" if (a[0]["id"], r["name"].lower()) in have else "new"
                count[r["status"]] += 1
                if r["status"] == "new":
                    have.add((a[0]["id"], r["name"].lower()))
                    new.append({**rec, "by": name, "at": now()})
            if save:
                add_all("cases", "TC", env, new)
        if save:
            store.log(name, f"Imported {len(new)} test cases from Excel in {env}")
        return {"rows": [{k: r[k] for k in ("line", "app", "name", "status", "problem")} | {"steps": len(r["steps"])} for r in rows], "count": count}

    @app.get("/api/testing-summary")
    def summary():
        """A few numbers per environment for the page about the whole upgrade."""
        target, out = store.settings()["target_version"], {}
        for env in TEST_ENVS:
            newest = {}
            for e, r in sorted(((e, r) for r in here("testruns", env) for e in r["logs"] if e["version"] == target), key=lambda x: x[0]["at"]):
                newest[r["case_id"]] = e["result"]
            signs = sorted((s for c in here("cycles", env) for s in c["signoffs"]), key=lambda s: s["at"])
            out[env] = {"tests": len(here("cases", env)), "passed": sum(x == "Passed" for x in newest.values()),
                        "failed": sum(x in ("Failed", "Blocked") for x in newest.values()),
                        "defects": sum(d["status"] != "Closed" for d in here("defects", env)),
                        "decision": signs[-1]["decision"] if signs else None}
        return out

    @app.post("/api/testing/{env}/import")
    async def import_excel(env: str, request: Request, domain: str = "", save: bool = False, standard: bool = False):
        """Without save, only says what the file would do."""
        name = who(request)
        known(env)
        data = await body_of(request)
        return await run_in_threadpool(bring, name, env, data, domain.strip(), save, standard)

    def bring(name, env, data, domain, save, standard):
        rows = read_apps(data, env, domain)
        with records.lock:
            there = {app_key(a): a for a in apps_of(env)}
            count = {"new": 0, "same": 0, "changed": 0, "skipped": 0}
            ids, people, changed = set(), {}, []
            for r in rows:
                old = there.get(app_key(r))
                own_ = old and old.get("imported")
                # An empty cell never clears what is known. An app of the Apps tab is never changed from here.
                rec = {k: r[k] or (old or {}).get(k) or empty for k, empty in (("version", ""), ("team", "Unassigned"), ("appnodes", []))}
                r["status"] = ("skipped" if r["problem"] else "new" if not old
                               else "changed" if own_ and any(old[k] != v for k, v in rec.items()) else "same")
                count[r["status"]] += 1
                if not save or r["problem"]:
                    continue
                if not old:
                    old = {"id": uuid.uuid4().hex[:12], **rec, **{k: r[k] for k in ("name", "appspace", "domain")}, "env": env, "by": name, "at": now()}
                    changed.append(old)
                elif r["status"] == "changed":
                    changed.append({**{k: v for k, v in old.items() if k not in ("imported", "state")}, **rec})
                ids.add(old["id"])
                people[old["id"]] = r["assigned"]
            records.save_all("testapps", changed)
            tests = add_standard(env, ids, people) if save and standard else 0
        if save:
            store.log(name, f"Imported apps from Excel into Test design in {env}: {count['new']} new, {count['changed']} changed, {tests} test cases")
        return {"rows": rows, "count": count, "tests": tests}

    @app.delete("/api/testing/{env}/apps/{id_}")
    def drop_app(env: str, id_: str, request: Request):
        """Undo the import of one app, as long as nobody has recorded anything about it."""
        name = who(request)
        known(env)
        a = own("testapps", env, id_, "imported app")
        need(not a.get("listed"), "This app is on the Apps tab.")
        with records.lock:
            runs = [r for r in here("testruns", env) if r["app_id"] == id_]
            need(not any(r["logs"] for r in runs), f"{a['name']} has results, so it is kept.")
            need(not any(f.get("app_id") == id_ for f in here("files", env)), f"{a['name']} has evidence files. Remove them first.")
            need(not any(d["app_id"] == id_ for d in here("defects", env)), f"{a['name']} has defects, so it is kept.")
            need(not any(q["app_id"] == id_ for q in here("requirements", env)), f"{a['name']} has requirements. Remove them first.")
            for r in runs:
                records.delete("testruns", r["id"])
            for c in here("cases", env):
                if c["app_id"] == id_:
                    records.delete("cases", c["id"])
            records.delete("testapps", id_)
        store.log(name, f"Removed the imported app {a['name']} from testing in {env}")
        return {}

    @app.post("/api/testing/{env}/runs")
    def plan_runs(env: str, body: RunsIn, request: Request):
        name = who(request)
        known(env)
        cycle = own("cycles", env, body.cycle_id, "test cycle")
        need(not cycle["closed"], f"{cycle['name']} is closed.")
        n = add_runs(env, cycle, [own("cases", env, i, "test case") for i in dict.fromkeys(body.case_ids)], body.assigned)
        store.log(name, f"Added {n} test runs to {cycle['name']} in {env}")
        return {"added": n}

    @app.delete("/api/testing/{env}/runs/{id_}")
    def drop_run(env: str, id_: str, request: Request):
        name = who(request)
        known(env)
        r = own("testruns", env, id_, "test run")
        need(not r["logs"], "This test run has results, so it is kept.")
        records.delete("testruns", id_)
        store.log(name, f"Removed test run {r['number']} in {env}")
        return {}

    @app.post("/api/testing/{env}/results")
    def record(env: str, body: ResultIn, request: Request):
        name = who(request)
        known(env)
        need(body.result in RESULTS, "Choose a result.")
        need(body.result not in ("Failed", "Blocked") or body.actual.strip(), "Write what happened, so that others can follow it up.")
        need(all(s.result in ("", *RESULTS) for s in body.steps), "Unknown step result.")
        need(len(body.run_ids) == 1 or not (body.steps or body.defect or body.file_ids or body.close_defects), "Record these one test at a time.")
        need(body.result == "Passed" or not body.close_defects, "Only a passed test closes a defect.")
        settings = store.settings()
        with records.lock:
            fixed = [own("defects", env, i, "defect") for i in body.close_defects]
            need(all(d.get("run_id") == body.run_ids[0] for d in fixed), "This defect belongs to another test run.")
            files = [own("files", env, i, "file") for i in body.file_ids]
            every, cycles, cases, apps = ({x["id"]: x for x in here(k, env)} for k in ("testruns", "cycles", "cases", "apps"))
            need(all(i in every for i in body.run_ids), "That test run no longer exists.")
            runs = [every[i] for i in dict.fromkeys(body.run_ids)]
            need(not any(cycles[r["cycle_id"]]["closed"] for r in runs), "This test cycle is closed. Reopen it first.")
            for r in runs:
                case, a = cases[r["case_id"]], apps[r["app_id"]]
                if body.steps:
                    need(len(body.steps) == len(case["steps"]), "The steps of this test case were changed. Open it again.")
                moved = a["state"] == "moved"
                version = settings["target_version" if moved else "source_version"]
                if a["state"] is None:         # the tool does not move this app, so the tester says what it ran on
                    version = body.version
                    need(version in (settings["source_version"], settings["target_version"]), "Choose the BusinessWorks version that the app ran on.")
                    moved = version == settings["target_version"]
                entry = {"id": uuid.uuid4().hex[:12], "at": now(), "by": name, "result": body.result, "actual": body.actual.strip(),
                         "link": body.link.strip(), "files": [{k: f[k] for k in ("id", "name", "size")} for f in files],
                         # The words of the test as they were, because a test case can be edited later.
                         "case": case["name"],
                         "steps": [{**s, **(body.steps[i].model_dump() if body.steps else {"result": "", "actual": ""})}
                                   for i, s in enumerate(case["steps"])],
                         "side": "new" if moved else "old",
                         "version": version, "defect": None}
                if body.defect:
                    rec = {**body.defect.model_dump(), "detail": body.actual.strip(), "status": "New", "app_id": a["id"],
                           "assigned": "", "run_id": r["id"], "by": name, "at": now(), "history": [step_of(name, "New")]}
                    check("defects", env, rec)
                    entry["defect"] = add("defects", "DF", env, rec)["number"]
                r["logs"] = [*r["logs"], entry]
            records.save_all("testruns", runs)
            records.save_all("defects", [{**d, "status": "Closed", "history": [*d["history"], step_of(name, "Closed", f"{runs[0]['number']} passed")]}
                                         for d in fixed if d["status"] != "Closed"])
        store.log(name, f"Recorded {body.result} for {len(runs)} test{'' if len(runs) == 1 else 's'} in {env}")
        return {"recorded": len(runs)}

    @app.post("/api/testing/{env}/files")
    async def upload(env: str, name: str, request: Request, app_id: str = "", note: str = ""):
        """With an app, the file is evidence of that app. Without one, it waits for the result that names it."""
        person = who(request)
        known(env)
        return await run_in_threadpool(keep_file, person, env, name, await body_of(request), app_id, note)

    def keep_file(person, env, name, data, app_id, note):
        a = app_of(env, app_id) if app_id else None
        need(a or not app_id, "That app no longer exists.")
        clean = "".join(ch for ch in name.replace("\\", "/").rsplit("/", 1)[-1] if ch.isprintable())[:120] or "file"
        rec = {"id": uuid.uuid4().hex[:12], "env": env, "name": clean, "size": len(data), "by": person, "at": now()}
        if a:
            rec |= {"app_id": app_id, "note": note.strip()[:300]}
        with records.lock:
            remember(env, {app_id})
            records.write_file(rec["id"], data)
            records.put("files", rec)
        if a:
            store.log(person, f"Added evidence {clean} for {a['name']} in {env}")
        return {k: rec[k] for k in ("id", "name", "size")}

    @app.get("/api/testing/{env}/files/{id_}")
    def download(env: str, id_: str, view: bool = False):
        known(env)
        f = own("files", env, id_, "file")
        data = records.read_file(id_)
        need(data is not None, "The contents of this file are no longer there.")
        kind = VIEW.get(Path(f["name"]).suffix.lower()) if view else None
        return Response(data, media_type=kind or "application/octet-stream", headers={
            "Content-Disposition": f"{'inline' if kind else 'attachment'}; filename*=utf-8''{quote(f['name'])}",
            "X-Content-Type-Options": "nosniff"})

    @app.delete("/api/testing/{env}/files/{id_}")
    def drop_file(env: str, id_: str, request: Request):
        """Only evidence that was added to an app by itself. A file of a result stays with the result."""
        name = who(request)
        known(env)
        f = own("files", env, id_, "file")
        need(f.get("app_id"), "This file belongs to a test result, so it is kept.")
        with records.lock:
            records.delete("files", id_)
            records.drop_file(id_)
        store.log(name, f"Removed evidence {f['name']} in {env}")
        return {}

    @app.get("/api/testing/{env}/ledger.csv")
    def ledger(env: str):
        known(env)
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["time (UTC)", "tester", "environment", "domain", "appspace", "application", "app version", "team",
                    "businessworks", "cycle", "test run", "test case", "test", "result", "what happened", "defect", "link", "files"])
        cycles, cases, apps = ({x["id"]: x for x in here(k, env)} for k in ("cycles", "cases", "apps"))
        rows = [(e, r) for r in here("testruns", env) for e in r["logs"]]
        # A leading = + - @ would make a spreadsheet run the text as a formula.
        safe = lambda v: "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v  # noqa: E731
        for e, r in sorted(rows, key=lambda x: x[0]["at"]):
            a = apps[r["app_id"]]
            w.writerow([safe(str(v)) for v in (
                e["at"][:19].replace("T", " "), e["by"], env, a["domain"], a["appspace"], a["name"], a["version"], a["team"], e["version"],
                cycles[r["cycle_id"]]["name"], r["number"], cases[r["case_id"]]["number"], e["case"], e["result"], e["actual"],
                e["defect"] or "", e["link"], "; ".join(f["name"] for f in e["files"]))])
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{env.lower()}-test-ledger.csv"'})

    # The four kinds of record that people write and edit themselves.
    def routes(kind, model, prefix):
        what = {"requirements": "requirement", "cases": "test case", "cycles": "test cycle", "defects": "defect"}[kind]

        def create(env: str, body: model, request: Request):
            name = who(request)
            known(env)
            rec = body.model_dump(mode="json")
            check(kind, env, rec)
            fill, said = rec.pop("fill", False), rec.pop("comment", "")
            own_ = {"signoffs": []} if kind == "cycles" else {"history": [step_of(name, rec["status"], said)]} if kind == "defects" else {}
            with records.lock:
                x = add(kind, prefix, env, {**rec, **own_, "by": name, "at": now()})
                if fill:
                    ids = {a["id"] for a in scope(x, here("apps", env))}
                    add_runs(env, x, [c for c in here("cases", env) if c["app_id"] in ids])
            store.log(name, f"Added {what} {x['number']} in {env}")
            return x

        def edit(env: str, id_: str, body: model, request: Request):
            name = who(request)
            known(env)
            rec = body.model_dump(mode="json")
            with records.lock:
                old = own(kind, env, id_, what)
                check(kind, env, rec, old)
                rec.pop("fill", None)
                said = rec.pop("comment", "").strip()
                if kind == "defects":
                    moved = [f"Now with {rec['assigned'] or 'nobody'}."] if rec["assigned"] != old["assigned"] else []
                    if moved or said or rec["status"] != old["status"]:
                        rec["history"] = [*old["history"], step_of(name, rec["status"], " ".join([*moved, said]).strip())]
                x = records.put(kind, {**old, **rec})
            store.log(name, f"Changed {what} {old['number']} in {env}" + (f": {rec['status']}" if kind == "defects" else ""))
            return x

        def drop(env: str, id_: str, request: Request):
            name = who(request)
            known(env)
            with records.lock:
                x = remove(env, id_)
            store.log(name, f"Removed {what} {x['number']} in {env}")
            return {}

        def remove(env, id_):
            x = own(kind, env, id_, what)
            runs = here("testruns", env)
            mine = [r for r in runs if r.get({"cases": "case_id", "cycles": "cycle_id"}.get(kind, "")) == id_]
            need(not any(r["logs"] for r in mine), f"This {what} has results, so it is kept.")
            need(kind != "cycles" or not x["signoffs"], "This test cycle is signed off, so it is kept.")
            need(kind != "defects" or not x.get("run_id"), "This defect belongs to a test result. Close it instead.")
            for r in mine:
                records.delete("testruns", r["id"])
            if kind == "requirements":
                for c in here("cases", env):
                    if id_ in c["requirement_ids"]:
                        records.patch("cases", c["id"], requirement_ids=[i for i in c["requirement_ids"] if i != id_])
            records.delete(kind, id_)
            return x

        app.post(f"/api/testing/{{env}}/{kind}")(create)
        app.put(f"/api/testing/{{env}}/{kind}/{{id_}}")(edit)
        app.delete(f"/api/testing/{{env}}/{kind}/{{id_}}")(drop)

    for kind, (model, prefix) in KINDS.items():
        routes(kind, model, prefix)

    def remember_all():
        """Before the records move to another place: copy the apps that they are about."""
        for env in TEST_ENVS:
            remember(env, {x["app_id"] for k in ("cases", "requirements", "defects", "files") for x in here(k, env) if x.get("app_id")})

    return remember_all, warnings_for
