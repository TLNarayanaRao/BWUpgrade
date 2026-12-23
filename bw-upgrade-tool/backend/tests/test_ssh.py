"""Runs the real shell commands through stand-ins for ssh, scp, the installer and bwadmin.

This proves quoting, order and parsing. It does not prove that a real
BusinessWorks server answers in the same format.
"""
import json
import socket
import os
import stat
from pathlib import Path

import pytest

from bwupgrade import server_upgrade
from bwupgrade.api import create_app
from bwupgrade.commands import parse_csv
from bwupgrade.runners import SshRunner
from conftest import Tool

BWADMIN = r'''#!/usr/bin/env python3
import json, os, shlex, sys
bw = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
F = bw + "/state.json"
S = json.load(open(F)) if os.path.exists(F) else {"domains": {}}
def save(): json.dump(S, open(F, "w"))
def opt(a, k):
    return a[a.index(k) + 1] if k in a else None
def one(a):
    v = a[0]
    if v == "mode": return
    if v == "config" and a[-1] == "agent":
        open(bw + "/config/bwagent.ini", "w").write(open(opt(a, "-cf")).read()); return
    if v == "show" and a[1] == "agents": print("Name State\n" + open(bw + "/agent").read() + " Running"); return
    if v == "create" and "domain" in a: S["domains"][a[-1]] = {"nodes": [], "apps": {}}; return
    if v == "show" and a[-1] == "domains": print("Name,Status"); [print(d + ",ok") for d in S["domains"]]; return
    dn = opt(a, "-d") or a[-1]
    D = S["domains"][dn]
    if v == "create":
        if a[-2] == "appnode": D["nodes"].append([a[-1], opt(a, "-a")])
    elif v == "delete": del S["domains"][dn]
    elif v == "show" and a[-1] == "appnodes": print("Name,AppSpace"); [print(",".join(n)) for n in D["nodes"]]
    elif v == "show" and a[-1] == "apps":
        print("TIBCO BusinessWorks stand-in\nName,Version,AppSpace,Status")
        [print(f"{n},{x[0]},{x[1]},{x[2]}") for n, x in D["apps"].items()]
    elif v == "backup":
        with open(opt(a, "-s"), "w") as f:
            f.write(f"create -agent localhost -home {bw}/domains domain {dn}\ncreate -d {dn} appspace S1\n")
            [f.write(f"create -d {dn} -a {n[1]} -agent old1 -httpPort 80 appnode {n[0]}\n") for n in D["nodes"]]
            [f.write(f"deploy -d {dn} -a {x[1]} {n}.ear\n") for n, x in D["apps"].items()]
    elif v == "export": open(f"{a[-2]}_default.substvar", "w").write("p")
    elif v == "upload": assert os.path.exists(a[-1])
    elif v == "deploy": assert opt(a, "-startondeploy") == "false"; D["apps"][a[-1][:-4]] = ["1.0", opt(a, "-a"), "Stopped"]
    elif v == "config": assert os.path.exists(opt(a, "-p"))
    elif v in ("start", "stop") and "application" in a: D["apps"][a[-2]][2] = {"start": "Running", "stop": "Stopped"}[v]
a = sys.argv[1:]
if a[0] == "-f":
    assert a[1] == "eoe"
    for ln in open(a[2]):
        if ln.strip() and not ln.startswith("#"): one(shlex.split(ln))
else: one(a)
save()
'''


# Knows one user. Checks that the password arrived through the pipe, and that nothing is changed.
SQLPLUS = r"""#!/usr/bin/env python3
import json, os, sys
S = json.load(open(os.path.dirname(os.path.realpath(__file__)) + "/oracle.json"))
assert sys.argv[1:] == ["-s", "-L", "/nolog"], sys.argv
on = False
for ln in sys.stdin.read().splitlines():
    if ln.startswith("connect "):
        assert "HOST=127.0.0.1" in ln
        if "SID=BWSVC" not in ln: print("ORA-12514: no such service"); continue
        on = ln.startswith('connect C##NEWNET/"' + S["pw"] + '"@(')
        if not on: print("ORA-01017: invalid username/password")
    elif ln.startswith(("set ", "exit")): pass
    elif not on: print("SP2-0640: Not connected")
    elif "from dual" in ln: print("ANSWERED")
    elif "session_privs" in ln: print("\n".join(S["rights"]))
    elif "user_ts_quotas" in ln: print("QUOTA")
    else: assert "user_tables" in ln, ln
"""


LIB = "config/drivers/shells/jdbc.oracle.runtime/runtime/plugins/com.tibco.bw.jdbc.datasourcefactory.oracle/lib"


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def live(tmp_path, monkeypatch, request):
    monkeypatch.setattr(server_upgrade, "LISTED_OS", {})      # the test machine is not a BusinessWorks server
    fake = tmp_path / "fake"
    script(fake / "ssh", '#!/bin/bash\nwhile [ "$1" != "--" ]; do shift; done\necho "$2" >> ' + str(tmp_path / "hosts")
           + '\nexec bash -c "$3"\n')
    script(fake / "scp", '#!/bin/bash\na=("$@"); n=${#a[@]}\ns="${a[n-2]#*:}"; d="${a[n-1]#*:}"; [ "$s" -ef "$d" ] || cp "$s" "$d"\n')
    script(fake / "sqlplus", SQLPLUS)
    (fake / "oracle.json").write_text(json.dumps({"pw": "p$w & 'x'", "rights": ["CREATE SEQUENCE", "CREATE SESSION", "CREATE TABLE"]}))
    door = socket.create_server(("127.0.0.1", 0)); port = door.getsockname()[1]
    request.addfinalizer(door.close)
    monkeypatch.setenv("PATH", f"{fake}:{os.environ['PATH']}")
    old, new, inst = tmp_path / "old", tmp_path / "new", tmp_path / "inst"
    bw = old / "bw" / "6.10"
    script(bw / "bin" / "bwadmin", BWADMIN)
    (bw / "config").mkdir()
    ini = ("bw.agent.networkName={0}\nbw.agent.technology.dbems.db.connectionURL=jdbc\\:oracle\\:thin\\:@127.0.0.1\\:" + str(port) + "\\:BWSVC\n"
           "bw.agent.technology.dbems.db.userName=C\\#\\#{0}\n")
    (bw / "config" / "bwagent.ini").write_text(ini.format("oldnet"))
    (bw / "config" / "logback.xml").write_text("old")
    (bw / "config" / "krb5.conf").write_text("old")
    (bw / "bin").mkdir(exist_ok=True)
    (bw / "bin" / "bwappnode.tra").write_text(
        f"# old\njava.heap.size.max=4096M\njava.property.team.dir={bw}/x\ntibco.env.V=6.10\ngone=1\n"
        "java.property.TIB_ACTIVATION=old\n")
    (bw / "agent").write_text("old1")
    (bw / "state.json").write_text(json.dumps({"domains": {"D1": {
        "nodes": [["N1", "S1"], ["N2", "S1"]], "apps": {"shop.app": ["1.0", "S1", "Running"]}}}}))
    ear = bw / "domains" / "D1" / "archives" / "shop.app.ear"
    ear.parent.mkdir(parents=True); ear.write_text("ear")
    nb = new / "bw" / "6.13"
    script(inst / "bwadmin", BWADMIN)
    (inst / "new.tra").write_text("# new\njava.heap.size.max=1024M\ntibco.env.V=6.13\nsame=1\n")
    script(inst / "bwagent", f"#!/bin/bash\nprintf new1 > {nb}/agent\n")
    script(inst / "TIBCOUniversalInstaller-lnx-x86-64.bin",
           f"#!/bin/bash\nmkdir -p {nb}/bin {nb}/config\necho new > {nb}/config/logback.xml\ncp {inst}/new.tra {nb}/bin/bwappnode.tra\ncp {inst}/bwadmin {inst}/bwagent {inst}/bwinstall {nb}/bin/\n"
           f": > {nb}/agent\nmkdir -p {nb}/{LIB}\n")
    script(inst / "bwinstall", f"#!/bin/bash\necho $* >> {tmp_path}/drivers\n"
           f"[ $1 = ems-driver ] || [ -f {nb}/{LIB}/ojdbc11.jar ]\n")
    script(inst / "sap" / "TIBCOUniversalInstaller-lnx-x86-64.bin", f"#!/bin/bash\necho \"$*\" > {tmp_path}/plugin\n")
    (inst / "sap" / "s.silent").write_text("x")
    (inst / "jars").mkdir(); (inst / "jars" / "logger.jar").write_text("jar")
    (inst / "ojdbc11.jar").write_text("jar")
    (inst / "r.silent").write_text(f'<entry key="TIB_ACTIVATION">x</entry>\n<entry key="home">{new}</entry>')
    # The same shape as the real file: keys without quotes, and a second password that is not the one to use.
    # The stand-in for "bwadmin config" keeps the ini lines, so both are in one file here.
    (inst / "agent.json").write_text(ini.format("newnet") + 'bwagentnetworkname: BW6Network,\nmembername: "old.host.example",\n'
                                     'dbproviderpassword: "wrong",\ndbpassword: "p$w & \'x\'",\n')
    (inst / "same.json").write_text(ini.format("oldnet") + "membername: a,\nbwagentnetworkname: b,\n")
    t = Tool(create_app(tmp_path / "data", live=True, wait_seconds=3, poll_seconds=0.05))
    s = {"name": "DEV 1", "env": "DEV", "old_host": "old-host", "new_host": "new-host", "old_home": str(old),
         "new_home": str(new), "old_agent": "old1", "new_agent": "new1", "backup_dir": str(tmp_path / "bk"),
         "installer_dir": str(inst), "response_file": str(inst / "r.silent"), "agent_config": str(inst / "agent.json")}
    db = {"host": "127.0.0.1", "port": port, "service": "BWSVC", "user": "C##NEWNET",
          "driver_jar": str(inst / "ojdbc11.jar")}
    assert t.http.put("/api/envs/DEV/database", json=db).status_code == 200
    kit = {"network": "BW613Network", "ems_dir": str(inst), "jars_dir": str(inst / "jars"),
           "plugins": [{"name": "SAP", "folder": str(inst / "sap"), "response": str(inst / "sap/s.silent")}]}
    assert t.http.put("/api/envs/DEV/install", json=kit).status_code == 200
    return t, s, tmp_path


def begin(t, s):
    sv = t.http.post("/api/servers", json=s).json(); assert "id" in sv, sv
    d = t.http.post("/api/domains", json={"name": "D1", "env": "DEV", "lead_id": sv["id"]}).json(); assert "id" in d, d
    return d


def errors(r):
    return " ".join(x["error"] for x in r["steps"] if x["error"])


def test_real_commands_end_to_end(live):
    t, s, tmp = live
    assert t.state()["settings"]["mode"] == "live" and not t.state()["servers"]
    d = begin(t, s)
    assert t.http.post(f"/api/domains/{d['id']}/scan").json()["added"] == 1
    a = t.find("apps", name="shop.app")
    t.store.patch("apps", a["id"], ear="shop.app.ear")
    r = up = t.start("upgrade", "DEV")
    assert r["status"] == "done", errors(r)
    agent = (tmp / "new/bw/6.13/config/agent.json").read_text()
    assert 'membername: "new1",' in agent and 'bwagentnetworkname: "BW613Network",' in agent and 'dbpassword: "p$w' in agent
    conf = tmp / "new/bw/6.13/config"
    assert [(conf / f).read_text().strip() for f in ("logback.xml", "logback.xml_orig", "krb5.conf")] == ["old", "new", "old"]
    assert not (conf / "krb5.conf_orig").exists() and not (conf / "mashery.ini").exists()
    assert (tmp / "new/bw/6.13/bin/bwappnode.tra").read_text().splitlines() == [
        "# new", "java.heap.size.max=4096M", "tibco.env.V=6.13", "same=1",
        f"java.property.team.dir={tmp}/new/bw/6.13/x"]
    notes = str([x for x in up["steps"] if ".tra" in x["label"]])
    assert "Check by hand: tibco.env.V (bwappnode.tra), gone (bwappnode.tra)" in notes and "4096M" not in notes
    assert (tmp / "plugin").read_text() == f"-silent -V responseFile={tmp}/inst/sap/s.silent\n"
    assert (tmp / "drivers").read_text() == f"oracle-driver\nems-driver -Dzip.location.esc={tmp}/inst/\n"
    assert (tmp / "new/bw/6.13/system/shared/logger.jar").exists()
    assert "p$w" not in json.dumps(t.store.all("runs")), "the password never reaches the tool"
    new = json.loads((tmp / "new/bw/6.13/state.json").read_text())["domains"]["D1"]
    assert new["apps"] == {} and len(new["nodes"]) == 2
    w = t.http.post("/api/waves", json={"name": "Shop", "team": "Shop", "env": "DEV", "app_ids": [a["id"]],
                                        "planned_at": "2026-01-01T00:00:00Z"}).json()
    for kind, o, n in (("prepare", "Running", "Stopped"), ("cutover", "Stopped", "Running"),
                       ("rollback", "Running", "Stopped")):
        r = t.start(kind, w["id"])
        assert r["status"] == "done", (kind, [x["error"] for x in r["steps"]])
        get = lambda p: json.loads((tmp / p / "state.json").read_text())["domains"]["D1"]["apps"]["shop.app"][2]  # noqa: E731,B023
        assert (get("old/bw/6.10"), get("new/bw/6.13")) == (o, n)
    assert set((tmp / "hosts").read_text().split()) == {"old-host", "new-host"}


def test_shared_agent_network_is_refused(live):
    t, s, tmp = live
    begin(t, {**s, "agent_config": str(tmp / "inst/same.json")})
    (tmp / "fake/sqlplus").unlink()          # without sqlplus, only the connection is tested
    assert "share the same agent network" in errors(t.start("upgrade", "DEV"))


def test_agent_pointing_at_another_user_is_refused(live):
    t, s, tmp = live
    begin(t, s)
    t.http.put("/api/envs/DEV/database", json={**t.state()["settings"]["databases"]["DEV"], "user": "OTHER"})
    (tmp / "fake/sqlplus").unlink()
    assert "does not point at OTHER" in errors(t.start("upgrade", "DEV"))


def test_missing_files_are_found_before_anything_changes(live):
    t, s, tmp = live
    (tmp / "inst/sap/s.silent").unlink()
    begin(t, s)
    assert "sap/s.silent" in errors(t.start("upgrade", "DEV")) and not (tmp / "new/bw").exists()


def test_oracle_user_is_tested_before_anything_is_installed(live):
    t, s, tmp = live
    begin(t, s)
    f = tmp / "inst/agent.json"; f.write_text(f.read_text().replace("dbpassword", "none"))
    assert "No usable dbpassword" in errors(t.start("upgrade", "DEV"))
    f.write_text(f.read_text().replace("none", "dbpassword"))
    ora = tmp / "fake/oracle.json"
    ora.write_text(json.dumps({"pw": "other", "rights": []}))
    r = t.start("upgrade", "DEV")
    assert "ORA-01017" in errors(r) and "p$w" not in json.dumps(r)
    ora.write_text(json.dumps({"pw": "p$w & 'x'", "rights": ["CREATE SESSION"]}))
    assert "CREATE SEQUENCE, CREATE TABLE." in errors(t.start("upgrade", "DEV"))
    db = t.state()["settings"]["databases"]["DEV"]
    t.http.put("/api/envs/DEV/database", json={**db, "port": 1})
    assert "Check the firewall" in errors(t.start("upgrade", "DEV")) and not (tmp / "new/bw").exists()


def test_missing_activation_is_refused(live):
    t, s, tmp = live
    (tmp / "inst/r.silent").write_text(s["new_home"])
    begin(t, s)
    assert "TIB_ACTIVATION" in errors(t.start("upgrade", "DEV")) and not (tmp / "new/bw").exists()


def test_unlisted_system_is_refused(live, monkeypatch):
    t, s, tmp = live
    monkeypatch.setattr(server_upgrade, "LISTED_OS", {"6.13.0": {"none": ()}})
    begin(t, s)
    assert "readme lists only" in errors(t.start("upgrade", "DEV")) and not (tmp / "new/bw").exists()


def test_bad_hosts_are_refused(live):
    t, s, _ = live
    for bad in ("-oProxyCommand=x", "a b", "a;b"):
        assert t.http.post("/api/servers", json={**s, "old_host": bad}).status_code == 409


def test_csv_banner():
    assert parse_csv("x\nName,Version\na,1\n") == [{"name": "a", "version": "1"}]
