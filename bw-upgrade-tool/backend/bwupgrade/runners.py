"""A simulated set of servers. ssh.py is its counterpart for real ones."""
import json
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

from .commands import AGENT_KEYS, ORA_RIGHTS, short


# What the samples of TIBCO look like, as far as this tool needs them.
SILENT = '<properties>\n<entry key="acceptLicense">false</entry>\n<entry key="installationRoot">/opt/tibco</entry>\n</properties>\n'
AGENT = "{\n" + "".join(f'{k}: "",\n' for k in AGENT_KEYS) + "}\n"


@dataclass
class Result:
    code: int
    out: str = ""
    err: str = ""

    @property
    def ok(self):
        return self.code == 0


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

    def require(self, env):
        """Real servers need an SSH connection first. Pretend ones do not."""

    def forget(self, env=None):
        """There is no connection to close."""

    def test(self, env, watch):
        cfg = self.store.settings()["ssh"][env]
        ends = [(watch(s[side + "_host"], f"sign in as {cfg['user']}; id -un; date +%s"), cfg["run_as"] or cfg["user"])
                for s in self.store.all("servers") if s["env"] == env for side in ("old", "new")]
        for end, user in ends:
            time.sleep(self.delay * 4 / len(ends))
            end(True, f"{user}\n{int(time.time())}\n")
        return [{"host": s[side + "_host"], "side": side, "server": s["name"], "status": "ok", "detail": "",
                 "user": cfg["run_as"] or cfg["user"]}
                for s in self.store.all("servers") if s["env"] == env for side in ("old", "new")]

    def nodes(self, d):
        """{AppSpace: [AppNode names]} of a domain on the old servers."""
        dom = self.load()["nets"].get(f"{d['env']}:old", {}).get(d["name"], {"spaces": {}})
        return {sp: [f"{sp}-node{n + 1}" for n in range(len(v["nodes"]))] for sp, v in dom["spaces"].items()}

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
    def run(self, cmd, stdin=None, progress=None):
        turns = {"install": 12, "unzip": 4, "plugin": 5, "stop_app": 4, "start_app": 4}.get(cmd.kind, 1)
        # No two servers are equally fast.
        slow = 1 + (sum(map(ord, cmd.host)) % 5) / 8 if cmd.long else 1
        for n in range(turns):
            if progress and cmd.kind in ("install", "plugin"):
                progress(f"Simulated installer: {100 * n // turns}% complete")
            time.sleep(self.delay * slow)
        with self.lock:
            s = self.load()
            fault = self.store.settings().get("sim_fault")
            if fault and fault["kind"] == cmd.kind and fault.get("name") in (
                    None, "", cmd.host, cmd.args.get("app"), cmd.args.get("domain")):
                self.store.set_settings(sim_fault=None)
                self._halfway(s, cmd)
                return Result(1, "", "Simulated failure, requested on the Settings page.")
            h = s["hosts"].get(cmd.host)
            if h is None:
                return Result(255, "", f"ssh: Could not resolve hostname {cmd.host}")
            r = getattr(self, "do_" + cmd.kind)(s, h, cmd, cmd.args, stdin)
            self.save(s)
            return r

    def _halfway(self, s, cmd):
        """A failure in the middle leaves something behind, as it does on a real server."""
        h = s["hosts"].get(cmd.host)
        if h and cmd.kind == "install":
            h["installed"].append(short(cmd.args["version"]))
        elif h and cmd.kind == "restore_structure" and (net := self._net(s, h)) is not None:
            net.setdefault(cmd.args["domain"], {"spaces": {}, "apps": {}})
        self.save(s)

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

    def do_space(self, s, h, c, a, i):
        return Result(0, "need_mb=120\nfree_mb=48211\n")

    def do_installed(self, s, h, c, a, i):
        return Result(0, ("INSTALLED\n" if short(a["version"]) in h["installed"] else "MISSING\n")
                      + ("UNFINISHED\n" if a.get("started") in h["files"] else ""))

    def do_note_start(self, s, h, c, a, i):
        h["files"][a["path"]] = "started"
        return Result(0)

    def do_note_end(self, s, h, c, a, i):
        h["files"].pop(a["path"], None)
        return Result(0)

    def do_job_state(self, s, h, c, a, i):
        return Result(0, "none\n")

    def do_set_aside(self, s, h, c, a, i):
        return Result(0)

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

    def do_read_silent(self, s, h, c, a, i):
        return Result(0, SILENT)

    def do_read_agent(self, s, h, c, a, i):
        return Result(0, AGENT)

    def do_db_reach(self, s, h, c, a, i):
        return Result(0, "OPEN\n")

    def do_db_login(self, s, h, c, a, i):
        return Result(0, "\n".join(["ANSWERED", "QUOTA", *sorted(ORA_RIGHTS)]) + "\n")

    def do_oracle_driver(self, s, h, c, a, i):
        return Result(0, "Driver installed.\n")

    def do_missing(self, s, h, c, a, i):
        return Result(0)

    do_pack_tra = do_pack_settings = do_unpack_settings = do_ems_driver = do_shared_jars = do_agent_file = do_agent_user = do_unzip = do_missing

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
