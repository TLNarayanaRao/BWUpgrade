"""Where commands go: real servers over SSH, or a simulated set of servers."""
import json
import subprocess
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

from .commands import ORA_RIGHTS, short


@dataclass
class Result:
    code: int
    out: str = ""
    err: str = ""

    @property
    def ok(self):
        return self.code == 0


class SshRunner:
    """Runs commands with the computer's own ssh and scp.

    BatchMode means ssh never asks for a password: sign-in uses the person's
    keys or agent, and this tool never sees a secret.
    """
    OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=30"]

    def run(self, cmd, stdin=None):
        if cmd.copy_to:
            argv = ["scp", "-3", *self.OPTS, f"{cmd.host}:{cmd.copy_from}", f"{cmd.copy_to[0]}:{cmd.copy_to[1]}"]
        else:
            argv = ["ssh", *self.OPTS, "--", cmd.host, cmd.shell]
        try:
            p = subprocess.run(argv, input=None if stdin is None else stdin.encode(), capture_output=True,
                               timeout=cmd.timeout, **({} if stdin is not None else {"stdin": subprocess.DEVNULL}))
        except subprocess.TimeoutExpired:
            return Result(124, "", f"No answer after {cmd.timeout} seconds. The command may still be running on "
                                   f"{cmd.host}: check there before you retry.")
        except FileNotFoundError:
            return Result(127, "", f"{argv[0]} is not installed on this computer.")
        return Result(p.returncode, p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace"))


class SimRunner:
    """A pretend estate that reacts to the same commands. Nothing leaves this computer."""

    def __init__(self, store, path, delay=0.25):
        self.store, self.path, self.delay = store, Path(path), delay
        self.lock = threading.RLock()

    # state ---------------------------------------------------------------
    def load(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {"hosts": {}, "nets": {}}

    def save(self, s):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(s))
        tmp.replace(self.path)

    def reset(self):
        """Build the old estate from the inventory: everything installed, every app running."""
        source = self.store.settings()["source_version"]
        s = {"hosts": {}, "nets": {}}
        for sv in self.store.all("servers"):
            s["hosts"][sv["old_host"]] = {
                "installed": [short(source)], "agent": True, "net": f"{sv['env']}:old", "files": {}, "os": "9.4",
                "name": sv["old_agent"]}
            s["hosts"][sv["new_host"]] = {
                "installed": [], "agent": False, "net": None, "os": "10.0", "name": sv["new_agent"],
                "files": {sv["response_file"]: "TIB_ACTIVATION " + sv["new_home"], sv["agent_config"]: "{}"}}
        for d in self.store.all("domains"):
            net = s["nets"].setdefault(f"{d['env']}:old", {})
            nodes = [sv["old_agent"] for sv in self.store.all("servers") if sv["env"] == d["env"]]
            spaces = sorted({a["appspace"] for a in self.store.all("apps") if a["domain_id"] == d["id"]})
            net[d["name"]] = {
                "spaces": {sp: {"running": True, "nodes": nodes} for sp in spaces},
                "apps": {a["name"]: {"version": a["version"], "space": a["appspace"], "ear": a["ear"],
                                     "state": "Running"}
                         for a in self.store.all("apps") if a["domain_id"] == d["id"]}}
        with self.lock:
            self.save(s)

    def add_app(self, a):
        """An imported app is pretended to be running on the old servers."""
        with self.lock:
            s = self.load()
            for side in ("old", "new"):
                d = s["nets"].get(f"{a['env']}:{side}", {}).get(a["domain"])
                if d:
                    nodes = next((v["nodes"] for v in d["spaces"].values()), [])
                    d["spaces"].setdefault(a["appspace"], {"running": True, "nodes": nodes})
                    if side == "old":
                        d["apps"].setdefault(a["name"], {"version": a["version"], "space": a["appspace"],
                                                         "ear": a["ear"], "state": "Running"})
            self.save(s)

    # commands ------------------------------------------------------------
    def run(self, cmd, stdin=None):
        time.sleep(self.delay * {"install": 12, "plugin": 5, "stop_app": 4, "start_app": 4}.get(cmd.kind, 1))
        with self.lock:
            s = self.load()
            fault = self.store.settings().get("sim_fault")
            if fault and fault["kind"] == cmd.kind and fault.get("name") in (
                    None, "", cmd.host, cmd.args.get("app"), cmd.args.get("domain")):
                self.store.set_settings(sim_fault=None)
                return Result(1, "", "Simulated failure, requested on the Settings page.")
            h = s["hosts"].get(cmd.host)
            if h is None:
                return Result(255, "", f"ssh: Could not resolve hostname {cmd.host}")
            r = getattr(self, "do_" + cmd.kind)(s, h, cmd, cmd.args, stdin)
            self.save(s)
            return r

    def _net(self, s, h):
        return s["nets"].setdefault(h["net"], {}) if h["net"] and h["agent"] else None

    def _dom(self, s, h, a):
        net = self._net(s, h)
        if net is None:
            return None, Result(1, "", "TIBCO-BW-ADMIN-PRSTNC-500001: Connection to BWAgent failed.")
        d = net.get(a["domain"])
        return d, None if d else Result(1, "", f"Domain [{a['domain']}] does not exist.")

    def do_facts(self, s, h, c, a, i):
        return Result(0, f"os=rhel\nos_version={h['os']}\nmem_mb=15890\ndisk_mb=48211\n")

    def do_installed(self, s, h, c, a, i):
        return Result(0, "INSTALLED\n" if short(a["version"]) in h["installed"] else "MISSING\n")

    def do_show_agents(self, s, h, c, a, i):
        if not h["agent"]:
            return Result(1, "", "TIBCO-BW-ADMIN-PRSTNC-500001: Connection to BWAgent failed.")
        names = [x["name"] for x in s["hosts"].values() if x["net"] == h["net"] and x["agent"]]
        return Result(0, "Name  State\n" + "".join(f"{n}  Running\n" for n in names))

    def do_network(self, s, h, c, a, i):
        return Result(0, (h["net"] or "").replace(":", "-") + "\n")

    def do_datastore(self, s, h, c, a, i):
        return Result(0, f"{zlib.crc32((h['net'] or '').encode()):08x}\n")

    def do_show_domains(self, s, h, c, a, i):
        net = self._net(s, h)
        if net is None:
            return Result(1, "", "TIBCO-BW-ADMIN-PRSTNC-500001: Connection to BWAgent failed.")
        return Result(0, "Name,Status\n" + "".join(f"{n},InSync\n" for n in net))

    def do_show_appnodes(self, s, h, c, a, i):
        d, err = self._dom(s, h, a)
        if err:
            return err
        return Result(0, "Name,AppSpace,Agent,Status\n" + "".join(
            f"{sp}-node{n+1},{sp},{ag},{'Running' if v['running'] else 'Stopped'}\n"
            for sp, v in d["spaces"].items() for n, ag in enumerate(v["nodes"])))

    def do_show_apps(self, s, h, c, a, i):
        d, err = self._dom(s, h, a)
        if err:
            return err
        one = "Name,Version,AppSpace,Status\n" + "".join(
            f"{n},{v['version']},{v['space']},{v['state']}\n" for n, v in d["apps"].items())
        return Result(0, one * len(a.get("nodes") or [1]))

    def do_sha(self, s, h, c, a, i):
        return Result(0, f"{zlib.crc32(a['path'].rsplit('/', 1)[-1].encode()):08x}\n")

    def do_mkdir(self, s, h, c, a, i):
        return Result(0)

    def do_tar_config(self, s, h, c, a, i):
        return Result(0, "42\n")

    def do_check_response(self, s, h, c, a, i):
        t = h["files"].get(a["path"])
        if t is None:
            return Result(1, "")
        return Result(0, "FILE\nACTIVATION\nHOME\n")

    def do_install(self, s, h, c, a, i):
        h["installed"].append(short(a["version"]))
        return Result(0, "Installation complete.\n")

    def do_db_reach(self, s, h, c, a, i):
        return Result(0, "OPEN\n")

    def do_db_login(self, s, h, c, a, i):
        return Result(0, "\n".join(["ANSWERED", "QUOTA", *sorted(ORA_RIGHTS)]) + "\n")

    def do_oracle_driver(self, s, h, c, a, i):
        return Result(0, "Driver installed.\n")

    def do_missing(self, s, h, c, a, i):
        return Result(0)

    do_pack_tra = do_pack_settings = do_unpack_settings = do_ems_driver = do_shared_jars = do_agent_file = do_missing

    def do_merge_tra(self, s, h, c, a, i):
        return Result(0, "bwappnode.tra KEPT java.heap.size.max\nbwappnode.tra CHECK java.extended.properties\n")

    def do_plugin(self, s, h, c, a, i):
        return Result(0, "Installation complete.\n")

    def do_db_match(self, s, h, c, a, i):
        return Result(0, "DATABASE\nUSER\n")

    def do_enterprise_mode(self, s, h, c, a, i):
        return Result(0)

    def do_configure_agent(self, s, h, c, a, i):
        env = next(x["env"] for x in self.store.all("servers") if x["new_host"] == c.host)
        h["net"] = f"{env}:new"
        return Result(0, "Configuration updated.\n")

    def do_start_agent(self, s, h, c, a, i):
        h["agent"] = True
        return Result(0, "STARTED\n")

    def do_backup_domain(self, s, h, c, a, i):
        d, err = self._dom(s, h, a)
        if err:
            return err
        side = f"/opt/tibco/bw/{short(self.store.settings()['source_version'])}"
        lines = [f"create -agent {h['name']} -home {side}/domains domain {a['domain']}"]
        port = 8060
        for sp, v in d["spaces"].items():
            lines.append(f"create -d {a['domain']} -minNodes 1 appspace {sp}")
            for n, ag in enumerate(v["nodes"]):
                lines.append(f"create -d {a['domain']} -a {sp} -agent {ag} -httpPort {port} appnode {sp}-node{n+1}")
                port += 1
        for n, v in d["apps"].items():
            lines += [f"upload -d {a['domain']} archives/{a['domain']}/{v['ear']}",
                      f"deploy -d {a['domain']} -a {v['space']} {v['ear']}"]
        h["files"][a["path"]] = "\n".join(lines) + "\n"
        return Result(0, "Backup complete.\n")

    def do_read(self, s, h, c, a, i):
        t = h["files"].get(a["path"])
        return Result(0, t) if t is not None else Result(1, "", "No such file or directory")

    def do_write(self, s, h, c, a, i):
        h["files"][a["path"]] = i
        return Result(0)

    def do_pack(self, s, h, c, a, i):
        return Result(0)

    do_unpack = do_pack

    def do_copy(self, s, h, c, a, i):
        if c.copy_to[0] not in s["hosts"]:
            return Result(1, "", f"ssh: Could not resolve hostname {c.copy_to[0]}")
        return Result(0)

    def do_restore_structure(self, s, h, c, a, i):
        net = self._net(s, h)
        if net is None:
            return Result(1, "", "TIBCO-BW-ADMIN-PRSTNC-500001: Connection to BWAgent failed.")
        known = {x["name"] for x in s["hosts"].values() if x["net"] == h["net"] and x["agent"]}
        dom = net.setdefault(a["domain"], {"spaces": {}, "apps": {}})
        for ln in h["files"][a["path"]].splitlines():
            w = ln.split()
            if not w or w[0] != "create":
                continue
            if "-agent" in w and w[w.index("-agent") + 1] not in known:
                return Result(1, "", f"BWAgent [{w[w.index('-agent') + 1]}] is not running.")
            if "appspace" in w:
                dom["spaces"][w[-1]] = {"running": False, "nodes": []}
            elif "appnode" in w:
                dom["spaces"][w[w.index("-a") + 1]]["nodes"].append(w[w.index("-agent") + 1])
        return Result(0, "Restore complete.\n")

    def do_start_appspace(self, s, h, c, a, i):
        d, err = self._dom(s, h, a)
        if err:
            return err
        d["spaces"][a["space"]]["running"] = True
        return Result(0)

    def do_delete_domain(self, s, h, c, a, i):
        d, err = self._dom(s, h, a)
        if err:
            return err
        del s["nets"][h["net"]][a["domain"]]
        return Result(0)

    def do_export_profile(self, s, h, c, a, i):
        return Result(0, f"{a['app']}_default.substvar\n")

    def do_upload(self, s, h, c, a, i):
        return Result(0, "Uploaded.\n")

    def do_deploy(self, s, h, c, a, i):
        d, err = self._dom(s, h, a)
        if err:
            return err
        if a["space"] not in d["spaces"]:
            return Result(1, "", f"AppSpace [{a['space']}] does not exist.")
        d["apps"][a["app"]] = {"version": a["app_version"], "space": a["space"], "ear": a["ear"], "state": "Stopped"}
        return Result(0)

    def do_apply_profile(self, s, h, c, a, i):
        return Result(0)

    def _state(self, s, h, a, state):
        d, err = self._dom(s, h, a)
        if err:
            return err
        if a["app"] not in d["apps"]:
            return Result(1, "", f"Application [{a['app']}] does not exist.")
        d["apps"][a["app"]]["state"] = state
        return Result(0)

    def do_start_app(self, s, h, c, a, i):
        return self._state(s, h, a, "Running")

    def do_stop_app(self, s, h, c, a, i):
        return self._state(s, h, a, "Stopped")
