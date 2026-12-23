"""Upgrades the servers of one environment, from start to finish, in one run.

This is the file behind the "Upgrade servers" button. It goes through six stages:

  1. Check servers       every old and new server, before anything changes
  2. Back up             each domain and each server's configuration, on the old servers
  3. Oracle database     test the user that the database team created for the new agents
  4. Install             BusinessWorks, then the plug-ins and any hotfix
  5. Connect agents      old configuration files, bwagent file, Oracle and EMS drivers, start
  6. Import domains      each domain's AppSpaces and AppNodes, without apps

A stage starts only when the one before it is done. In stages 1, 2, 4 and 5 up to four
servers run side by side. Each step records its commands, output and status as it runs, and
the screens read that record to show live progress. A run that fails can continue from the
step that failed. The old servers keep running all the time.

The order is the one on TIBCO's page "Upgrading from Version 6.8.x/6.9.x/6.10.0/6.11.0 to
Version 6.12.0"; TIBCO has no page for 6.13.0. How each step is done comes from the scripts
used for 6.6 to 6.10. Steps 1, 3, 4, 5, 6, 9 and 10 of its procedure are mandatory here. Steps 2
and 7 (FTL) and 8 (file or LDAP sign-in for the agent) are not used. That page upgrades in place. Here 6.13 goes on new servers, so nothing
on the old ones is stopped, deleted or moved by this file.
"""
import threading

from .commands import ORA_RIGHTS, copy_file, parse_csv, pick, short, structure_only
from .plan import Blocked, Step, StepError

CHECK, BACKUP, DATABASE, INSTALL, CONNECT, IMPORT = PHASES = [
    "Check servers", "Back up", "Oracle database", "Install", "Connect agents", "Import domains"]

# Linux releases named in TIBCO's readme for each target. 6.12.0 is left out
# because its readme could not be read when this was written.
LISTED_OS = {"6.13.0": {"rhel": ("10",)}}

_settling = threading.Lock()


def _here(store, kind, env):
    return [x for x in store.all(kind) if x["env"] == env]


def check(engine, env):
    """Refuse to start when the list of servers, domains or database details is not complete."""
    servers, domains = _here(engine.store, "servers", env), _here(engine.store, "domains", env)
    if not servers:
        raise Blocked(f"Add the {env} servers first.")
    if not domains:
        raise Blocked(f"Add the {env} domain first, so that it can be imported.")
    if all(x["status"] == "ready" for x in servers + domains):
        raise Blocked(f"Every {env} server is already upgraded.")
    if not engine.store.settings()["databases"].get(env):
        raise Blocked(f"Enter the Oracle details for {env} first.")
    if not engine.store.settings()["installs"].get(env):
        raise Blocked(f"Enter the installation files for {env} first.")


def plan(engine, env, run=None):
    """Every step for this environment. Servers and domains that are ready are left alone."""
    # When a run continues, the plan must match the one recorded, whatever is ready by now.
    keys = {s["key"].split(":")[0] for s in run["steps"]} if run else None
    todo = lambda x: x["id"] in keys if run else x["status"] != "ready"  # noqa: E731
    servers = [s for s in _here(engine.store, "servers", env) if todo(s)]
    domains = [d for d in _here(engine.store, "domains", env) if todo(d)]
    db = engine.store.settings()["databases"].get(env)
    kit = engine.store.settings()["installs"].get(env) or {"network": "", "plugins": [], "ems_dir": "", "jars_dir": ""}
    steps = [x for s in servers for x in _server_steps(engine, s, db, kit)] + [x for d in domains for x in _domain_steps(engine, d)]
    if servers and db:
        steps.append(_database_step(engine, _here(engine.store, "servers", env), db))
    return sorted(steps, key=lambda s: PHASES.index(s.phase))


def settle(store, run):
    """Give each server and domain in this run the status that its own steps show."""
    with _settling:
        for table in ("servers", "domains"):
            for x in store.all(table):
                mine = [s["status"] for s in run["steps"] if s.get("item") == x["id"]]
                if not mine:
                    continue
                status = ("ready" if all(s == "done" for s in mine) else "failed" if "failed" in mine
                          else "running" if run["status"] in ("queued", "running")
                          else "paused" if "done" in mine else "not started")
                if status != x["status"]:
                    store.patch(table, x["id"], status=status)


# --- stage 3: the Oracle database ------------------------------------------

def _database_step(engine, servers, db):
    """The database team creates the user. This makes sure it works before anything is installed."""
    sides = [engine.server_sides(s)[1] for s in servers]
    lead, config = sides[0], servers[0]["agent_config"]

    def test(c):
        closed = [x.host for x in sides if "OPEN" not in c.run(x.db_reach(db)).out.split()]
        if closed:
            raise StepError(f"{db['host']}:{db['port']} cannot be reached from {', '.join(closed)}. Check the firewall.")
        # Only one server signs in, so that a wrong password cannot lock the user.
        res = c.run(lead.db_login(db, config), check=False)
        if "ORA-12514" in res.out + res.err:
            res = c.run(lead.db_login(db, config, by_sid=True), check=False)
        seen = {ln.strip() for ln in res.out.splitlines()}
        if "NOSQLPLUS" in seen:
            c.note(f"sqlplus is not on {lead.host}, so only the connection was tested. "
                   "A wrong password would show when the agent starts.")
            return
        if "NOPASSWORD" in seen:
            raise StepError(f"No usable dbpassword in {config} on {lead.host}.")
        if "ANSWERED" not in seen:
            raise StepError(f"{db['user']} could not sign in to {db['service']} from {lead.host}. "
                            + (res.out + res.err).strip()[-300:])
        gone = sorted(ORA_RIGHTS - seen)
        if not {"QUOTA", "UNLIMITED TABLESPACE"} & seen:
            gone.append("a quota on its tablespace")
        if gone:
            raise StepError(f"Ask the database team to give {db['user']}: {', '.join(gone)}.")
        if "TABLES" in seen:
            c.note(f"{db['user']} already has tables. Make sure that the 6.10 agents do not use this user.")

    return Step("database", f"Test {db['user']} in {db['service']}", test,
                [*(x.db_reach(db) for x in sides), lead.db_login(db, config)], phase=DATABASE)


# --- stages 1, 2, 4 and 5: one server --------------------------------------

def _server_steps(engine, sv, db, kit):
    old, new = engine.server_sides(sv)
    folder = f"{sv['backup_dir'].rstrip('/')}/{sv['id']}"
    kept, tra = f"{folder}/settings.tgz", f"{folder}/tra.tgz"
    target = new.version
    needed = [p for p in (sv["installer_dir"], sv["agent_config"], db and db["driver_jar"], kit["ems_dir"], kit["jars_dir"],
                          *(x for p in kit["plugins"] for x in (p["folder"], p["response"]))) if p]

    def check_old(c):
        if "INSTALLED" not in c.run(old.installed()).out:
            raise StepError(f"BusinessWorks {short(old.version)} was not found in {old.home} on {old.host}.")
        if sv["old_agent"] not in c.run(old.agents()).out.split():
            raise StepError(f"Agent {sv['old_agent']} is not in the list of agents on {old.host}.")

    def check_new(c):
        f = dict(ln.split("=", 1) for ln in c.run(new.facts()).out.replace('"', "").splitlines() if "=" in ln)
        if int(f.get("disk_mb") or 0) < 2048:
            raise StepError(f"{new.host} has {f.get('disk_mb', 'unknown')} MB free. TIBCO asks for at least 2 GB.")
        if int(f.get("mem_mb") or 0) < 3800:
            raise StepError(f"{new.host} has {f.get('mem_mb', 'unknown')} MB of memory. TIBCO asks for at least 4 GB.")
        listed = LISTED_OS.get(target)
        os_, ver = f.get("os", ""), f.get("os_version", "")
        if listed is None:
            c.note(f"Runs {os_} {ver}. Check it against TIBCO's {target} readme.")
        elif ver.split(".")[0] not in listed.get(os_, ()):
            raise StepError(f"{new.host} runs {os_} {ver}. TIBCO's {target} readme lists only Red Hat "
                            "Enterprise Linux 10 among Linux systems.")
        gone = c.run(new.missing(needed)).out.splitlines()
        if gone:
            raise StepError(f"These are missing or cannot be read on {new.host}: {', '.join(gone)}.")
        if "INSTALLED" in c.run(new.installed()).out:
            return
        seen = c.run(new.check_response(sv["response_file"]), check=False).out.split()
        for word, text in (("FILE", "cannot be read"), ("ACTIVATION", "has no TIB_ACTIVATION entry"),
                           ("HOME", f"does not name {new.home}")):
            if word not in seen:
                raise StepError(f"The installer response file {sv['response_file']} on {new.host} {text}.")

    def save_config(c):
        c.run(old.mkdir(folder))
        c.run(old.tar_config(folder))

    def install(c):
        if "INSTALLED" in c.run(new.installed()).out:
            c.note("Already installed, so the installer was not run.")
            return
        c.run(new.install(sv["installer_dir"], sv["response_file"]))
        if "INSTALLED" not in c.run(new.installed()).out:
            raise StepError("The installer finished, but bwadmin is not where it should be.")

    def old_files(c):
        names = c.run(old.pack_settings(kept)).out.split()
        c.run(new.mkdir(folder))
        c.run(copy_file(old, kept, new, kept))
        c.run(new.unpack_settings(kept))
        c.note(f"Brought over: {', '.join(names) or 'nothing, because the old server has none of these files'}. "
               "The new version's own files are kept with _orig at the end.")

    def tra_files(c):
        c.run(old.pack_tra(tra))
        c.run(copy_file(old, tra, new, tra))
        rows = [ln.split(None, 2) for ln in c.run(new.merge_tra(tra, f"{folder}/old-tra", old.bw)).out.splitlines()]
        names = {w: [f"{r[2]} ({r[0]})" for r in rows if len(r) == 3 and r[1] == w] for w in ("KEPT", "CHECK")}
        c.note(f"Kept from the old server: {', '.join(names['KEPT']) or 'nothing'}.")
        if names["CHECK"]:
            c.note(f"Different, not changed. Check by hand: {', '.join(names['CHECK'])}.")

    def configure(c):
        c.run(new.enterprise())
        c.run(new.agent_file(sv["agent_config"], sv["new_agent"], kit["network"]))
        c.run(new.configure_agent(new.agent_json(sv["agent_config"])))
        for what, a, b in (("agent network name", old.network(), new.network()),
                           ("agent database", old.datastore(), new.datastore())):
            x, y = c.run(a).out.strip(), c.run(b).out.strip()
            if not x or not y:
                raise StepError(f"The {what} could not be read on both servers.")
            if x == y:
                raise StepError(f"The old and new servers share the same {what}. Old and new versions cannot "
                                f"be in one agent network. Change {sv['agent_config']} on {new.host}.")
        seen = c.run(new.db_match(db)).out.split()
        if "DATABASE" not in seen or "USER" not in seen:
            raise StepError(f"{sv['agent_config']} on {new.host} does not point at {db['user']} in {db['service']} on {db['host']}.")

    def start(c):
        named = lambda out: sv["new_agent"] in out.split()  # noqa: E731
        res = c.run(new.agents(), check=False)
        if res.ok and named(res.out):
            c.note("The agent is already running.")
            return
        c.run(new.start_agent())
        c.wait(new.agents(), named, f"Agent {sv['new_agent']} did not appear.")

    def step(key, phase, label, fn, preview):
        return Step(f"{sv['id']}:{key}", f"{sv['name']}: {label}", fn, preview, phase=phase, item=sv["id"], lane=sv["id"])

    return [
        step("check_old", CHECK, f"check {old.host}", check_old, [old.installed(), old.agents()]),
        step("check_new", CHECK, f"check {new.host}", check_new,
             [new.facts(), new.missing(needed), new.installed(), new.check_response(sv["response_file"])]),
        step("save_config", BACKUP, "save the old configuration", save_config, [old.mkdir(folder), old.tar_config(folder)]),
        step("install", INSTALL, f"install BusinessWorks {target}", install,
             [new.installed(), new.install(sv["installer_dir"], sv["response_file"])]),
        *[step(f"plugin{i}", INSTALL, f"install {p['name']}", lambda c, p=p: c.run(new.plugin(p)), [new.plugin(p)])
          for i, p in enumerate(kit["plugins"])],
        step("old_files", CONNECT, "bring over the old configuration files", old_files,
             [old.pack_settings(kept), copy_file(old, kept, new, kept), new.unpack_settings(kept)]),
        step("tra_files", CONNECT, "carry over changes in .tra files", tra_files,
             [old.pack_tra(tra), copy_file(old, tra, new, tra), new.merge_tra(tra, f"{folder}/old-tra", old.bw)]),
        *([step("configure", CONNECT, "write its bwagent file and join the new network", configure,
                [new.enterprise(), new.agent_file(sv["agent_config"], sv["new_agent"], kit["network"]),
                 new.configure_agent(new.agent_json(sv["agent_config"])), old.network(), new.network(),
                 old.datastore(), new.datastore(), new.db_match(db)])] if db else []),
        *([step("driver", CONNECT, "install the Oracle driver", lambda c: c.run(new.oracle_driver(db["driver_jar"])),
                [new.oracle_driver(db["driver_jar"])])] if db else []),
        *([step("ems", CONNECT, "install the EMS driver", lambda c: c.run(new.ems_driver(kit["ems_dir"])),
                [new.ems_driver(kit["ems_dir"])])] if kit["ems_dir"] else []),
        *([step("jars", CONNECT, "copy your own jars", lambda c: c.run(new.shared_jars(kit["jars_dir"])),
                [new.shared_jars(kit["jars_dir"])])] if kit["jars_dir"] else []),
        step("start_agent", CONNECT, "start the new agent", start, [new.start_agent(), new.agents()]),
    ]


# --- stages 2 and 6: one domain --------------------------------------------

def _domain_steps(engine, d):
    old, new = engine.sides(d)
    lead = engine.store.get("servers", d["lead_id"])
    folder = f"{lead['backup_dir'].rstrip('/')}/{d['id']}"
    name, cmdfile, pack = d["name"], f"{folder}/{d['name']}.cmd", f"{folder}.tgz"
    built = f"{folder}/{name}-structure.cmd"
    agents = {s["old_agent"]: s["new_agent"] for s in engine.store.all("servers") if s["env"] == d["env"]}
    agents["localhost"] = lead["new_agent"]
    spaces = sorted({a["appspace"] for a in engine.store.all("apps") if a["domain_id"] == d["id"]})

    def nodes(text):
        return sorted((pick(r, "appspace", "appspacename"), pick(r, "name", "appnode", "appnodename"))
                      for r in parse_csv(text))

    def backup(c):
        c.run(old.mkdir(folder))
        c.run(old.backup_domain(folder, name))

    def carry(c):
        c.run(old.pack(folder, pack))
        c.run(new.mkdir(folder))
        c.run(copy_file(old, pack, new, pack))
        if c.run(old.sha(pack)).out.strip() != c.run(new.sha(pack)).out.strip():
            raise StepError("The copied backup is not identical to the original.")
        c.run(new.unpack(pack, folder))

    def structure(c):
        there = [pick(r, "name", "domain", "domainname") for r in parse_csv(c.run(new.show("domains")).out)]
        if name in there:
            raise StepError(f"Domain {name} already exists on the new servers. Remove it with Undo, "
                            "then start again.")
        text = c.run(old.read(cmdfile)).out
        body, dropped, unknown = structure_only(text, old, new, agents)
        if not any(ln.split()[:1] == ["create"] for ln in body.splitlines()):
            raise StepError("The backup has no lines that create a domain. Check the file by hand.")
        c.note(f"{len(dropped)} app lines left out. They move later with their teams.")
        if unknown:
            raise StepError(f"{len(unknown)} lines in the backup were not recognised, so nothing was built. "
                            "First line: " + unknown[0])
        c.run(new.write(built), stdin=body)
        c.run(new.restore_structure(folder, built, name))

    def verify(c):
        a, b = nodes(c.run(old.show("appnodes", name)).out), nodes(c.run(new.show("appnodes", name)).out)
        if not a or a != b:
            missing = [f"{x[0]}/{x[1]}" for x in a if x not in b]
            raise StepError("The new domain does not match the old one."
                            + (f" Missing AppNodes: {', '.join(missing[:8])}." if missing else ""))
        c.note(f"All {len(a)} AppNodes match.")

    def start(c):
        for sp in spaces:
            c.run(new.start_appspace(name, sp))

    def step(key, phase, label, fn, preview):
        return Step(f"{d['id']}:{key}", f"{name}: {label}", fn, preview, phase=phase, item=d["id"])

    return [
        step("backup", BACKUP, "back up the domain", backup, [old.mkdir(folder), old.backup_domain(folder, name)]),
        step("carry", IMPORT, "copy the backup to the new servers", carry,
             [old.pack(folder, pack), new.mkdir(folder), copy_file(old, pack, new, pack), new.unpack(pack, folder)]),
        step("structure", IMPORT, "import the domain without apps", structure,
             [new.show("domains"), new.write(built), new.restore_structure(folder, built, name)]),
        step("verify", IMPORT, "compare AppSpaces and AppNodes", verify,
             [old.show("appnodes", name), new.show("appnodes", name)]),
        step("start_spaces", IMPORT, "start the AppSpaces", start, [new.start_appspace(name, s) for s in spaces]),
    ]
