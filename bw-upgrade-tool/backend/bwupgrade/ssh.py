"""Runs commands on the Linux servers over SSH, from this computer.

Sign-in is with a key or a password, then `sudo su - tibco` (or another user) if that is set up.
A server is used only after a person has accepted its host key. Long commands, such as TIBCO's
installer, run on their own on the server: when the connection drops, they go on, and the tool
connects again and follows them.
"""
import hashlib
import secrets
import shlex
import socket
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import paramiko

from .commands import Cmd
from .plan import Blocked, StepError
from .runners import Result

q = shlex.quote
JOBS = '"$HOME/.bw-upgrade-tool"'
KEEP = 200_000                      # characters of output of a long command


def job_place(cmd):
    """Shell text: where a long command keeps its result, and the question whether it still runs."""
    id_ = hashlib.sha256("\0".join((cmd.host, cmd.token, cmd.shell)).encode()).hexdigest()[:20]
    return f"d={JOBS}/{id_}; ", f'p=$(cat "$d/pid" 2>/dev/null) && grep -q {id_} "/proc/$p/cmdline" 2>/dev/null'


def job_state(cmd):
    """Asks for running, done, failed or none, without starting anything."""
    d, alive = job_place(cmd)
    return Cmd("job_state", cmd.host, d + f'if [ -f "$d/code" ]; then [ "$(cat "$d/code")" = 0 ] && echo done || echo failed; '
               f"elif {alive}; then echo running; else echo none; fi")


class Lost(Exception):
    """The connection ended before the command did."""


class SignIn(Exception):
    """A person has to change something before this server can be used."""


def name_in_known_hosts(host, port):
    return host if port == 22 else f"[{host}]:{port}"


class SshRunner:
    def __init__(self, store, vault, folder, poll=2):
        self.store, self.vault, self.poll = store, vault, poll
        self.known = Path(folder) / "known_hosts"
        self.open, self.locks, self.guard = {}, defaultdict(threading.Lock), threading.Lock()
        self.refused = {}           # env: why its password was refused, so that it is not sent again and again

    # connections ---------------------------------------------------------
    def config(self, host):
        env = next((s["env"] for s in self.store.all("servers") if host in (s["old_host"], s["new_host"])), None)
        cfg = self.store.settings()["ssh"].get(env)
        if not cfg:
            raise SignIn(f"Set up the SSH connection for {env or host} on its Servers tab first.")
        user, _, name = host.rpartition("@")
        return {**cfg, "env": env, "host": name, "user": user or cfg["user"]}

    def require(self, env):
        if not self.store.settings()["ssh"].get(env):
            raise Blocked(f"Set up the SSH connection for {env} first.")

    def forget(self, env=None):
        """Close every connection and use the settings as they are now."""
        self.refused.pop(env, None)
        with self.guard:
            old, self.open = self.open, {}
        for c in old.values():
            c.close()

    def _client(self, host):
        with self.guard:
            lock = self.locks[host]
        with lock:
            c = self.open.get(host)
            if c and c.get_transport() and c.get_transport().is_active():
                return c
            c = self._connect(host)
            self.open[host] = c
            return c

    def _connect(self, host):
        cfg = self.config(host)
        if cfg["env"] in self.refused:
            raise SignIn(self.refused[cfg["env"]])
        try:
            secret = self.vault.get(f"ssh:{cfg['env']}")
        except StepError as e:
            raise SignIn(str(e)) from None
        if cfg["method"] == "password":
            how = {"password": secret, "look_for_keys": False, "allow_agent": False}
        else:
            how = {"passphrase": secret or None, "key_filename": cfg["key_file"] or None,
                   "look_for_keys": not cfg["key_file"], "allow_agent": not cfg["key_file"]}
        c = paramiko.SSHClient()
        if self.known.exists():
            c.load_host_keys(str(self.known))
        c.set_missing_host_key_policy(_Unknown())
        try:
            c.connect(cfg["host"], cfg["port"], cfg["user"], timeout=15, banner_timeout=30, auth_timeout=30, **how)
        except SignIn:
            c.close()
            raise
        except paramiko.BadHostKeyException:
            raise SignIn(f"The host key of {host} is not the one that was accepted. Choose Test the connections on the "
                         "Servers tab, and ask your Linux team whether this server was rebuilt.") from None
        except paramiko.PasswordRequiredException:
            raise SignIn(f"The key file {cfg['key_file']} has a passphrase. Enter it in the SSH connection.") from None
        except paramiko.AuthenticationException:
            text = (f"{host} did not accept {cfg['user']} with this {cfg['method']}. Correct it in the SSH connection "
                    f"of {cfg['env']}.")
            if cfg["method"] == "password":       # repeating a wrong password can lock the account
                self.refused[cfg["env"]] = text
            raise SignIn(text) from None
        except (socket.gaierror, UnicodeError):
            raise SignIn(f"This computer cannot find a server named {cfg['host']}.") from None
        except FileNotFoundError:
            raise SignIn(f"There is no key file {cfg['key_file']} on this computer.") from None
        except (paramiko.SSHException, OSError, EOFError, ValueError) as e:
            c.close()
            raise Lost(f"No SSH connection to {cfg['host']} on port {cfg['port']}: {str(e) or type(e).__name__}") from None
        c.get_transport().set_keepalive(15)
        return c

    # one command ---------------------------------------------------------
    def _begin(self, host, shell):
        """Start a command. Returns its channel, and the mark after which its own output begins."""
        user = self.config(host)["run_as"]
        try:
            chan = self._client(host).get_transport().open_session(timeout=30)
            if not user:
                chan.exec_command("bash -c " + q(shell))
                return chan, b""
            # Exactly this command, because sudo rules often allow nothing else. The new shell reads one line from
            # the input and becomes the command, so the rest of the input is left for the command itself.
            mark = "bwu-" + secrets.token_hex(8)
            chan.exec_command(f"sudo -n su - {user}")
            try:
                chan.sendall(f"echo {mark}; echo {mark} >&2; exec bash -c {q(shell)}\n".encode())
            except OSError:
                pass                # sudo said no already. _finish reads why.
            return chan, mark.encode() + b"\n"
        except (paramiko.SSHException, OSError, EOFError) as e:
            raise Lost(str(e) or "The connection ended.") from None

    def _finish(self, host, chan, mark, timeout, stdin=None, progress=None):
        told = 0
        out, err, end, quiet = bytearray(), bytearray(), time.monotonic() + timeout, None
        try:
            if stdin:
                chan.sendall(stdin)
            chan.shutdown_write()
        except OSError:
            pass                    # the command ended without reading everything
        while True:
            got = False
            while chan.recv_ready():
                out += chan.recv(65536)
                got = True
            while chan.recv_stderr_ready():
                err += chan.recv_stderr(65536)
                got = True
            if got:
                if progress and time.monotonic() - told > .4 and (not mark or mark in out):
                    told = time.monotonic()
                    progress((out.split(mark, 1)[1] if mark else out).decode(errors="replace"))
                continue
            if chan.exit_status_ready():
                quiet = quiet or time.monotonic()
                # A program left running in the background can hold the output open. Do not wait for it.
                if chan.eof_received or time.monotonic() - quiet > 2:
                    break
            elif chan.closed or not chan.get_transport().is_active():
                break
            if time.monotonic() > end:
                chan.close()
                raise TimeoutError
            time.sleep(0.02)
        code = chan.exit_status if chan.exit_status_ready() else -1
        chan.close()
        if code == -1:
            raise Lost("The connection ended.")
        if mark:
            if mark not in out:
                why = err.decode(errors="replace").strip()
                raise SignIn(f"{host}: could not switch to {self.config(host)['run_as']} with sudo su. {why}".strip())
            out, err = out.split(mark, 1)[1], err.split(mark, 1)[-1]
        return code, bytes(out), bytes(err)

    def _exec(self, host, shell, stdin=None, timeout=300, progress=None):
        return self._finish(host, *self._begin(host, shell), timeout, stdin, progress)

    def run(self, cmd, stdin=None, progress=None):
        try:
            if cmd.copy_to:
                return self._copy(cmd)
            if cmd.long:
                return self._job(cmd, progress)
            data = None if stdin is None else stdin.encode()
            try:
                r = self._exec(cmd.host, cmd.shell, data, cmd.timeout, progress)
            except Lost:
                if cmd.writes:
                    raise
                r = self._exec(cmd.host, cmd.shell, data, cmd.timeout, progress)      # reading twice does no harm
            return Result(r[0], r[1].decode(errors="replace"), r[2].decode(errors="replace"))
        except SignIn as e:
            return Result(255, "", str(e))
        except Lost as e:
            return Result(255, "", f"{e} " + (f"This command may or may not have run on {cmd.host}: check there before "
                                              "you go on." if cmd.writes else f"{cmd.host} did not answer."))
        except TimeoutError:
            return Result(124, "", f"No answer after {cmd.timeout} seconds. The command may still be running on "
                                   f"{cmd.host}: check there before you retry.")

    def _copy(self, cmd):
        """From one server to the other, through this computer. Nothing is kept here."""
        to, path = cmd.copy_to
        part = path + ".part"
        src, skip = self._begin(cmd.host, f"cat {q(cmd.copy_from)}")
        dst, mark = self._begin(to, f"umask 077 && cat > {q(part)}")
        src.settimeout(120)
        dst.settimeout(120)
        src.shutdown_write()
        head = b""
        try:
            while block := src.recv(262144):
                if skip:                             # what tibco's profile prints is not part of the file
                    head += block
                    if skip not in head:
                        continue
                    block, skip = head.split(skip, 1)[1], b""
                dst.sendall(block)
        except OSError as e:                         # a time-out, or a server that closed the connection
            src.close()
            dst.close()
            raise Lost(f"The copy stopped: {str(e) or 'no data for two minutes'}.") from None
        if skip:
            dst.close()
            self._finish(cmd.host, src, b"never", 30)
        code, _, err = self._finish(cmd.host, src, b"", 60)
        if code == 0:
            code, _, err = self._finish(to, dst, mark, cmd.timeout)
        else:
            dst.close()
        if code == 0:
            code, _, err = self._exec(to, f"mv {q(part)} {q(path)}")
        return Result(code, "", err.decode(errors="replace"))

    # long commands -------------------------------------------------------
    def _job(self, cmd, progress):
        """Start the command on its own on the server, then follow it. Asking again finds the same one."""
        d, alive = job_place(cmd)
        begin = (d + 'umask 077; if [ "$(cat "$d/code" 2>/dev/null)" = 0 ]; then exit 0; fi; '
                 f'if [ ! -f "$d/code" ] && {alive}; then exit 0; fi; '
                 'rm -rf "$d"; mkdir -p "$d" && cat > "$d/run" || exit 1; '
                 "setsid nohup bash -c 'echo $$ > \"$0/pid\"; umask 022; bash \"$0/run\" > \"$0/out\" 2>&1; echo $? > \"$0/new\"; "
                 "mv \"$0/new\" \"$0/code\"' \"$d\" > /dev/null 2>&1 < /dev/null & "
                 + d + 'for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do [ -s "$d/pid" ] && exit 0; sleep 0.2; done; '
                 "echo 'The command did not start.' >&2; exit 1")
        look = d + f'if [ -f "$d/code" ]; then cat "$d/code"; elif {alive}; then echo running; else echo gone; fi; '
        end, text, at, started, lost = time.monotonic() + cmd.timeout, "", 1, False, False
        while time.monotonic() < end:
            try:
                if not started:
                    code, _, err = self._exec(cmd.host, begin, cmd.shell.encode(), 60)
                    if code:
                        return Result(code, "", err.decode(errors="replace"))
                    started = True
                code, out, _ = self._exec(cmd.host, look + f'tail -c +{at} "$d/out" 2>/dev/null | head -c 60000', timeout=60)
                state, _, more = out.partition(b"\n")
                at += len(more)
                text = (text + more.decode(errors="replace"))[-KEEP:]
                if progress and (more or lost):
                    progress(text)
                lost = False
                if len(more) == 60000:
                    continue
                if state == b"gone":
                    # It may have ended between the two questions, so ask once more before giving up.
                    code, out, _ = self._exec(cmd.host, look, timeout=60)
                    if out.strip() == b"gone":
                        return Result(1, text, f"The command stopped on {cmd.host} without a result. Was the server restarted?")
                elif state != b"running":
                    self._exec(cmd.host, d + 'rm -rf "$d"', timeout=60)
                    return Result(int(state), text)
            except (Lost, TimeoutError):
                if progress and not lost:
                    progress(text + f"\n[The connection to {cmd.host} was lost. The command goes on there. Connecting again.]\n")
                lost = True
                with self.guard:
                    old = self.open.pop(cmd.host, None)
                if old:
                    old.close()
            time.sleep(self.poll)
        return Result(124, text, f"Not finished after {cmd.timeout // 60} minutes. "
                      + (f"It may still be running on {cmd.host}. Continue later, and the tool will follow it again."
                         if started else f"{cmd.host} could not be reached."))

    # testing and trusting ------------------------------------------------
    def host_key(self, host):
        cfg = self.config(host)
        try:
            with socket.create_connection((cfg["host"], cfg["port"]), 15) as s:
                t = paramiko.Transport(s)
                try:
                    t.start_client(timeout=15)
                    return t.get_remote_server_key()
                finally:
                    t.close()
        except (socket.gaierror, UnicodeError):
            raise SignIn(f"This computer cannot find a server named {cfg['host']}.") from None
        except (paramiko.SSHException, OSError, EOFError) as e:
            raise SignIn(f"No SSH connection on port {cfg['port']}: {str(e) or type(e).__name__}") from None

    def _accepted(self, host):
        cfg = self.config(host)
        keys = paramiko.HostKeys(str(self.known) if self.known.exists() else None)
        return keys, name_in_known_hosts(cfg["host"], cfg["port"])

    def trust(self, host, fingerprint, replace=False):
        """Accept the host key that the person has just looked at."""
        key = self.host_key(host)
        if key.fingerprint != fingerprint:
            raise Blocked(f"{host} now shows another host key. Test the connections again.")
        with self.guard:
            keys, name = self._accepted(host)
            if keys.lookup(name):
                if not replace:
                    raise Blocked(f"Another host key was accepted for {host} before.")
                del keys[name]
            keys.add(name, key.get_name(), key)
            keys.save(str(self.known))

    def test(self, env, watch=lambda host, text: lambda *_: None):
        """Sign in to every server of an environment and look around. Changes nothing. watch shows each one live."""
        self.forget(env)
        jobs = [(side, s) for s in self.store.all("servers") if s["env"] == env for side in ("old", "new")]

        def one(job):
            side, s = job
            host = s[side + "_host"]
            places = " ".join(map(q, (s[side + "_home"], s["backup_dir"])))
            end = watch(host, f"read the host key, sign in, then: id -un; date +%s; can this user write in {places}")
            r = look(side, s, host)
            end(r["status"] == "ok", r.get("user", ""), r["detail"] or {"new": "This host key is not trusted yet.", "changed": "The host key changed."}.get(r["status"], ""))
            return r

        def look(side, s, host):
            row = {"host": host, "side": side, "server": s["name"], "status": "failed", "detail": ""}
            try:
                key = self.host_key(host)
                keys, name = self._accepted(host)
                old = keys.lookup(name)
                if not old or key.get_name() not in old or old[key.get_name()] != key:
                    return {**row, "status": "changed" if old else "new", "fingerprint": key.fingerprint}
                places = [s[side + "_home"], s["backup_dir"]]
                code, out, err = self._exec(host, "id -un; date +%s; for p in " + " ".join(map(q, places)) +
                                            '; do d=$p; while [ ! -e "$d" ]; do d=$(dirname "$d"); done; [ -w "$d" ] || echo "$p"; done',
                                            timeout=60)
                got = out.decode(errors="replace").split("\n")
                row.update(user=got[0], clock=int(got[1]) - time.time())
                locked = [p for p in got[2:] if p and not (side == "old" and p == s["old_home"])]
                if locked:
                    return {**row, "detail": f"{got[0]} cannot write in {' or '.join(locked)}."}
                return {**row, "status": "ok"}
            except TimeoutError:
                return {**row, "detail": "Signed in, but there was no answer within a minute."}
            except (SignIn, Lost, ValueError, IndexError) as e:
                return {**row, "detail": str(e)}

        # The first server goes alone, so that a wrong password is sent only once.
        rows = [one(j) for j in jobs[:1]]
        with ThreadPoolExecutor(max_workers=20) as pool:
            rows += pool.map(one, jobs[1:])
        clocks = sorted(r["clock"] for r in rows if "clock" in r)
        for r in rows:
            off = round(r.pop("clock", 0) - clocks[len(clocks) // 2]) if clocks and "clock" in r else 0
            if r["side"] == "new" and abs(off) > 5 and r["status"] == "ok":
                r["detail"] = f"Its clock is {abs(off)} seconds {'ahead of' if off > 0 else 'behind'} the other servers. TIBCO asks for the same time on all of them."
        return rows


class _Unknown(paramiko.MissingHostKeyPolicy):
    def missing_host_key(self, client, hostname, key):
        raise SignIn(f"{hostname} is not trusted yet. Choose Test the connections on the Servers tab.")
