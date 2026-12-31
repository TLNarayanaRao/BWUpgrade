import csv
import io

import pytest

T = "/api/testing/DEV"
CASE = {"name": "Order flow", "steps": [{"do": "Send", "expect": "OK"}, {"do": "Look", "expect": "Same"}]}


@pytest.fixture
def ledger(tool):
    """One app with one test case in one open cycle."""
    a = tool.find("apps", env="DEV")
    case = tool.http.post(f"{T}/cases", json={**CASE, "app_id": a["id"]}).json()
    cycle = tool.http.post(f"{T}/cycles", json={"name": "Round 1", "start": "2027-01-04", "end": "2027-01-08", "fill": True}).json()
    run = tool.http.get(T).json()["testruns"][0]
    return tool, a, case, cycle, run


def record(tool, run, **kw):
    return tool.http.post(f"{T}/results", json={"run_ids": [run["id"]], "result": "Passed", **kw})


def test_results_are_added_and_never_changed(ledger):
    tool, a, case, cycle, run = ledger
    assert (case["number"], cycle["number"], run["number"]) == ("TC-1", "CY-1", "TR-1")
    assert record(tool, run, result="Failed").status_code == 409, "a failure needs a note"
    r = record(tool, run, result="Failed", actual="Timeout", steps=[{"result": "Passed"}, {"result": "Failed", "actual": "late"}],
               defect={"title": "Slow", "severity": "High"})
    assert r.status_code == 200
    tool.http.put(f"{T}/cases/{case['id']}", json={**CASE, "name": "Renamed", "app_id": a["id"], "steps": CASE["steps"][:1]})
    tool.store.patch("apps", a["id"], state="moved")
    assert record(tool, run).status_code == 200
    now = tool.http.get(T).json()
    one, two = now["testruns"][0]["logs"]
    assert (one["result"], one["case"], one["version"], one["defect"], one["by"]) == ("Failed", "Order flow", "6.10.0", "DF-1", "Tester")
    assert one["steps"][1] == {"do": "Look", "expect": "Same", "result": "Failed", "actual": "late"}
    assert (two["result"], two["case"], two["version"]) == ("Passed", "Renamed", "6.13.0")
    d = now["defects"][0]
    assert (d["title"], d["detail"], d["status"], d["run_id"]) == ("Slow", "Timeout", "New", run["id"])
    for path in (f"cases/{case['id']}", f"cycles/{cycle['id']}", f"runs/{run['id']}", f"defects/{d['id']}"):
        assert tool.http.delete(f"{T}/{path}").status_code == 409, path


def test_closed_cycle_takes_no_results(ledger):
    tool, _, _, cycle, run = ledger
    body = {k: cycle[k] for k in ("name", "start", "end")}
    tool.http.put(f"{T}/cycles/{cycle['id']}", json={**body, "closed": True})
    assert record(tool, run).status_code == 409
    tool.http.put(f"{T}/cycles/{cycle['id']}", json=body)
    assert record(tool, run).status_code == 200


def test_standard_tests_and_batch_results(tool):
    apps = [a["id"] for a in tool.store.all("apps") if a["env"] == "DEV"]
    add = lambda: tool.http.post(f"{T}/standard", json={"app_ids": apps}).json()["added"]  # noqa: E731
    assert add() == 4 * len(apps) and add() == 0
    tool.http.post(f"{T}/cycles", json={"name": "All", "start": "2027-01-04", "end": "2027-01-04", "fill": True})
    ids = [r["id"] for r in tool.http.get(T).json()["testruns"]]
    assert tool.http.post(f"{T}/results", json={"run_ids": ids, "result": "Passed"}).json()["recorded"] == 4 * len(apps)
    assert not tool.http.get("/api/testing/QA").json()["cases"], "each environment has its own tests"


def test_requirements_link_to_cases(ledger):
    tool, a, case, *_ = ledger
    r = tool.http.post(f"{T}/requirements", json={"title": "Orders arrive"}).json()
    put = lambda ids: tool.http.put(f"{T}/cases/{case['id']}", json={**CASE, "app_id": a["id"], "requirement_ids": ids})  # noqa: E731
    assert put(["nope"]).status_code == 409 and put([r["id"]]).status_code == 200
    assert tool.http.delete(f"{T}/requirements/{r['id']}").status_code == 200
    assert tool.http.get(T).json()["cases"][0]["requirement_ids"] == []


def test_evidence_and_export(ledger):
    tool, a, _, _, run = ledger
    f = tool.http.post(f"{T}/files", params={"name": "..\\..\\shot.png"}, content=b"png").json()
    assert f["name"] == "shot.png"
    assert record(tool, run, result="Blocked", actual="=cmd()", file_ids=[f["id"]]).status_code == 200
    got = tool.http.get(f"{T}/files/{f['id']}")
    assert got.content == b"png" and got.headers["content-disposition"].startswith("attachment")
    assert tool.http.get(f"/api/testing/QA/files/{f['id']}").status_code == 409
    assert tool.http.post(f"{T}/files", params={"name": "big"}, content=b"x" * 10_000_001).status_code == 409
    row = next(csv.DictReader(io.StringIO(tool.http.get(f"{T}/ledger.csv").text.lstrip("\ufeff"))))
    assert (row["application"], row["domain"], row["result"], row["what happened"], row["files"]) == (
        a["name"], a["domain"], "Blocked", "'=cmd()", "shot.png")


def test_refusals(ledger):
    tool, a, _, cycle, run = ledger
    assert tool.http.get("/api/testing/Prod").status_code == 409
    qa = tool.find("apps", env="QA")
    assert tool.http.post(f"{T}/cases", json={**CASE, "app_id": qa["id"]}).status_code == 409
    assert tool.http.post(f"{T}/cycles", json={"name": "x", "start": "2027-01-04", "end": "2027-01-03"}).status_code == 409
    assert tool.http.post(f"{T}/results", json={"run_ids": [run["id"]], "result": "Fine"}).status_code == 409
    assert tool.http.post(f"{T}/results", json={"run_ids": [run["id"]], "result": "Passed"}, headers={"x-person": ""}).status_code == 409


# Excel import ----------------------------------------------------------
HEAD = ["S.No", "Application Name", "AppNode name", "Appspace_name", "Delivery Team", "DOMAIN"]


def book(*rows, merge=(), title=None):
    openpyxl = pytest.importorskip("openpyxl")
    w = openpyxl.Workbook()
    s = w.active
    for r in rows:
        s.append(r)
    for m in merge:
        s.merge_cells(m)
    out = io.BytesIO()
    w.save(out)
    return out.getvalue()


def load(tool, data, env="DEV", **q):
    return tool.http.post(f"/api/testing/{env}/import", params=q, content=data)


def test_excel_import_previews_then_adds_apps_and_tests(tool):
    listed = tool.find("apps", env="DEV")
    before = len(tool.store.all("apps"))
    data = book(["Apps to test"], [], HEAD,
                [1, "pay.gateway", "n1", "PaySpace", "Pay", "Bank-DEV"],
                [2, "pay.gateway", "n2; n3", "PaySpace", None, "Bank-DEV"],        # the same app on more AppNodes
                [3, listed["name"], None, listed["appspace"], "Other", listed["domain"]],
                [4, "pay.refund", None, None, "Pay", "Bank-DEV"], [5])
    r = load(tool, data).json()
    assert r["count"] == {"new": 1, "same": 1, "changed": 0, "skipped": 1}
    assert r["rows"][2]["line"] == 7 and r["rows"][2]["problem"] == "Missing: AppSpace Name"
    assert not tool.records.all("testapps"), "a preview changes nothing"
    assert load(tool, data, save=True, standard=True).json()["tests"] == 8
    a = next(x for x in tool.http.get(T).json()["apps"] if x["name"] == "pay.gateway")
    assert (a["appnodes"], a["team"], a["state"]) == (["n1", "n2", "n3"], "Pay", None)
    assert len(tool.store.all("apps")) == before, "the app moves are not touched"
    assert tool.store.get("apps", listed["id"])["team"] == listed["team"]
    again = load(tool, data, save=True, standard=True).json()
    assert (again["count"]["same"], again["tests"]) == (2, 0)
    assert load(tool, book(HEAD, [1, "pay.gateway", None, "PaySpace", "Cards", "Bank-DEV"]), save=True).json()["count"]["changed"] == 1
    assert tool.records.get("testapps", a["id"])["appnodes"] == ["n1", "n2", "n3"], "an empty cell clears nothing"


def test_imported_app_needs_its_version_until_it_is_listed(tool):
    load(tool, book(HEAD, [1, "pay.gateway", None, "PaySpace", "Pay", "Bank-DEV"]), save=True, standard=True)
    a = tool.records.all("testapps")[0]
    tool.http.post(f"{T}/cycles", json={"name": "R", "start": "2027-01-04", "end": "2027-01-08", "fill": True})
    run = tool.http.get(T).json()["testruns"][0]
    assert record(tool, run).status_code == 409
    assert record(tool, run, version="6.13.0").status_code == 200
    assert tool.http.get(T).json()["testruns"][0]["logs"][0]["version"] == "6.13.0"
    assert tool.http.delete(f"{T}/apps/{a['id']}").status_code == 409, "it has a result"
    assert "pay.gateway" in tool.http.get(f"{T}/ledger.csv").text
    real = tool.find("apps", env="DEV")
    tool.store.put("apps", {**real, "id": "same", "name": "pay.gateway", "appspace": "PaySpace", "domain": "Bank-DEV", "state": "moved"})
    same = [x for x in tool.http.get(T).json()["apps"] if x["name"] == "pay.gateway"]
    assert [(x["id"], x["state"]) for x in same] == [(a["id"], "moved")]
    assert record(tool, run).status_code == 200


def test_excel_merged_cells_other_environments_and_removal(tool):
    data = book([*HEAD, "Env"], [1, "a.one", None, "S", "Pay", "D", "DEV"], [2, "a.two", None, None, None, "D", "dev"],
                [3, "a.three", None, "S", "Pay", "D", "QA"], merge=("D2:D3", "E2:E3"))
    r = load(tool, data, save=True, standard=True).json()
    assert [(x["name"], x["appspace"], x["team"], x["status"]) for x in r["rows"]] == [
        ("a.one", "S", "Pay", "new"), ("a.two", "S", "Pay", "new"), ("a.three", "S", "Pay", "skipped")]
    a = tool.records.all("testapps")[0]
    assert tool.http.delete(f"{T}/apps/{a['id']}").status_code == 200
    assert not [c for c in tool.http.get(T).json()["cases"] if c["app_id"] == a["id"]]


@pytest.mark.parametrize("data, words", [
    (b"\xd0\xcf\x11\xe0 old", "old .xls"), (b"not a workbook", "could not be read"), (b"", "empty")])
def test_excel_files_that_are_refused(tool, data, words):
    r = load(tool, data)
    assert r.status_code == 409 and words in r.json()["error"]


def test_excel_without_headings_names_the_missing_ones(tool):
    r = load(tool, book(["Application", "Domain"], ["x", "D"]))
    assert "Missing: AppSpace Name." in r.json()["error"]
    assert load(tool, book(HEAD, [1, "x", None, "S", "T", "D"]), env="Prod").status_code == 409


def test_template_has_five_columns_and_takes_the_chosen_domain(tool):
    data = tool.http.get("/api/test-apps-template").content
    r = load(tool, data).json()
    assert {x["problem"] for x in r["rows"]} == {"Missing: Domain"}
    r = load(tool, data, domain="Retail-DEV").json()
    assert r["count"]["new"] == 3 and r["rows"][1]["appnodes"] == ["CustomerSpace-node1", "CustomerSpace-node2"]
    assert {x["domain"] for x in r["rows"]} == {"Retail-DEV"} and r["rows"][1]["team"] == "Customer"


def test_evidence_of_an_app(ledger):
    tool, a, _, _, run = ledger
    up = lambda name, **q: tool.http.post(f"{T}/files", params={"name": name, **q}, content=b"%PDF")  # noqa: E731
    f = up("C:\\proof\\run 1.PDF", app_id=a["id"], note="After the upgrade").json()
    assert up("x.txt", app_id="gone").status_code == 409
    loose = up("shot.png").json()
    listed = tool.http.get(T).json()["evidence"]
    assert [(x["name"], x["app_id"], x["note"], x["by"]) for x in listed] == [("run 1.PDF", a["id"], "After the upgrade", "Tester")]
    r = tool.http.get(f"{T}/files/{f['id']}", params={"view": True})
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("inline")
    page = up("page.html", app_id=a["id"]).json()
    r = tool.http.get(f"{T}/files/{page['id']}", params={"view": True})
    assert r.headers["content-disposition"].startswith("attachment"), "a page could run code, so it is never shown"
    record(tool, run, file_ids=[loose["id"]])
    assert tool.http.delete(f"{T}/files/{loose['id']}").status_code == 409, "it belongs to a result"
    assert tool.http.delete(f"{T}/files/{f['id']}").status_code == 200
    assert tool.http.get(f"{T}/files/{f['id']}").status_code == 409


# Plans, sign-off, copies ------------------------------------------------
PLAN = {"name": "After the move", "start": "2027-01-04", "end": "2027-01-08"}


def rules(tool, env="DEV", n=0):
    return {r["text"]: r["ok"] for r in tool.http.get(f"/api/testing/{env}").json()["cycles"][n]["rules"]}


def test_ready_made_tests(tool):
    lib = tool.http.get("/api/test-library").json()
    assert len({t["name"] for t in lib}) == len(lib) and sum(t["core"] for t in lib) == 4
    a = tool.find("apps", env="DEV")
    names = [t["name"] for t in lib if not t["core"]]
    assert tool.http.post(f"{T}/standard", json={"app_ids": [a["id"]], "tests": names}).json()["added"] == len(names)
    c = tool.http.get(T).json()["cases"][0]
    assert c["priority"] == "Critical" and c["description"] and c["data"] and len(c["steps"]) == 4
    body = {k: c[k] for k in ("app_id", "name", "description", "precondition", "data", "type", "priority", "assigned", "steps", "requirement_ids")}
    assert tool.http.put(f"{T}/cases/{c['id']}", json=body).status_code == 200, "each one can be edited and saved"


def test_plan_for_one_team_with_rules_and_sign_off(tool):
    mine = [a for a in tool.store.all("apps") if a["env"] == "DEV" and a["team"] == "Merch"]
    tool.http.post(f"{T}/standard", json={"app_ids": [a["id"] for a in tool.store.all("apps") if a["env"] == "DEV"]})
    plan = {**PLAN, "teams": ["Merch"], "lead": "Asha", "risks": "Late data", "exit": [{"text": "Business agrees"}], "fill": True}
    c = tool.http.post(f"{T}/cycles", json=plan).json()
    runs = tool.http.get(T).json()["testruns"]
    assert len(runs) == 4 * len(mine)
    assert rules(tool) == {"Every app in scope has a test": True, "Every test has a result": False, "At least 100% passed on 6.13.0": False,
                           "No critical or high defect is open": True, "Business agrees": False}
    ids = [r["id"] for r in runs]
    tool.http.post(f"{T}/results", json={"run_ids": ids, "result": "Passed"})
    assert not rules(tool)["At least 100% passed on 6.13.0"], "a pass on the old version proves nothing about the new one"
    for a in mine:
        tool.store.patch("apps", a["id"], state="moved")
    tool.http.post(f"{T}/results", json={"run_ids": ids, "result": "Passed"})
    sign = lambda **kw: tool.http.post(f"{T}/cycles/{c['id']}/sign-off", json=kw)  # noqa: E731
    assert sign(decision="Go").status_code == 409, "the business has not agreed yet"
    assert sign(decision="Go", note="Agreed by phone").status_code == 200
    now = tool.http.get(T).json()["cycles"][0]
    assert now["closed"] and now["signoffs"][0]["missed"] == ["Business agrees"] and now["signoffs"][0]["by"] == "Tester"
    tool.http.put(f"{T}/cycles/{c['id']}", json={**plan, "exit": [{"text": "Business agrees", "done": True}]})
    now = tool.http.get(T).json()["cycles"][0]
    assert len(now["signoffs"]) == 1 and all(r["ok"] for r in now["rules"]), "a decision stays when the plan is edited"
    assert sign(decision="Go").status_code == 200
    assert tool.http.delete(f"{T}/cycles/{c['id']}").status_code == 409


def test_records_from_the_version_before_still_open(ledger):
    tool, _, case, cycle, run = ledger
    for kind, x, new in (("cycles", cycle, ("kind", "teams", "entry", "exit", "pass_rate", "signoffs", "lead")), ("cases", case, ("priority", "data"))):
        tool.records.put(kind, {k: v for k, v in tool.records.get(kind, x["id"]).items() if k not in new})
    assert record(tool, run, result="Failed", actual="x", defect={"title": "t"}).status_code == 200
    d = tool.records.all("defects", "DEV")[0]
    tool.records.put("defects", {k: v for k, v in d.items() if k != "history"})
    now = tool.http.get(T).json()
    assert now["cases"][0]["priority"] == "Medium" and now["cycles"][0]["rules"] and now["defects"][0]["history"] == []
    assert tool.http.get(f"{T}/cycles/{cycle['id']}/report").status_code == 200
    assert tool.http.post(f"{T}/cycles/{cycle['id']}/sign-off", json={"decision": "No go", "note": "x"}).status_code == 200


def test_defect_history_and_closing_after_a_retest(ledger):
    tool, a, _, _, run = ledger
    record(tool, run, result="Failed", actual="Timeout", defect={"title": "Slow", "severity": "High"})
    d = tool.http.get(T).json()["defects"][0]
    body = {k: d[k] for k in ("title", "detail", "severity", "app_id", "link")}
    tool.http.put(f"{T}/defects/{d['id']}", json={**body, "status": "Ready to retest", "assigned": "Ravi", "comment": "New pool size"})
    assert record(tool, run, result="Failed", actual="x", close_defects=[d["id"]]).status_code == 409
    assert record(tool, run, close_defects=[d["id"]]).status_code == 200
    d = tool.http.get(T).json()["defects"][0]
    assert [(h["status"], h["note"]) for h in d["history"]] == [
        ("New", ""), ("Ready to retest", "Now with Ravi. New pool size"), ("Closed", "TR-1 passed")]
    assert d["status"] == "Closed" and "comment" not in d


def test_copy_tests_to_the_next_environment(ledger):
    tool, a, case, *_ = ledger
    q = tool.http.post(f"{T}/requirements", json={"title": "Orders arrive", "app_id": a["id"], "priority": "High"}).json()
    tool.http.put(f"{T}/cases/{case['id']}", json={**CASE, "app_id": a["id"], "requirement_ids": [q["id"]], "priority": "High"})
    copy = lambda: tool.http.post("/api/testing/QA/copy", json={"source": "DEV"}).json()  # noqa: E731
    assert copy() == {"cases": 1, "requirements": 1} and copy() == {"cases": 0, "requirements": 0}
    qa = tool.http.get("/api/testing/QA").json()
    c, twin = qa["cases"][0], next(x for x in qa["apps"] if x["name"] == a["name"])
    assert (c["app_id"], c["number"], c["priority"], c["requirement_ids"]) == (twin["id"], "TC-1", "High", [qa["requirements"][0]["id"]])
    assert qa["requirements"][0]["app_id"] == twin["id"] and not qa["testruns"], "results are not copied"


def test_assign_runs(ledger):
    tool, *_, run = ledger
    assert tool.http.post(f"{T}/assign", json={"run_ids": [run["id"]], "assigned": "Asha"}).json()["assigned"] == 1
    assert tool.http.get(T).json()["testruns"][0]["assigned"] == "Asha"


def test_a_move_warns_about_the_tests_before_it(ledger):
    tool, a, _, _, run = ledger
    qa = tool.find("apps", env="QA", name=a["name"])
    w = tool.http.post("/api/waves", json={"name": "W", "team": "Merch", "env": "QA", "app_ids": [qa["id"]], "planned_at": "2026-01-01T00:00:00Z"}).json()
    ask = lambda: " ".join(tool.http.get(f"/api/waves/{w['id']}/warnings").json())  # noqa: E731
    record(tool, run)
    assert f"Not tested on 6.13.0 in DEV: {a['name']}." in ask(), "a pass on 6.10 does not count"
    tool.store.patch("apps", a["id"], state="moved")
    record(tool, run, result="Failed", actual="x", defect={"title": "t", "severity": "Critical"})
    assert "did not pass" in ask() and "defects are open" in ask() and "Not tested" not in ask()
    d = tool.http.get(T).json()["defects"][0]
    record(tool, run, close_defects=[d["id"]])
    assert ask() == ""


def test_report_is_safe_to_open(ledger):
    tool, _, _, cycle, run = ledger
    record(tool, run, result="Failed", actual="<script>alert(1)</script>")
    r = tool.http.get(f"{T}/cycles/{cycle['id']}/report")
    assert "&lt;script&gt;" in r.text and "<script" not in r.text and "default-src 'none'" in r.headers["content-security-policy"]


CASE_HEAD = ["Application Name", "AppSpace Name", "Test Case", "Test Step Description", "Expected Result", "Priority", "Requirements"]


def test_import_test_cases(tool):
    a = tool.find("apps", env="DEV")
    tool.http.post(f"{T}/requirements", json={"title": "Orders arrive"})
    send = lambda data, **q: tool.http.post(f"{T}/import-cases", params=q, content=data)  # noqa: E731
    data = book(CASE_HEAD, [a["name"].upper(), "", "Order flow", "Send", "OK", "high", "RQ-1"], ["", "", "", "Look", "Same"],
                [a["name"], "", "Order flow", "Close", ""], [a["name"], "", "Second", "Go", ""], ["", "", "Third", "Go", ""],
                ["nobody", "", "Lost", "Go", ""], [a["name"], "", "No steps", "", ""], [a["name"], "", "Odd", "Go", "", "Urgent"],
                [a["name"], "", "Link", "Go", "", "", "RQ-9"])
    seen = send(data).json()
    assert seen["count"] == {"new": 2, "same": 0, "skipped": 5}
    assert not tool.http.get(T).json()["cases"], "a look changes nothing"
    text = {r["name"]: r["problem"] for r in seen["rows"]}
    assert "Application Name" in text["Third"] and "not in Test design" in text["Lost"] and "no steps" in text["No steps"]
    assert "Critical" in text["Odd"] and "RQ-9" in text["Link"]
    send(data, save=True)
    c = tool.http.get(T).json()["cases"]
    assert [(x["number"], x["name"], x["priority"]) for x in c] == [("TC-1", "Order flow", "High"), ("TC-2", "Second", "Medium")]
    assert [s["do"] for s in c[0]["steps"]] == ["Send", "Look", "Close"] and len(c[0]["requirement_ids"]) == 1
    assert send(data, save=True).json()["count"] == {"new": 0, "same": 2, "skipped": 5}
    assert "Missing: Step" in send(book(["Application Name", "Test Case"], ["a", "b"])).json()["error"]


def test_cases_template_can_be_imported(tool):
    r = tool.http.get("/api/test-cases-template")
    out = tool.http.post(f"{T}/import-cases", content=r.content).json()
    assert out["count"] == {"new": 2, "same": 0, "skipped": 0} and [x["steps"] for x in out["rows"]] == [2, 1]


def test_summary_counts_only_the_new_version(ledger):
    tool, a, case, cycle, run = ledger
    record(tool, run)
    assert tool.http.get("/api/testing-summary").json()["DEV"] == {"tests": 1, "passed": 0, "failed": 0, "defects": 0, "decision": None}
    tool.store.patch("apps", a["id"], state="moved")
    record(tool, run)
    assert tool.http.get("/api/testing-summary").json()["DEV"]["passed"] == 1
