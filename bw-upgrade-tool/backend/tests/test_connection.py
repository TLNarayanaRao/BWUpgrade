"""Sign-in, trust and lost connections, against a small SSH server inside the test. Most of this also runs on Windows."""
import shutil
import socket
import subprocess
import threading
import time
from types import SimpleNamespace

import paramiko
import pytest

from bwupgrade.commands import Cmd
from bwupgrade.plan import Blocked
from bwupgrade.ssh import SshRunner
from bwupgrade.vault import Vault

BASH = shutil.which("bash") if not shutil.which("cmd.exe") else None
HOST = "127.0.0.1"


class Server(paramiko.ServerInterface):
    def __init__(self, box):
        self.box = box

    def get_allowed_auths(self, _):
        return "password,publickey"

    def check_auth_password(self, user, password):
        self.box.tries += 1
        return paramiko.AUTH_SUCCESSFUL if (user, password) == ("svc", "p w'd") else paramiko.AUTH_FAILED

    def check_auth_publickey(self, user, key):
        return paramiko.AUTH_SUCCESSFUL if key == self.box.key else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, _):
        return paramiko.OPEN_SUCCEEDED

    def check_channel_exec_request(self, chan, command):
        threading.Thread(target=self.box.answer, args=(chan, command.decode()), daemon=True).start()
        return True


class Box:
    """The server. It really runs commands if there is a bash, else it only knows echo and cat."""

    def __init__(self):
        self.tries, self.host_key, self.key, self.files, self.open = 0, paramiko.ECDSAKey.generate(), None, {}, []
        self.sock = socket.create_server((HOST, 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                s, _ = self.sock.accept()
            except OSError:
                return
            t = paramiko.Transport(s)
            t.add_server_key(self.host_key)
            self.open.append(t)
            try:
                t.start_server(event=threading.Event(), server=Server(self))
            except (paramiko.SSHException, EOFError):
                pass

    def answer(self, chan, command):
        time.sleep(0.02)
        given = b""
        while block := chan.recv(65536):
            given += block
        if BASH:
            p = subprocess.run([BASH, "-c", command], input=given, capture_output=True)
            out, err, code = p.stdout, p.stderr, p.returncode
        else:
            out, err, code = b"hello " + given, b"", 0
        try:
            chan.sendall(out)
            chan.sendall_stderr(err)
            chan.send_exit_status(code)
            chan.close()
        except OSError:
            pass

    def drop(self):
        for t in self.open:
            t.close()
        self.open.clear()


@pytest.fixture
def way(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    box = Box()
    cfg = {"user": "svc", "port": box.port, "method": "password", "key_file": "", "run_as": ""}
    server = {"name": "S", "env": "DEV", "old_host": HOST, "new_host": HOST, "old_home": "/tmp", "new_home": "/tmp", "backup_dir": "/tmp"}
    store = SimpleNamespace(all=lambda _: [server], settings=lambda: {"ssh": {"DEV": cfg}})
    vault = Vault(tmp_path)
    vault.set("ssh:DEV", "p w'd")
    r = SshRunner(store, vault, tmp_path, poll=0.05)
    yield SimpleNamespace(run=r, box=box, cfg=cfg, vault=vault, tmp=tmp_path)
    r.forget("DEV")
    box.sock.close()
    box.drop()


def hello(way):
    return way.run.run(Cmd("x", HOST, "echo hello $(cat)" if BASH else "echo"), stdin="you")


def test_server_is_used_only_after_it_is_trusted(way):
    r = hello(way)
    assert r.code == 255 and "not trusted yet" in r.err and way.box.tries == 0, "the password is not sent to an unknown server"
    row = way.run.test("DEV")[0]
    assert row["status"] == "new" and row["fingerprint"].startswith("SHA256:")
    with pytest.raises(Blocked):
        way.run.trust(HOST, "SHA256:other")
    way.run.trust(HOST, row["fingerprint"])
    assert hello(way).out.strip() == "hello you"
    way.box.host_key = paramiko.ECDSAKey.generate()
    way.run.forget("DEV")
    assert "not the one that was accepted" in hello(way).err
    row = way.run.test("DEV")[0]
    assert row["status"] == "changed"
    with pytest.raises(Blocked):
        way.run.trust(HOST, row["fingerprint"])
    way.run.trust(HOST, row["fingerprint"], replace=True)
    assert hello(way).ok


def trusted(way):
    way.run.trust(HOST, way.run.test("DEV")[0]["fingerprint"])


def test_wrong_password_is_sent_once(way):
    trusted(way)
    way.vault.set("ssh:DEV", "wrong")
    assert "did not accept svc" in hello(way).err and "did not accept svc" in hello(way).err and way.box.tries == 1
    way.vault.set("ssh:DEV", "p w'd")
    way.run.forget("DEV")
    assert hello(way).ok


def test_sign_in_with_a_key_that_has_a_passphrase(way):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, Encoding, PrivateFormat
    trusted(way)
    file = way.tmp / "my key"
    file.write_bytes(Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, BestAvailableEncryption(b"open")))
    way.box.key = paramiko.PKey.from_path(file, b"open")
    way.cfg.update(method="key", key_file=str(file))
    way.vault.set("ssh:DEV", "")
    way.run.forget("DEV")
    assert "passphrase" in hello(way).err
    way.vault.set("ssh:DEV", "open")
    assert hello(way).ok
    way.cfg.update(key_file=str(way.tmp / "none"))
    way.run.forget("DEV")
    assert "There is no key file" in hello(way).err


def test_server_that_cannot_be_reached(way):
    way.cfg.update(port=1)
    assert way.run.test("DEV")[0]["status"] == "failed"
    assert "No SSH connection" in hello(way).err


@pytest.mark.skipif(not BASH, reason="needs bash")
def test_long_command_goes_on_when_the_connection_drops(way):
    trusted(way)
    seen, tmp = [], way.tmp
    cmd = Cmd("install", HOST, f"echo x >> {tmp}/starts; echo one; while [ ! -f {tmp}/go ]; do sleep 0.05; done; echo two; exit 7", long=True, timeout=30, writes=True)
    got = []
    th = threading.Thread(target=lambda: got.append(way.run.run(cmd, progress=seen.append)))
    th.start()
    while not any("one" in x for x in seen):
        time.sleep(0.01)
    way.box.drop()
    while not any("Connecting again" in x for x in seen):
        time.sleep(0.01)
    (tmp / "go").touch()
    th.join(20)
    assert (got[0].code, got[0].out) == (7, "one\ntwo\n") and (tmp / "starts").read_text() == "x\n", "started only once"


@pytest.mark.skipif(not BASH, reason="needs bash")
def test_long_command_is_found_again_after_the_tool_stopped(way):
    trusted(way)
    cmd = Cmd("install", HOST, f"echo x >> {way.tmp}/starts; sleep 1.5; echo end", long=True, timeout=0.5, writes=True)
    assert way.run.run(cmd).code == 124
    cmd.timeout = 20
    assert way.run.run(cmd).out == "end\n" and (way.tmp / "starts").read_text() == "x\n"
    assert way.run.run(cmd).ok and (way.tmp / "starts").read_text() == "x\nx\n", "once its result is known, asking again runs it again"


@pytest.mark.skipif(not BASH, reason="needs bash")
def test_copy_and_commands_that_were_cut_off(way):
    trusted(way)
    data = bytes(range(256)) * 9000
    (way.tmp / "a").write_bytes(data)
    r = way.run.run(Cmd("copy", HOST, "", copy_to=(HOST, f"{way.tmp}/b c"), copy_from=f"{way.tmp}/a", writes=True))
    assert r.ok and (way.tmp / "b c").read_bytes() == data
    assert "No such file" in way.run.run(Cmd("copy", HOST, "", copy_to=(HOST, f"{way.tmp}/d"), copy_from="/none", writes=True)).err
    threading.Timer(0.3, way.box.drop).start()
    r = way.run.run(Cmd("x", HOST, "sleep 1", writes=True))
    assert r.code == 255 and "may or may not have run" in r.err
