"""Every command the tool can run on a BusinessWorks server.

The preview and the real run both use these builders, so what the person
approves is what is executed. Sources are TIBCO's public 6.13.0 documentation;
SOURCES maps each command to the page it comes from.

Commands are written for Linux servers. Windows servers are not supported yet.
"""
import json
import re
import shlex
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from .plan import StepError

DOCS = "https://docs.tibco.com/pub/activematrix_businessworks/6.13.0/doc/bw-ent-html/"
SOURCES = {
    "backup_domain": DOCS + "administration/backing-up-and-resto.htm",
    "restore_structure": DOCS + "administration/backing-up-and-resto.htm",
    "install": DOCS + "installation/installing-in-silent2.htm",
    "configure_agent": DOCS + "administration/creating-an-agent-ne.htm",
    "enterprise_mode": DOCS + "administration/execution-modes.htm",
    "start_agent": DOCS + "administration/bwagent.htm",
    "stop_app": DOCS + "administration/stopping-an-applicat.htm",
    "start_app": DOCS + "administration/starting-an-applicat.htm",
    "deploy": DOCS + "administration/deploying-an-applica.htm",
    "upload": DOCS + "administration/uploading-an-applica.htm",
    "export_profile": DOCS + "administration/exporting-an-applica.htm",
    "apply_profile": DOCS + "administration/editing-application-.htm",
    "show_apps": DOCS + "administration/viewing-running-appl.htm",
    "delete_domain": DOCS + "administration/deleting-a-domain.htm",
    "start_appspace": DOCS + "administration/starting-an-appspace.htm",
    "plugin": DOCS + "installation/installing-in-silent2.htm",
    "db_login": DOCS + "administration/configuring-bwagent-10.htm",
    "oracle_driver": DOCS + "administration/configuring-bwagent-10.htm",
}

HOST = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,200}$")
NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")
PATH = re.compile(r"^/[A-Za-z0-9_./@+-]{0,400}$")
ORA_USER = re.compile(r"^(C##)?[A-Z][A-Z0-9_]{0,29}$")
ORA_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.]{0,99}$")
ORA_RIGHTS = {"CREATE SESSION", "CREATE SEQUENCE", "CREATE TABLE"}     # the three that TIBCO lists
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
SECRET = re.compile(r"(-(?:ksPwd|sslPwd|password|pwd)\s+)(\S+)|((?:password|passwd|secret|TIB_ACTIVATION)(?:[^=\s]*\s*=|[\"']?\s*:)\s*)(\S+)",
                    re.I)

q = shlex.quote


def mask(text):
    """Hide passwords and licence values before anything is stored or shown."""
    return SECRET.sub(lambda m: (m.group(1) or m.group(3)) + "****", text or "")


@dataclass
class Cmd:
    kind: str
    host: str
    shell: str
    args: dict = field(default_factory=dict)
    timeout: int = 300
    copy_to: tuple = None        # (host, path): copy a file between servers
    copy_from: str = None
    writes: bool = False         # changes something on the server
    long: bool = False           # runs on its own on the server, so that a lost connection does not stop it
    token: str = ""              # tells two long commands with the same text apart

    def view(self):
        text = (f"copy {self.host}:{self.copy_from} {self.copy_to[0]}:{self.copy_to[1]}"
                if self.copy_to else self.shell)
        return {"host": self.host, "command": mask(text), "writes": self.writes,
                "source": SOURCES.get(self.kind)}


def find_in(folder, pattern):
    """Shell text that sets $i to the installer file in a folder, or up to two folders deeper if there is only one."""
    f = q(folder)
    return (f"f=$(find -L {f} -maxdepth 1 -type f -name '{pattern}' | sort); "
            f"[ -n \"$f\" ] || f=$(find -L {f} -maxdepth 3 -type f -name '{pattern}' | sort); "
            f"[ -n \"$f\" ] || {{ echo {q(f'There is no {pattern} in {folder}.')} >&2; exit 3; }}; "
            "[ \"$(echo \"$f\" | sed 's|/[^/]*$||' | sort -u | wc -l)\" = 1 ] || "
            f"{{ echo {q(f'There is more than one TIBCO installer under {folder}. Give the folder of the right one.')} >&2; exit 3; }}; "
            'i=$(echo "$f" | head -1); ')


# --- files that the tool fills in ------------------------------------------

def fill_silent(text, home, activation=""):
    """TIBCO's sample silent file with the new TIBCO home, the accepted licence and the activation in it."""
    parts = re.split(r"(<!--.*?-->)", text, flags=re.S)          # the sample explains itself in comments
    values = {"installationRoot": home, "acceptLicense": "true", **({"TIB_ACTIVATION": activation} if activation else {})}
    for key, value in values.items():
        entry = f'<entry key="{key}">{escape(value)}</entry>'
        rule = re.compile(rf'<entry\s+key="{key}"\s*(?:/>|>.*?</entry>)', re.S)
        seen = 0
        for i in range(0, len(parts), 2):
            parts[i], n = rule.subn(lambda _: entry, parts[i])   # noqa: B023
            seen += n
        if not seen and key != "TIB_ACTIVATION":
            raise StepError(f"TIBCO's sample silent file has no {key} entry, so the tool cannot fill it in. Give your own silent file.")
        if not seen:
            parts[-1] = parts[-1].replace("</properties>", entry + "\n</properties>")
            if entry not in parts[-1]:
                raise StepError("TIBCO's sample silent file does not end as expected. Give your own silent file.")
    return "".join(parts)


AGENT_KEYS = ("membername", "bwagentnetworkname", "dbtype", "dbdriver", "dbconnectionurl", "dbuser", "dbpassword",
              "emsserverurl", "emsusername", "emsuserpassword")


def fill_agent(text, values):
    """TIBCO's bwagent file with these values in it. The other lines stay as they are."""
    for key, value in values.items():
        rule = re.compile(rf'^([ \t]*\{{?[ \t]*"?{key}"?[ \t]*:[ \t]*)("(?:[^"\\]|\\.)*"|[^",}}\r\n]*)', re.I | re.M)
        text, n = rule.subn(lambda m: m.group(1) + (value if value == "true" else json.dumps(value)), text)   # noqa: B023
        if n != 1 and key in AGENT_KEYS:
            raise StepError(f"TIBCO's bwagent file has {n or 'no'} lines for {key}, so the tool cannot fill it in. Give your own agent settings file.")
    return text


def short(version):
    """6.12.0 -> 6.12, the folder name under TIBCO_HOME/bw."""
    return ".".join(version.split(".")[:2])


class Side:
    """One installation: the old one or the new one, on one host."""

    def __init__(self, host, home, version, side):
        self.host, self.home, self.version, self.side = host, home.rstrip("/"), version, side
        self.bw = f"{self.home}/bw/{short(version)}"
        self.bin = f"{self.bw}/bin"

    def cmd(self, kind, shell, writes=False, timeout=300, long=False, **args):
        return Cmd(kind, self.host, shell, {**args, "side": self.side}, timeout, writes=writes, long=long)

    def admin(self, kind, tail, writes=False, timeout=300, long=False, **args):
        return self.cmd(kind, f"cd {q(self.bin)} && ./bwadmin {tail}", writes, timeout, long, **args)

    # --- read-only -------------------------------------------------------
    def facts(self):
        probe = 'd={}; while [ ! -d "$d" ]; do d=$(dirname "$d"); done; '.format(q(self.home))
        return self.cmd("facts", probe +
                        '. /etc/os-release; echo "os=$ID"; echo "os_version=$VERSION_ID"; '
                        'echo "mem_mb=$(awk \'/MemTotal/{print int($2/1024)}\' /proc/meminfo)"; '
                        'echo "disk_mb=$(df -Pm "$d" | awk \'NR==2{print $4}\')"')

    def space(self, domain, folder):
        """Room for the backup of a domain. Its archives are nearly all of its size."""
        return self.cmd("space", 'd={}; while [ ! -d "$d" ]; do d=$(dirname "$d"); done; '.format(q(folder)) +
                        f"n=$(du -sm {q(self.bw + '/domains/' + domain + '/archives')} 2>/dev/null | cut -f1); "
                        'echo "need_mb=${n:-0}"; echo "free_mb=$(df -Pm "$d" | awk \'NR==2{print $4}\')"')

    def installed(self, started=""):
        """started is the note that the tool leaves while an installer runs. If it is still there, the installer did not finish."""
        return self.cmd("installed",
                        f"if [ -x {q(self.bin + '/bwadmin')} ]; then echo INSTALLED; else echo MISSING; fi"
                        + (f"; [ ! -e {q(started)} ] || echo UNFINISHED" if started else ""), version=self.version, started=started)

    def agents(self):
        return self.admin("show_agents", "show agents")

    def network(self):
        return self.cmd("network",
                        f"grep -iE '^bw\\.agent\\.network\\.?name' {q(self.bw + '/config/bwagent.ini')} "
                        "| head -1 | cut -d= -f2-")

    def datastore(self):
        # A fingerprint is enough to tell that two installs share a database. The user counts
        # too: in Oracle, two agent networks can use one database with a user each.
        return self.cmd("datastore",
                        f"grep -iE '^bw\\.agent\\.technology\\.db(ems|ftl)\\.db\\.(connectionURL|userName)' "
                        f"{q(self.bw + '/config/bwagent.ini')} | sort | sha256sum | cut -d' ' -f1")

    def missing(self, paths):
        """Prints each file or folder that cannot be read."""
        return self.cmd("missing", f"for p in {' '.join(q(p) for p in paths)}; do [ -r \"$p\" ] || echo \"$p\"; done")

    def app_status(self, a):
        """The apps of the domain, or of the AppNodes that this app is limited to."""
        nodes = a.get("appnodes")
        if not nodes:
            return self.show("apps", a["domain"])
        return self.cmd("show_apps", f"cd {q(self.bin)} && for n in {' '.join(map(q, nodes))}; do ./bwadmin show -csv "
                        f"-d {q(a['domain'])} -a {q(a['appspace'])} -n \"$n\" apps || exit 1; done",
                        domain=a["domain"], nodes=nodes)

    def show(self, what, domain=None):
        tail = "show -csv " + (f"-d {q(domain)} " if domain else "") + what
        kind = {"apps": "show_apps", "domains": "show_domains", "appnodes": "show_appnodes"}[what]
        return self.admin(kind, tail, domain=domain)

    def sha(self, path):
        return self.cmd("sha", f"sha256sum {q(path)} | cut -d' ' -f1", path=path)

    def read(self, path):
        return self.cmd("read", f"cat {q(path)}", path=path)

    def ear(self, domain, name):
        return f"{self.bw}/domains/{domain}/archives/{name}"

    # --- changes ---------------------------------------------------------
    def mkdir(self, path):
        return self.cmd("mkdir", f"mkdir -p {q(path)} && chmod 700 {q(path)}", True, path=path)

    def note_start(self, path):
        return self.cmd("note_start", f"date > {q(path)}", True, path=path)

    def note_end(self, path):
        return self.cmd("note_end", f"rm -f {q(path)}", True, path=path)

    def set_aside(self, folder):
        """Keep what an earlier backup left there under another name, and start with an empty folder."""
        return self.cmd("set_aside", f"if [ -n \"$(ls -A {q(folder)} 2>/dev/null)\" ]; then n={q(folder)}-$(date +%Y%m%d-%H%M%S) && "
                        f"mv {q(folder)} \"$n\" && echo \"$n\"; fi", True, path=folder)

    def tar_config(self, folder):
        return self.cmd("tar_config",
                        f"umask 077 && tar -czf {q(folder + '/config-before-upgrade.tgz')} "
                        f"-C {q(self.bw)} config && tar -tzf {q(folder + '/config-before-upgrade.tgz')} | wc -l",
                        True, 1800)

    def check_response(self, path):
        return self.cmd("check_response",
                        f"test -r {q(path)} && echo FILE; grep -q TIB_ACTIVATION {q(path)} && echo ACTIVATION; "
                        f"grep -qF {q(self.home)} {q(path)} && echo HOME", path=path)

    def install(self, folder, response, kind="install", name=""):
        return self.cmd(kind, find_in(folder, "TIBCOUniversalInstaller*.bin") + '{ [ -x "$i" ] || chmod u+x "$i"; } && '
                        f'cd "$(dirname "$i")" && "./${{i##*/}}" -silent -V responseFile={q(response)}',
                        True, 7200, True, version=self.version, name=name)

    def unzip(self, archive, folder):
        return self.cmd("unzip", f"mkdir -p {q(folder)} && unzip -qo {q(archive)} -d {q(folder)}", True, 3600, True)

    def read_silent(self, source):
        """TIBCO's own sample of the silent file, from the installer's folder or its zip file."""
        if source.lower().endswith(".zip"):
            return self.cmd("read_silent", f"n=$(unzip -Z1 {q(source)}) || exit 1; "
                            "n=$(echo \"$n\" | grep -E '(^|/)TIBCOUniversalInstaller[^/]*[.]silent$' | head -1); "
                            "[ -n \"$n\" ] || { echo 'There is no TIBCOUniversalInstaller .silent file in this zip file.' >&2; exit 3; }; "
                            f"unzip -p {q(source)} \"$n\"")
        return self.cmd("read_silent", find_in(source, "TIBCOUniversalInstaller*.silent") + 'cat "$i"')

    def read_agent(self):
        """TIBCO's own bwagent file, as the installer left it."""
        return self.cmd("read_agent", f"cat {q(self.bw + '/config/bwagent_db.json')}")

    def agent_user(self, user):
        """TIBCO: a user name with ## cannot come from the bwagent file and goes into bwagent.ini by hand."""
        key = r"bw\.agent\.technology\.dbems\.db\.userName"
        ini = q(self.bw + "/config/bwagent.ini")
        value = user.replace("#", r"\\#")
        return self.cmd("agent_user", f"sed -i -E {q(f's/^({key}[[:space:]]*=).*/' + chr(92) + '1' + value + '/I')} {ini} && "
                        f"{{ grep -qiE {q('^' + key + '=.')} {ini} || echo {q(key.replace(chr(92), '') + '=' + user.replace('#', chr(92) + '#'))} >> {ini}; }}", True, user=user)

    def ems_driver(self, folder):
        return self.cmd("ems_driver", f"cd {q(self.bin)} && ./bwinstall ems-driver "
                        f"-Dzip.location.esc={q(folder.rstrip('/') + '/')}", True, 900)

    def shared_jars(self, folder):
        return self.cmd("shared_jars", f"mkdir -p {q(self.bw + '/system/shared')} && "
                        f"cp {q(folder.rstrip('/'))}/*.jar {q(self.bw + '/system/shared/')}", True)

    def agent_file(self, template, member, network):
        """Copy the prepared bwagent file into the installation, with this server's own names in it."""
        def put(key, value):
            return q(rf's/(^|["[:space:],{{])({key}"?[[:space:]]*:[[:space:]]*)("[^"]*"|[^",}}]*)/\1\2"{value}"/I')
        done = self.agent_json(template)
        has = " && ".join(f"grep -qiF {q(v)} {q(done + '.new')}" for v in (member, network))
        return self.cmd("agent_file",
                        f"umask 077 && sed -E -e {put('membername', member)} -e {put('bwagentnetworkname', network)} "
                        f"{q(template)} > {q(done + '.new')} && {{ {has} || {{ echo 'The file has no membername or "
                        f"bwagentnetworkname line.' >&2; exit 3; }}; }} && mv {q(done + '.new')} {q(done)}", True)

    def agent_json(self, template):
        return f"{self.bw}/config/{template.rsplit('/', 1)[-1]}"

    def enterprise(self):
        return self.admin("enterprise_mode", "mode enterprise", True)

    # --- Oracle ----------------------------------------------------------
    def db_reach(self, db):
        return self.cmd("db_reach", f"timeout 10 bash -c {q(': < /dev/tcp/' + db['host'] + '/' + str(db['port']))} "
                        "2>/dev/null && echo OPEN || echo CLOSED")

    def db_login(self, db, config, by_sid=False):
        """Sign in as the agent's own user and list what it may do. Reads only.

        The password comes from the agent settings file on this server or, without one, from the
        input. It goes to sqlplus through a pipe, so it is in no command line.
        """
        read = (r"""pw=$(sed -nE 's/(^|.*[^[:alnum:]])dbpassword"?[[:space:]]*:[[:space:]]*("([^"]*)"|([^",}[:space:]]+)).*/\3\4/Ip' """ + q(config) + " | head -1) && "
                r"""case "$pw" in ''|'#!'*|*\\*) echo NOPASSWORD; exit 0;; esac && """)
        read = read if config else "IFS= read -r pw; "
        name = "SID" if by_sid else "SERVICE_NAME"
        target = (f"(DESCRIPTION=(ADDRESS=(PROTOCOL=TCP)(HOST={db['host']})(PORT={db['port']}))"
                  f"(CONNECT_DATA=({name}={db['service']})))")
        ask = " ".join(q(x) for x in (
            "select 'ANSWERED' from dual;",
            "select privilege from session_privs;",
            "select 'QUOTA' from user_ts_quotas where max_bytes <> 0 and rownum = 1;",
            "select 'TABLES' from user_tables where rownum = 1;"))
        return self.cmd("db_login", "command -v sqlplus >/dev/null || { echo NOSQLPLUS; exit 0; }; " + read +
                        f"printf '%s\\n' {q('set heading off feedback off define off')} "
                        f"{q('connect ' + db['user'] + '/' + chr(34))}\"$pw\"{q(chr(34) + '@' + target)} {ask} exit "
                        "| sqlplus -s -L /nolog", timeout=120, user=db["user"])

    def oracle_driver(self, jar):
        lib = (f"{self.bw}/config/drivers/shells/jdbc.oracle.runtime/runtime/plugins/"
               "com.tibco.bw.jdbc.datasourcefactory.oracle/lib")
        return self.cmd("oracle_driver", f"cp {q(jar) if jar.endswith('.jar') else q(jar.rstrip('/')) + '/*.jar'} {q(lib + '/')} && cd {q(self.bin)} && ./bwinstall oracle-driver",
                        True, 900)

    def db_match(self, db):
        """Does the new agent point at the database from the settings? Prints words, never the values."""
        def find(name):
            return (rf"tr -d '\\' < {q(self.bw + '/config/bwagent.ini')} | "
                    rf"grep -iE '^bw\.agent\.technology\.db(ems|ftl)\.db\.{name}'")
        return self.cmd("db_match",
                        f"{find('connectionURL')} | grep -iF {q(db['host'])} | grep -qiF {q(db['service'])} && echo DATABASE; "
                        f"{find('userName')} | cut -d= -f2- | tr -d ' ' | grep -qixF {q(db['user'])} && echo USER; true",
                        user=db["user"])

    def configure_agent(self, config):
        return self.admin("configure_agent", f"config -cf {q(config)} agent", True)

    def start_agent(self):
        return self.cmd("start_agent",
                        f"cd {q(self.bin)} && (nohup ./bwagent startagent > ../bwagent-upgrade-tool.log 2>&1 "
                        "< /dev/null &) && echo STARTED", True)

    def backup_domain(self, folder, domain):
        return self.admin("backup_domain", f"backup -s {q(f'{folder}/{domain}.cmd')} domain {q(domain)}",
                          True, 7200, True, domain=domain, path=f"{folder}/{domain}.cmd")

    def write(self, path, note=""):
        return self.cmd("write", f"umask 077 && cat > {q(path)}", True, path=path, note=note)

    def pack(self, folder, archive):
        return self.cmd("pack", f"tar -czf {q(archive)} -C {q(folder)} .", True, 3600, True, path=archive)

    def unpack(self, archive, folder):
        return self.cmd("unpack", f"tar -xzf {q(archive)} -C {q(folder)}", True, 3600, True, path=folder)

    def pack_settings(self, archive):
        """The files that TIBCO's installer carries over by itself when it upgrades in place."""
        return self.cmd("pack_settings", f"umask 077 && cd {q(self.bw + '/config')} && set -- && "
                        f"for f in {' '.join(SETTINGS)}; do [ -f \"$f\" ] && set -- \"$@\" \"$f\"; done; "
                        f"tar -czf {q(archive)} --files-from /dev/null \"$@\" && echo \"$@\"", True, path=archive)

    def unpack_settings(self, archive):
        """Put them in place, and keep the new version's own file as *_orig, as the installer does."""
        return self.cmd("unpack_settings", f"cd {q(self.bw + '/config')} && for f in $(tar -tzf {q(archive)}); do "
                        f"[ ! -f \"$f\" ] || [ -f \"${{f}}_orig\" ] || cp -p \"$f\" \"${{f}}_orig\" || exit 1; done && "
                        f"tar -xzf {q(archive)}", True)

    def pack_tra(self, archive):
        return self.cmd("pack_tra", f"umask 077 && cd {q(self.bin)} && tar -czf {q(archive)} *.tra", True, path=archive)

    def merge_tra(self, archive, folder, old_bw):
        return self.cmd("merge_tra",
                        f"umask 077 && mkdir -p {q(folder)} && tar -xzf {q(archive)} -C {q(folder)} && cd {q(self.bin)} && "
                        f"for f in *.tra; do [ -f {q(folder)}/\"$f\" ] || continue; "
                        f"[ -f \"${{f}}_orig\" ] || cp -p \"$f\" \"${{f}}_orig\" || exit 1; "
                        f"awk -v from={q(old_bw)} -v to={q(self.bw)} -v name=\"$f\" {q(TRA_MERGE)} "
                        f"{q(folder)}/\"$f\" \"${{f}}_orig\" > {q(folder)}/merged && cat {q(folder)}/merged > \"$f\" || exit 1; "
                        f"done 2>&1", True)

    def restore_structure(self, folder, path, domain):
        return self.cmd("restore_structure",
                        f"cd {q(folder)} && {q(self.bin + '/bwadmin')} -f eoe {q(path)}", True, 3600, True,
                        domain=domain, path=path)

    def start_appspace(self, domain, space):
        return self.admin("start_appspace", f"start -d {q(domain)} appspace {q(space)}", True, 900,
                          domain=domain, space=space)

    def delete_domain(self, domain):
        return self.admin("delete_domain", f"delete -force domain {q(domain)}", True, 900, domain=domain)

    def export_profile(self, folder, a):
        return self.cmd("export_profile",
                        f"cd {q(folder)} && {q(self.bin + '/bwadmin')} export -d {q(a['domain'])} "
                        f"-a {q(a['appspace'])} application {q(a['name'])} {q(a['version'])} && "
                        f"ls -1t {q(a['name'])}_*.substvar | head -1", True, 600, app=a["name"])

    def upload(self, domain, path):
        return self.admin("upload", f"upload -d {q(domain)} -replace {q(path)}", True, 900,
                          domain=domain, path=path)

    def deploy(self, a):
        return self.admin("deploy",
                          f"deploy -d {q(a['domain'])} -a {q(a['appspace'])} -startondeploy false {q(a['ear'])}",
                          True, 900, **_app(a))

    def apply_profile(self, a, path):
        return self.admin("apply_profile",
                          f"config -d {q(a['domain'])} -a {q(a['appspace'])} -p {q(path)} application "
                          f"{q(a['name'])} {q(a['version'])}", True, 600, **_app(a))

    def start_app(self, a):
        return self.cmd("start_app", f"cd {q(self.bin)} && {_life('start', a)}", True, 900, **_app(a))

    def stop_app(self, a):
        return self.cmd("stop_app", f"cd {q(self.bin)} && {_life('stop', a)}", True, 900, **_app(a))


def _app(a):
    return {"domain": a["domain"], "space": a["appspace"], "app": a["name"],
            "app_version": a["version"], "ear": a["ear"]}


def _life(verb, a):
    """Start or stop an app everywhere in its AppSpace, or only on the AppNodes it is limited to."""
    return " && ".join(f"./bwadmin {verb} -d {q(a['domain'])} -a {q(a['appspace'])} {on}application {q(a['name'])} {q(a['version'])}"
                       for on in ([f"-n {q(n)} " for n in a.get("appnodes") or []] or [""]))


# Merges changes made in an old .tra file into the new one. Prints one line per setting, by name only,
# because values can be secrets. Memory sizes and added java.property lines are carried over. Any other
# difference may just be the new version's own setting, so it is only listed.
TRA_MERGE = r"""
function key(s) { return s ~ /^[^#=]+=/ ? substr(s, 1, index(s, "=") - 1) : "" }
function moved(s,  i, out) {
  while (from != to && (i = index(s, from))) { out = out substr(s, 1, i - 1) to; s = substr(s, i + length(from)) }
  return out s
}
function say(what, k) { print name, what, k > "/dev/stderr" }
FNR == 1 { file++ }
{ sub(/\r$/, ""); k = key($0) }
file == 1 { if (k != "" && k !~ /TIB_ACTIVATION/) { if (!(k in old)) order[++n] = k; old[k] = moved($0) } next }
k != "" && (k in old) { seen[k] = 1
  if (old[k] != $0) {
    if (k ~ /^java\.(heap|stack)\.size/ && old[k] !~ /\\$/) { print old[k]; say("KEPT", k); next }
    say("CHECK", k) } }
{ print }
END { for (i = 1; i <= n; i++) { k = order[i]; if (k in seen) continue
  if (k ~ /^java\.property\./ && old[k] !~ /\\$/) { print old[k]; say("KEPT", k) } else say("CHECK", k) } }
"""

SETTINGS = ["jaas.login.conf", "realm.properties", "krb5.conf", "mashery.ini", "logback.xml"]


def copy_file(src, src_path, dst, dst_path):
    return Cmd("copy", src.host, "", {"side": src.side, "to_side": dst.side, "path": src_path, "to_path": dst_path},
               1800, copy_to=(dst.host, dst_path), copy_from=src_path, writes=True)


# --- reading bwadmin output ----------------------------------------------

def parse_csv(text):
    """Rows from `bwadmin show -csv`. Banner lines before the header are skipped."""
    import csv
    lines = [ln for ln in (text or "").splitlines() if ln.count(",") >= 1]
    if not lines:
        return []
    head = [h.strip().lower().replace(" ", "") for h in next(csv.reader([lines[0]]))]
    return [dict(zip(head, (c.strip() for c in row))) for row in csv.reader(lines[1:])]


def pick(row, *names):
    for n in names:
        if n in row:
            return row[n]
    return ""


def app_state(text, a):
    """running | stopped | absent | mixed | unknown, for one app version in one AppSpace."""
    rows = parse_csv(text)
    if not rows:
        return "absent" if "," in (text or "") or not (text or "").strip() else "unknown"
    found = []
    for r in rows:
        name = pick(r, "name", "application", "applicationname", "appname")
        version = pick(r, "version", "applicationversion", "appversion")
        space = pick(r, "appspace", "appspacename")
        if name == a["name"] and (not version or version == a["version"]) \
                and (not space or space == a["appspace"]):
            found.append(pick(r, "status", "state", "appstate", "runtimestate").lower())
    if not found:
        return "absent" if any(k in rows[0] for k in ("name", "application", "applicationname", "appname")) \
            else "unknown"
    if len(found) < len(a.get("appnodes") or []):
        return "mixed"
    kinds = {"running" if s.startswith(("running", "started")) else
             "stopped" if s.startswith(("stopped", "deployed", "undeployed")) else "unknown" for s in found}
    return kinds.pop() if len(kinds) == 1 else "mixed"


# --- turning a backup into an empty structure ----------------------------

APP_WORDS = re.compile(r"\b(application|app|archive)\b", re.I)


def structure_only(text, old, new, agents):
    """Rewrite a domain backup so that it builds only the domain, AppSpaces and AppNodes.

    TIBCO's restore brings deployed apps back in their deployed state. With the
    old servers still running, that would run the same apps twice. Apps are left
    out here and moved later, one set at a time.
    """
    kept, dropped, unknown = [], [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            kept.append(raw)
            continue
        verb = line.split()[0].lower()
        if verb in ("upload", "deploy", "start", "stop", "undeploy") or \
                (verb in ("config", "set") and APP_WORDS.search(_unvalued(line))):
            dropped.append(mask(line))
            kept.append("# left out, moved with its team: " + mask(line))
            continue
        if verb not in ("create", "config", "cd", "set", "exit"):
            unknown.append(mask(line))
            kept.append("# not recognised, left out: " + mask(line))
            continue
        line = line.replace(old.bw, new.bw).replace(old.home + "/", new.home + "/")
        line = re.sub(r"(-agent\s+)(\S+)", lambda m: m.group(1) + ",".join(
            agents.get(n.strip("'\""), n) for n in m.group(2).split(",")), line)
        kept.append(line)
    return "\n".join(kept) + "\n", dropped, unknown


def _unvalued(line):
    """Drop option values so that a name such as 'app-space' is not read as a keyword."""
    return re.sub(r"\s-\w+\s+\S+", " ", line)
