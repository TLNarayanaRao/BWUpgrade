"""Runs the real commands through a real SSH server on this computer. The installer, bwadmin and sudo are stand-ins.

This proves sign-in, quoting, order and parsing. It does not prove that a real
BusinessWorks server answers in the same format. It needs sshd, so it is skipped on Windows.
"""
import json
import os
import shutil
import socket
import stat
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from bwupgrade import server_upgrade
from bwupgrade.api import create_app
from bwupgrade.commands import Side, parse_csv
from conftest import Tool

SSHD = shutil.which("sshd") or shutil.which("sshd", path="/usr/sbin:/usr/local/sbin")
pytestmark = pytest.mark.skipif(not SSHD, reason="needs sshd")
OLD, NEW = "127.0.0.1", "localhost"            # two names for this computer

BWADMIN = r'''#!/usr/bin/env python3
import json, os, shlex, sys
bw = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
F = bw + "/state.json"
S = json.load(open(F)) if os.path.exists(F) else {"domains": {}}
def save():             # in one move, because several stand-in servers can share this file
    T = f"{F}.{os.getpid()}"
    with open(T, "w") as f: json.dump(S, f)
    os.replace(T, F)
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


def sshd(tmp, path, request):
    """A real SSH server that lets in only tmp/key."""
    for name in ("key", "host"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp / name)], check=True)
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    (tmp / "sshd_config").write_text(f"""Port {port}
ListenAddress 0.0.0.0
HostKey {tmp}/host
PidFile none
AuthorizedKeysFile {tmp}/key.pub
StrictModes no
PermitRootLogin yes
PasswordAuthentication no
UsePAM no
MaxStartups 100
SetEnv PATH="{path}"
""")
    os.makedirs("/run/sshd", exist_ok=True) if os.geteuid() == 0 else None
    p = subprocess.Popen([SSHD, "-D", "-f", str(tmp / "sshd_config"), "-E", str(tmp / "sshd.log")])
    request.addfinalizer(p.wait)
    request.addfinalizer(p.terminate)
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return port
        except OSError:
            time.sleep(0.05)
    raise AssertionError((tmp / "sshd.log").read_text())


@pytest.fixture
def live(tmp_path, monkeypatch, request):
    monkeypatch.setattr(server_upgrade, "LISTED_OS", {})      # the test machine is not a BusinessWorks server
    fake = tmp_path / "fake"
    # Like sudo and a profile that prints something. Anything but the one command that is allowed is refused.
    script(fake / "sudo", '#!/bin/bash\n[ "$*" = "-n su - tibco" ] || { echo "not allowed: $*" >&2; exit 1; }\n'
           f'echo "Welcome tibco"; echo "a warning" >&2; export HOME={tmp_path}/tibco; exec bash\n')
    (tmp_path / "tibco").mkdir()
    script(fake / "sqlplus", SQLPLUS)
    (fake / "oracle.json").write_text(json.dumps({"pw": "p$w & 'x'", "rights": ["CREATE SEQUENCE", "CREATE SESSION", "CREATE TABLE"]}))
    door = socket.create_server(("127.0.0.1", 0)); port = door.getsockname()[1]
    request.addfinalizer(door.close)
    ssh_port = sshd(tmp_path, f"{fake}:{os.environ['PATH']}", request)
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
    t.engine.runner.inner.poll = 0.05
    r = t.http.put("/api/envs/DEV/ssh", json={"user": os.environ.get("USER") or "root", "port": ssh_port, "method": "key",
                                              "key_file": str(tmp_path / "key"), "run_as": "tibco"})
    assert r.status_code == 200, r.text
    s = {"name": "DEV 1", "env": "DEV", "old_host": OLD, "new_host": NEW, "old_home": str(old),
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
    rows = t.http.post("/api/envs/DEV/ssh/test").json()
    assert {(x["host"], x["status"]) for x in rows} == {(OLD, "new"), (NEW, "new")}, rows
    for x in rows:
        r = t.http.post("/api/envs/DEV/ssh/trust", json={"host": x["host"], "fingerprint": x["fingerprint"]})
        assert r.status_code == 200, r.text
    rows = t.http.post("/api/envs/DEV/ssh/test").json()
    assert all(x["status"] == "ok" for x in rows), rows
    return d


def errors(r):
    return " ".join(x["error"] for x in r["steps"] if x["error"])


def test_real_commands_end_to_end(live):
    t, s, tmp = live
    assert t.state()["settings"]["mode"] == "live" and not t.state()["servers"]
    d = begin(t, s)
    assert t.http.post(f"/api/domains/{d['id']}/scan").json()["added"] == 1
    assert t.store.get("domains", d["id"])["appnodes"], "the AppNode names are kept for the Apps tab"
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
    assert not list((tmp / "tibco/.bw-upgrade-tool").iterdir()), "nothing is left behind by the long commands"
    e = t.http.get("/api/console").json()["entries"]
    assert any(x["kind"] == "command" and x["way"].endswith("then sudo su - tibco") for x in e) and {x["state"] for x in e if x["run_id"]} <= {"done", "no"}


SAMPLE = """<?xml version="1.0"?>
<properties>
<!-- <entry key="installationRoot">an example</entry> -->
<entry key="acceptLicense">false</entry>
<entry key="installationRoot">/opt/tibco</entry>
<entry key="environmentName">TIBCO</entry>
</properties>
"""


def test_the_tool_writes_the_silent_and_agent_files(live):
    """The installer is a zip file, no file was prepared by hand, and the passwords are entered in the tool."""
    t, s, tmp = live
    inst = tmp / "inst"
    (inst / "TIBCOUniversalInstaller_BW_6.13.0.silent").write_text(SAMPLE)
    (inst / "sap" / "TIBCOUniversalInstaller_sap_9.silent").write_text(SAMPLE)
    keys = "adminmode: standalone,\nadminpersistencetype: file,\nmembername: \"\",\nbwagentnetworkname: x,\ndb: false,\n" + "".join(
        f'{k}: "sample",\n' for k in ("dbtype", "dbdriver", "dbconnectionurl", "dbuser", "dbpassword", "emsserverurl", "emsusername",
                                      "emsuserpassword", "dbproviderpassword"))
    with zipfile.ZipFile(tmp / "bw.zip", "w") as z:
        for f in ("TIBCOUniversalInstaller-lnx-x86-64.bin", "TIBCOUniversalInstaller_BW_6.13.0.silent"):
            z.write(inst / f, f"TIB_BW_6.13.0/{f}")
    sample = tmp / "sample.json"
    sample.write_text("{\n" + keys + "}\n")
    # After "bwadmin config", the stand-in needs an ini file, not JSON. It makes one from the values.
    text = (inst / "bwadmin").read_text().replace('open(bw + "/config/bwagent.ini", "w").write(open(opt(a, "-cf")).read()); return', """
        import re
        J = dict(re.findall(r'^(\\w+): "?(.*?)"?,$', open(opt(a, "-cf")).read(), re.M)); json.dump(J, open(bw + "/given.json", "w"))
        open(bw + "/config/bwagent.ini", "w").write("bw.agent.networkName=" + J["bwagentnetworkname"] + "\\n"
            "bw.agent.technology.dbems.db.connectionURL=" + J["dbconnectionurl"].replace(":", "\\\\:") + "\\nbw.agent.technology.dbems.db.userName=" + J["dbuser"] + "\\n"); return""")
    script(inst / "bwadmin", text)
    f = inst / "TIBCOUniversalInstaller-lnx-x86-64.bin"
    f.write_text(f.read_text() + f"cp {sample} {tmp}/new/bw/6.13/config/bwagent_db.json\necho \"$*\" > {tmp}/bwargs\n")
    with zipfile.ZipFile(tmp / "bw.zip", "w") as z:
        for name in ("TIBCOUniversalInstaller-lnx-x86-64.bin", "TIBCOUniversalInstaller_BW_6.13.0.silent"):
            z.write(inst / name, f"TIB_BW_6.13.0/{name}")
    begin(t, {**s, "installer_dir": str(tmp / "bw.zip"), "response_file": "", "agent_config": ""})
    say = lambda: t.start("upgrade", "DEV", ok=False)  # noqa: E731
    assert "agent settings for DEV" in say()
    pw = "p$w & 'x'"
    r = t.http.put("/api/envs/DEV/agent", json={"ems_url": "tcp://ems:7222", "ems_user": "bw", "ems_password": 'e"m\\s', "oracle_password": pw})
    assert r.status_code == 200, r.text
    assert "Accept TIBCO's licence" in say()
    kit = t.state()["settings"]["installs"]["DEV"]
    kit = {**kit, "accept_license": True, "plugins": [{"name": "SAP", "folder": str(inst / "sap"), "response": ""}]}
    assert t.http.put("/api/envs/DEV/install", json=kit).status_code == 200
    assert "Enter the activation" in say()
    link = "https://activate.example:7070?fp=1&x=2"
    assert t.http.put("/api/envs/DEV/install", json={**kit, "activation": link}).status_code == 200
    assert "activation" not in t.state()["settings"]["installs"]["DEV"]
    r = t.start("upgrade", "DEV")
    assert r["status"] == "done", errors(r)
    written = Path((tmp / "bwargs").read_text().split("responseFile=")[1].strip())
    text = written.read_text()
    assert f'<entry key="installationRoot">{s["new_home"]}</entry>' in text and "an example" in text and '"acceptLicense">true<' in text
    assert '<entry key="TIB_ACTIVATION">https://activate.example:7070?fp=1&amp;x=2</entry>\n</properties>' in text
    assert "TIB_ACTIVATION" not in (written.parent / "package1.silent").read_text() and written.stat().st_mode & 0o77 == 0
    got = json.loads((tmp / "new/bw/6.13/given.json").read_text())
    assert (got["membername"], got["bwagentnetworkname"], got["dbuser"], got["db"]) == ("new1", "BW613Network", "", "true")
    assert (got["dbpassword"], got["emsuserpassword"], got["dbproviderpassword"]) == (pw, 'e\\"m\\\\s', "sample")
    assert "userName=C\\#\\#NEWNET" in (tmp / "new/bw/6.13/config/bwagent.ini").read_text()
    kept = json.dumps(t.store.all("runs")) + json.dumps(t.state()) + (tmp / "data/live/console.jsonl").read_text() + json.dumps(t.http.get("/api/console").json())
    assert pw not in kept and "fp=1" not in kept, "secrets never reach the records or the screens"


def test_resume_after_an_installer_that_failed_halfway(live):
    t, s, tmp = live
    begin(t, s)
    real = tmp / "inst/TIBCOUniversalInstaller-lnx-x86-64.bin"
    good = real.read_text()
    script(real, good + "echo x >> " + str(tmp / "tries") + "\necho 'no space left' >&2; exit 1\n")
    r = t.start("upgrade", "DEV")
    assert r["status"] == "failed" and "no space left" in errors(r) and (tmp / "new/bw/6.13/bin/bwadmin").exists()
    assert list((tmp / "bk").glob("*/installer-started")), "the server itself remembers it, also without this tool"
    script(real, good + "echo x >> " + str(tmp / "tries") + "\n")
    again = t.start("upgrade", "DEV", resume=r["id"])
    assert again["status"] == "done", errors(again)
    assert (tmp / "tries").read_text() == "x\nx\n" and not list((tmp / "bk").glob("*/installer-started"))


def test_resume_follows_an_installer_that_still_runs(live, monkeypatch):
    t, s, tmp = live
    begin(t, s)
    real = tmp / "inst/TIBCOUniversalInstaller-lnx-x86-64.bin"
    script(real, real.read_text().replace("#!/bin/bash\n", f"#!/bin/bash\necho x >> {tmp}/tries\nwhile [ ! -f {tmp}/go ]; do sleep 0.05; done\n"))
    install = Side.install

    def short_wait(self, *a, **kw):
        cmd = install(self, *a, **kw)
        cmd.timeout = 1
        return cmd
    monkeypatch.setattr(Side, "install", short_wait)
    r = t.start("upgrade", "DEV")
    assert r["status"] == "failed" and "still be running" in errors(r)
    monkeypatch.undo()
    monkeypatch.setattr(server_upgrade, "LISTED_OS", {})
    (tmp / "go").touch()
    again = t.start("upgrade", "DEV", resume=r["id"])
    assert again["status"] == "done", errors(again)
    assert (tmp / "tries").read_text() == "x\n", "the installer was started only once"
    assert not list((tmp / "tibco/.bw-upgrade-tool").iterdir())


def test_unfinished_backup_and_half_built_domain(live):
    t, s, tmp = live
    d = begin(t, s)
    old = tmp / "old/bw/6.10/bin/bwadmin"
    good = old.read_text()
    script(old, good.replace('    elif v == "backup":\n', '    elif v == "backup":\n        open(opt(a, "-s"), "w").write("half"); sys.exit("disk full")\n'))
    r = t.start("upgrade", "DEV")
    assert r["status"] == "failed" and "disk full" in errors(r)
    script(old, good)
    new = tmp / "inst/bwadmin"                          # the installer puts this one in place
    script(new, good.replace("    for ln in open(a[2]):\n", "    for ln in list(open(a[2]))[:1] + ['stop\\n']:\n        if ln == 'stop\\n': save(); sys.exit('agent lost')\n"))
    r = t.start("upgrade", "DEV", resume=r["id"])
    assert r["status"] == "failed" and "agent lost" in errors(r), errors(r)
    aside = [p for p in (tmp / "bk").iterdir() if p.name.startswith(d["id"] + "-")]
    assert [(p / "D1.cmd").read_text() for p in aside] == ["half"] and "create" in (tmp / "bk" / d["id"] / "D1.cmd").read_text()
    script(tmp / "new/bw/6.13/bin/bwadmin", good)
    r = t.start("upgrade", "DEV", resume=r["id"])
    assert r["status"] == "done", errors(r)
    assert len(json.loads((tmp / "new/bw/6.13/state.json").read_text())["domains"]["D1"]["nodes"]) == 2 and len(r["stops"]) == 2


def test_installer_that_cannot_be_chosen_is_refused(live):
    t, s, tmp = live
    begin(t, {**s, "installer_dir": str(tmp / "fake")})
    assert "There is no TIBCOUniversalInstaller" in errors(t.start("upgrade", "DEV"))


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


def test_ten_servers_at_the_same_time(live):
    """Ten old and ten new addresses of this computer, each with its own connection, installer and agent."""
    t, s, tmp = live
    (tmp / "old/bw/6.10/agent").write_text(" ".join(f"old{n}" for n in range(1, 11)))
    log = tmp / "log"
    log.mkdir()
    ids = []
    for n in range(1, 11):
        inst = tmp / f"inst{n}"
        shutil.copytree(tmp / "inst", inst)
        for f in (*inst.rglob("*"),):
            if f.is_file() and str(tmp) in (text := f.read_text()):
                f.write_text(text.replace(f"{tmp}/inst", f"{inst}").replace(f"{tmp}/new", f"{tmp}/new{n}").replace("printf new1", f"printf new{n}"))
        f = inst / "TIBCOUniversalInstaller-lnx-x86-64.bin"
        f.write_text(f.read_text() + f"date +%s.%N > {log}/{n}.start\necho 'Copying files 40%'\nsleep 4\ndate +%s.%N > {log}/{n}.end\n")
        f = inst / "bwagent"
        f.write_text(f.read_text() + f"date +%s.%N > {log}/agent{n}\n")
        at = lambda p: s[p].replace(f"{tmp}/inst", str(inst))  # noqa: E731,B023
        ids.append(t.http.post("/api/servers", json={
            **s, "name": f"DEV {n}", "old_host": f"127.0.0.{n}", "new_host": f"127.0.0.{n + 20}", "old_agent": f"old{n}", "new_agent": f"new{n}",
            "new_home": f"{tmp}/new{n}", **{p: at(p) for p in ("installer_dir", "response_file", "agent_config")}}).json()["id"])
    # The same paths on every server, as in the kit, except that here all servers share one disk.
    assert t.http.post("/api/domains", json={"name": "D1", "env": "DEV", "lead_id": ids[0]}).status_code == 200
    for x in t.http.post("/api/envs/DEV/ssh/test").json():
        assert t.http.post("/api/envs/DEV/ssh/trust", json={"host": x["host"], "fingerprint": x["fingerprint"]}).status_code == 200
    rows = t.http.post("/api/envs/DEV/ssh/test").json()
    assert len(rows) == 20 and all(x["status"] == "ok" for x in rows), rows
    r = t.start("upgrade", "DEV")
    assert r["status"] == "done", errors(r)
    read = lambda f: float((log / f).read_text())  # noqa: E731
    assert max(read(f"{n}.start") for n in range(1, 11)) < min(read(f"{n}.end") for n in range(1, 11)), "all ten were installing at one moment"
    assert all(x["status"] == "ready" for x in t.state()["servers"])
