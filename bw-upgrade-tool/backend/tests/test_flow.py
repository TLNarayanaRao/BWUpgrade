from datetime import datetime, timedelta, timezone

from bwupgrade.api import create_app
from bwupgrade.server_upgrade import PHASES
from bwupgrade.commands import Side, app_state, mask, structure_only
from conftest import Tool

APPS = {"merch.pricing", "merch.item-master", "merch.promotions"}


def ready(tool):
    tool.env_up("DEV")
    w = tool.find("waves", team="Merch")
    assert tool.start("prepare", w["id"])["status"] == "done"
    return w


def test_whole_estate_in_order(tool):
    assert len(tool.store.all("servers")) == 19
    assert "Sign off DEV" in tool.start("upgrade", "QA", ok=False)
    tool.http.put("/api/settings", json={"prod_clearance": "TIBCO case 123"})
    for env in ("DEV", "QA", "Pre-prod", "Prod"):
        tool.env_up(env)
        tool.sign(env)
        assert tool.net(env, "new") == {}, "no app may arrive with the domain"
        assert all(a["state"] == "Running" for a in tool.net(env, "old").values())


def test_one_run_goes_through_every_stage_in_order(tool):
    tool.env_up("DEV"); tool.sign("DEV")
    r = tool.env_up("QA")
    phases = list(dict.fromkeys(x["phase"] for x in r["steps"]))
    assert phases == PHASES and len(r["steps"]) == 4 * 14 + 5 + 1
    ends = [[x for x in r["steps"] if x["phase"] == p] for p in PHASES]
    assert all(max(x["ended"] for x in a) <= min(x["started"] for x in b) for a, b in zip(ends, ends[1:]))
    assert "already upgraded" in tool.start("upgrade", "QA", ok=False)


def test_one_bad_server_does_not_stop_the_others_but_holds_the_next_stage(tool):
    tool.env_up("DEV"); tool.sign("DEV")
    tool.fault("install", "bwnew-qa-02")
    r = tool.start("upgrade", "QA")
    by = {s["name"]: s["status"] for s in tool.store.all("servers") if s["env"] == "QA"}
    assert r["status"] == "failed" and by == {"QA 1": "paused", "QA 2": "failed", "QA 3": "paused", "QA 4": "paused"}
    assert sum(x["status"] == "done" for x in r["steps"] if x["phase"] == "Install") == 3 * 4
    assert all(x["status"] == "pending" for x in r["steps"] if x["phase"] in ("Connect agents", "Import domains"))
    again = tool.start("upgrade", "QA", resume=r["id"])
    assert again["id"] == r["id"] and again["status"] == "done" and tool.engine.env_ready("QA")


def test_oracle_details(tool):
    db = tool.state()["settings"]["databases"]["QA"]
    put = lambda env, **kw: tool.http.put(f"/api/envs/{env}/database", json={**db, **kw})  # noqa: E731
    assert put("QA", user="c##bw613").json()["user"] == "C##BW613"
    for bad in ({"user": 'x" --'}, {"service": "a;b"}, {"driver_jar": "/a/../b"}):
        assert put("QA", **bad).status_code == 409, bad
    assert put("Pre-prod", user="C##BW613").status_code == 409, "one user must not serve two agent networks"
    assert put("DEV", user="DEV1").status_code == 200
    tool.env_up("DEV")
    assert put("DEV", user="DEV2").status_code == 409


def test_installation_files(tool):
    kit = tool.state()["settings"]["installs"]["DEV"]
    put = lambda **kw: tool.http.put("/api/envs/DEV/install", json={**kit, **kw})  # noqa: E731
    for bad in ({"network": ""}, {"network": "BW613Network_QA"}, {"ems_dir": ""}, {"ems_dir": "/a;b"},
                {"plugins": [{"name": "x", "folder": "/a", "response": "../b"}]}):
        assert put(**bad).status_code == 409, bad
    hotfix = {"name": "Hotfix", "folder": "/opt/hf", "response": "/opt/hf/SilentFile.silent"}
    assert put(plugins=kit["plugins"] + [hotfix], jars_dir="").status_code == 200
    names = [x["label"].split(": ")[1] for x in tool.env_up("DEV")["steps"] if x["phase"] in PHASES[3:5]]
    assert names[1:] == ["install Google Cloud Pub/Sub plug-in", "install AMQP plug-in", "install SAP plug-in",
                         "install Hotfix", "bring over the old configuration files",
                         "carry over changes in .tra files",
                         "write its bwagent file and join the new network", "install the Oracle driver",
                         "install the EMS driver", "start the new agent"]
    assert put().status_code == 409


def test_app_limited_to_appnodes():
    side = Side("h", "/opt/tibco/esb", "6.13.0", "new")
    a = {"name": "x", "version": "1.0", "appspace": "S", "domain": "D", "ear": "x.ear", "appnodes": ["n1", "n2"]}
    assert side.start_app(a).shell.endswith("./bwadmin start -d D -a S -n n1 application x 1.0 && "
                                            "./bwadmin start -d D -a S -n n2 application x 1.0")
    assert side.stop_app({**a, "appnodes": []}).shell.endswith("&& ./bwadmin stop -d D -a S application x 1.0")
    one = "Name,Version,AppSpace,Status\nx,1.0,S,Running\n"
    assert app_state(one, a) == "mixed" and app_state(one * 2, a) == "running"


def test_missing_oracle_details_are_refused(tool):
    tool.store.set_settings(databases={})
    assert "Oracle details" in tool.start("upgrade", "DEV", ok=False)


def test_prod_needs_typed_name(tool):
    tool.http.put("/api/settings", json={"prod_clearance": "TIBCO case 123"})
    for e in ("DEV", "QA", "Pre-prod"):
        tool.env_up(e); tool.sign(e)
    assert "Type Prod" in tool.start("upgrade", "Prod", ok=False)


def test_preview_release_is_kept_out_of_prod(tool):
    assert tool.state()["settings"]["target_version"] == "6.13.0"
    for e in ("DEV", "QA", "Pre-prod"):
        tool.env_up(e); tool.sign(e)
    assert "non-production" in tool.start("upgrade", "Prod", ok=False, confirm="Prod")
    tool.http.put("/api/settings", json={"prod_clearance": "TIBCO case 123"})
    assert tool.start("upgrade", "Prod", confirm="Prod")["status"] == "done"
    assert tool.http.put("/api/settings", json={"target_version": "6.12.0"}).status_code == 409


def test_new_default_does_not_change_work_that_began(tool, tmp_path):
    tool.env_up("DEV")
    with tool.store.db:
        tool.store.db.execute("DELETE FROM settings WHERE key='target_version'")
    t2 = Tool(create_app(tmp_path, delay=0, wait_seconds=0.2, poll_seconds=0.01))
    assert t2.state()["settings"]["target_version"] == "6.12.0"


def test_move_and_move_back(tool):
    w = ready(tool)
    assert all(tool.net("DEV", "new")[n]["state"] == "Stopped" for n in APPS)
    assert "planned time" in tool.start("cutover", w["id"], ok=False)
    assert tool.start("cutover", w["id"], early=True)["status"] == "done"
    old, new = tool.net("DEV", "old"), tool.net("DEV", "new")
    assert all(old[n]["state"] == "Stopped" and new[n]["state"] == "Running" for n in APPS)
    assert old["customer.profile"]["state"] == "Running", "other teams are untouched"
    assert tool.start("rollback", w["id"])["status"] == "done"
    old, new = tool.net("DEV", "old"), tool.net("DEV", "new")
    assert all(old[n]["state"] == "Running" and new[n]["state"] == "Stopped" for n in APPS)
    assert tool.start("cutover", w["id"], early=True)["status"] == "done"


def test_failed_start_puts_the_app_back_and_stops_the_set(tool):
    w = ready(tool)
    tool.fault("start_app", "merch.item-master")
    r = tool.start("cutover", w["id"], early=True)
    assert r["status"] == "failed"
    old, new = tool.net("DEV", "old"), tool.net("DEV", "new")
    assert new["merch.pricing"]["state"] == "Running"          # moved before the failure
    assert old["merch.item-master"]["state"] == "Running" and new["merch.item-master"]["state"] == "Stopped"
    assert old["merch.promotions"]["state"] == "Running"       # never reached
    assert tool.start("cutover", w["id"], early=True)["status"] == "done"   # the rest can go again
    assert tool.net("DEV", "new")["merch.promotions"]["state"] == "Running"


def test_app_that_cannot_be_put_back_is_flagged(tool, monkeypatch):
    w = ready(tool)
    real = tool.sim.run

    def broken(cmd, stdin=None):
        if cmd.kind == "start_app":
            from bwupgrade.runners import Result
            return Result(1, "", "refused")
        return real(cmd, stdin)
    monkeypatch.setattr(tool.sim, "run", broken)
    tool.start("cutover", w["id"], early=True)
    assert tool.find("apps", env="DEV", name="merch.pricing")["state"] == "attention"
    monkeypatch.undo()
    assert "attention" in tool.start("cutover", w["id"], ok=False, early=True)
    assert tool.start("rollback", w["id"])["status"] == "done"
    assert tool.net("DEV", "old")["merch.pricing"]["state"] == "Running"


def test_old_app_is_not_started_while_new_one_may_run(tool, monkeypatch):
    w = ready(tool)
    tool.start("cutover", w["id"], early=True)
    real = tool.sim.run

    def stuck(cmd, stdin=None):
        if cmd.kind == "stop_app":
            from bwupgrade.runners import Result
            return Result(0)            # says yes but does nothing
        return real(cmd, stdin)
    monkeypatch.setattr(tool.sim, "run", stuck)
    assert tool.start("rollback", w["id"])["status"] == "failed"
    old, new = tool.net("DEV", "old"), tool.net("DEV", "new")
    assert not any(old[n]["state"] == "Running" and new[n]["state"] == "Running" for n in APPS)


def test_resume_continues_from_the_failed_step(tool):
    tool.fault("db_login")
    r = tool.start("upgrade", "DEV")
    assert r["status"] == "failed" and [x["key"] for x in r["steps"] if x["status"] == "failed"] == ["database"]
    first = r["steps"][0]["ended"]
    again = tool.start("upgrade", "DEV", resume=r["id"])
    assert again["id"] == r["id"] and again["status"] == "done" and again["steps"][0]["ended"] == first


def test_undo_failed_domain_then_run_again(tool):
    tool.fault("restore_structure")
    assert tool.start("upgrade", "DEV")["status"] == "failed"
    assert tool.find("servers", env="DEV")["status"] == "ready"
    r = tool.env_up("DEV")
    assert {x["phase"] for x in r["steps"]} == {"Back up", "Import domains"}, "only the domain is left to do"
    d = tool.find("domains", env="DEV")
    assert tool.http.post(f"/api/domains/{d['id']}/undo").status_code == 200
    tool.env_up("DEV")


def test_restart_during_an_upgrade(tool, tmp_path):
    r = tool.env_up("DEV")
    r["status"] = "running"
    for x in r["steps"][5:]:
        x["status"] = "pending"
    r["steps"][5]["status"] = "running"
    tool.store.put("runs", r)
    t2 = Tool(create_app(tmp_path, delay=0, wait_seconds=0.2, poll_seconds=0.01))
    assert t2.store.get("runs", r["id"])["status"] == "interrupted"
    assert t2.find("servers", env="DEV")["status"] in ("failed", "paused")
    assert t2.start("upgrade", "DEV", resume=r["id"])["steps"][5]["status"] == "done"


def test_restart_during_a_move_flags_the_app(tool, tmp_path):
    w = ready(tool)
    a = tool.find("apps", env="DEV", name="merch.pricing")
    r = tool.start("cutover", w["id"], early=True)
    r["status"] = "running"; r["steps"][2]["status"] = "running"
    tool.store.put("runs", r); tool.store.patch("apps", a["id"], state="moving")
    t2 = Tool(create_app(tmp_path, delay=0, wait_seconds=0.2, poll_seconds=0.01))
    assert t2.store.get("runs", r["id"])["status"] == "interrupted"
    assert t2.store.get("apps", a["id"])["state"] == "attention"


def test_schedule(tool):
    w = ready(tool)
    past = lambda m: (datetime.now(timezone.utc) - timedelta(minutes=m)).isoformat()  # noqa: E731
    tool.store.patch("waves", w["id"], planned_at=past(1))
    tool.engine.tick()
    assert tool.store.get("waves", w["id"])["status"] == "prepared", "off unless a person turned it on"
    tool.store.patch("waves", w["id"], auto_start=True, planned_at=past(90))
    tool.engine.tick()
    x = tool.store.get("waves", w["id"])
    assert x["status"] == "prepared" and "Nothing was started" in x["note"]
    tool.store.patch("waves", w["id"], auto_start=True, planned_at=past(1))
    tool.engine.tick()
    assert tool.wait(tool.store.all("runs")[-1]["id"])["status"] == "done"
    assert tool.store.get("waves", w["id"])["status"] == "moved"


def test_warns_when_an_earlier_environment_was_skipped(tool):
    tool.env_up("DEV"); tool.sign("DEV"); tool.env_up("QA")
    ids = [a["id"] for a in tool.store.all("apps") if a["env"] == "QA" and a["team"] == "Merch"]
    w = tool.http.post("/api/waves", json={"name": "Merch QA", "team": "Merch", "env": "QA", "app_ids": ids,
                                           "planned_at": "2026-01-01T00:00:00Z"}).json()
    tool.start("prepare", w["id"])
    assert "has not moved in DEV" in tool.start("cutover", w["id"], ok=False)
    assert tool.start("cutover", w["id"], accept_warnings=True)["status"] == "done"


def test_scan_import_and_rules(tool):
    d = tool.find("domains", env="DEV")
    gone = tool.find("apps", env="DEV", name="customer.loyalty")
    tool.store.delete("apps", gone["id"])
    assert tool.http.post(f"/api/domains/{d['id']}/scan").json()["added"] == 1
    head = "environment,domain,appspace,application,version,ear,team\n"
    r = tool.http.post("/api/apps/import", content=head + f"DEV,{d['name']},MerchSpace,merch.new,1.0,new.ear,Merch\n"
                       f"DEV,{d['name']},MerchSpace,x;rm -rf /,1.0,new.ear,Merch\nQA,Nope,a,b,1,c,d\n").json()
    assert r["added"] == 1 and len(r["skipped"]) == 2
    assert tool.http.post("/api/apps/import", content="a,b\n1,2\n").status_code == 409


def test_other_web_pages_cannot_drive_it(tool):
    assert tool.http.post("/api/simulation/reset", headers={"x-bw-upgrade": ""}).status_code == 403
    assert tool.http.get("/api/state", headers={"host": "evil.example"}).status_code == 403
    assert tool.http.post("/api/simulation/reset", headers={"x-person": ""}).status_code == 409


def test_structure_only():
    old, new = Side("a", "/opt/tibco", "6.10.0", "old"), Side("b", "/opt/new", "6.12.0", "new")
    text = """# backup
create -agent o1 -home /opt/tibco/bw/6.10/domains domain D
create -d D -minNodes 1 appspace app
create -d D -a app -agent o10 -httpPort 1 appnode app
create -d D -a app -agent o1 -httpsPort 2 -ksPwd hunter2 appnode n2
config -d D -a app -cf /opt/tibco/bw/6.10/x/config.ini
config -d D -a app -p x.substvar application foo 1.0
upload -d D foo.ear
deploy -d D -a app foo.ear
start -d D -a app application foo 1.0
explode now
"""
    body, dropped, unknown = structure_only(text, old, new, {"o1": "n1", "o10": "n10"})
    live = [x for x in body.splitlines() if x and not x.startswith("#")]
    assert len(live) == 5 and len(dropped) == 4 and unknown == ["explode now"]
    assert "-agent n1 -home /opt/tibco" not in live[0] and "/opt/new/bw/6.12/domains" in live[0]
    assert "-agent n10 " in live[2] and "-agent n1 " in live[3] and "hunter2" in live[3]
    assert "hunter2" not in mask(live[3]) and "/opt/new/bw/6.12/x" in live[4]


def test_app_state():
    a = {"name": "x", "version": "1.0", "appspace": "S"}
    head = "Banner line\nName,Version,AppSpace,Status\n"
    assert app_state(head + "x,1.0,S,Running", a) == "running"
    assert app_state(head + "x,1.0,S,Stopping", a) == "unknown"
    assert app_state(head + "x,2.0,S,Running", a) == "absent"
    assert app_state(head, a) == "absent"
    assert app_state("Something went wrong", a) == "unknown"
    assert app_state(head + "x,1.0,S,Running\nx,1.0,S,Stopped", a) == "mixed"


def test_example_file_imports_and_its_apps_can_move(tool):
    text = tool.http.get("/api/apps/example").text
    r = tool.http.post("/api/apps/import", content=text).json()
    assert r == {"added": 32, "skipped": []}
    tool.env_up("DEV")
    ids = [a["id"] for a in tool.store.all("apps") if a["env"] == "DEV" and a["team"] == "Finance"]
    w = tool.http.post("/api/waves", json={"name": "Finance apps", "team": "Finance", "env": "DEV", "app_ids": ids,
                                           "planned_at": "2026-01-01T00:00:00Z"}).json()
    for kind in ("prepare", "cutover"):
        assert tool.start(kind, w["id"])["status"] == "done"
    steps = next(x for x in tool.state()["runs"] if x["target_id"] == w["id"])["progress"]
    assert [x["label"].split(": ")[1] for x in steps[:3]] == ["check both servers", "stop on the old servers", "start on the new servers"]
