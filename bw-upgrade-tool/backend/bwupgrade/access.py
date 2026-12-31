"""How the tool gets to the servers, and the settings and passwords it needs to write their files."""
import re
from pathlib import Path

from fastapi import Request
from pydantic import BaseModel, Field

from .console import source_of
from .engine import ENVS
from .plan import Blocked

LOGIN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@\\-]{0,99}$")          # also DOMAIN\name
LINUX_USER = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,31}$")
EMS_URL = re.compile(r"^tcp://[A-Za-z0-9_.-]+(:\d{1,5})?$")


class SshIn(BaseModel):
    user: str
    port: int = Field(22, ge=1, le=65535)
    method: str
    key_file: str = Field("", max_length=300)
    run_as: str = ""
    secret: str = Field("", max_length=300)             # the password, or the passphrase of the key
    everywhere: bool = False


class TrustIn(BaseModel):
    host: str
    fingerprint: str
    replace: bool = False


class AgentIn(BaseModel):
    ems_url: str = Field(max_length=400)
    ems_user: str = Field("", max_length=100)
    ems_password: str = Field("", max_length=200)
    oracle_password: str = Field("", max_length=200)


def need(ok, message):
    if not ok:
        raise Blocked(message)


def add_access(app, store, engine, vault, runner, who, idle, live):
    def servers(env):
        need(env in ENVS, "Unknown environment.")
        return [s for s in store.all("servers") if s["env"] == env]

    @app.put("/api/envs/{env}/ssh")
    def set_ssh(env: str, body: SshIn, request: Request):
        name = who(request)
        servers(env)
        need(LOGIN.match(body.user), "The account name is empty or has characters that are not allowed.")
        need(not body.run_as or LINUX_USER.match(body.run_as), "The user to switch to has characters that are not allowed.")
        need(body.method in ("key", "password"), "Choose a key or a password.")
        need(body.secret.isprintable(), "The password has characters that are not allowed.")
        key = body.key_file.strip().strip('"') if body.method == "key" else ""
        cfg = {**body.model_dump(exclude={"secret", "everywhere"}), "key_file": key}
        saved, envs = store.settings()["ssh"], ENVS if body.everywhere else [env]
        for e in envs:
            idle(e)
        same = saved.get(env) and all(saved[env][k] == cfg[k] for k in ("user", "method", "key_file"))
        secret = body.secret or (vault.get(f"ssh:{env}") if same else "")
        if live:
            need(body.method == "key" or secret, "Enter the password of the account.")
            need(not key or Path(key).is_file(), f"There is no key file {key} on this computer.")
        for e in envs:
            vault.set(f"ssh:{e}", secret)
        store.set_settings(ssh={**saved, **{e: cfg for e in envs}})
        for e in envs:
            runner.forget(e)
        store.log(name, f"Changed the SSH connection for {'every environment' if body.everywhere else env}")
        return {}

    @app.post("/api/envs/{env}/ssh/test")
    def test_ssh(env: str, request: Request):
        name = who(request)
        need(servers(env), f"Add the {env} servers first.")
        idle(env)
        runner.require(env)
        with runner.doing(env=env, title=f"Test the connections to the {env} servers", by=name, **source_of(test_ssh)):
            rows = runner.test(env)
        store.log(name, f"Tested the connections to the {env} servers: {sum(r['status'] == 'ok' for r in rows)} of {len(rows)} work")
        return rows

    @app.post("/api/envs/{env}/ssh/trust")
    def trust(env: str, body: TrustIn, request: Request):
        name = who(request)
        need(any(body.host in (s["old_host"], s["new_host"]) for s in servers(env)), "That server is not in the list.")
        with runner.doing(env=env, title=f"Trust {body.host}", by=name, **source_of(trust)), runner.python("read the host key again and save it", body.host) as box:
            runner.trust(body.host, body.fingerprint, body.replace)
            box["out"] = body.fingerprint
        store.log(name, f"{'Replaced' if body.replace else 'Accepted'} the host key of {body.host}: {body.fingerprint}")
        return {}

    @app.put("/api/envs/{env}/agent")
    def set_agent(env: str, body: AgentIn, request: Request):
        """What the tool needs to write each new server's bwagent file."""
        name = who(request)
        need(not any(s["status"] == "ready" for s in servers(env)),
             f"The new {env} agents already use these settings, so they are fixed.")
        idle(env)
        need(all(EMS_URL.match(u.strip()) for u in body.ems_url.split(",")),
             "The EMS address looks like tcp://host:7222. For ssl, give your own agent settings file on each server.")
        need(body.oracle_password or f"oracle:{env}" in vault.names(), "Enter the password of the Oracle user.")
        need((body.oracle_password + body.ems_password).isprintable(), "A password has characters that are not allowed.")
        for key, text in (("oracle", body.oracle_password), ("ems", body.ems_password)):
            if text:
                vault.set(f"{key}:{env}", text)
        store.set_settings(agents={**store.settings()["agents"],
                                   env: {"ems_url": body.ems_url.strip(), "ems_user": body.ems_user.strip()}})
        engine.redo(env, lambda s: s["key"] == "database" or s["key"].split(":")[-1] in ("configure", "start_agent"))
        store.log(name, f"Changed the agent settings for {env}")
        return {}
