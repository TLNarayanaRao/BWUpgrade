"""Sample estate for simulation: 19 server pairs and the same apps in each environment."""
from datetime import datetime, timedelta, timezone

COUNTS = {"DEV": 1, "QA": 4, "Pre-prod": 4, "Prod": 10}
TEAMS = {
    "Merch": ["merch.pricing", "merch.item-master", "merch.promotions"],
    "Customer": ["customer.profile", "customer.loyalty", "customer.notifications"],
    "Supply chain": ["supply.inventory", "supply.shipments", "supply.purchase-orders", "supply.warehouse"],
}


FILES = "/opt/tibco/tmp/installs/bw6_13"          # the layout that the 6.10 scripts used


def sample_install(env):
    return {"network": f"BW613Network_{env.upper().replace('-', '')}",
            "plugins": [{"name": n, "folder": f"{FILES}/{d}", "response": f"{FILES}/{d}/{r}"} for n, d, r in (
                ("Google Cloud Pub/Sub plug-in", "gcp", "SilentFile.silent"), ("AMQP plug-in", "amqp", "SilentFile.silent"),
                ("SAP plug-in", "sap", "SapSilentFile.silent"))],
            "ems_dir": f"{FILES}/dependencies/JMS", "jars_dir": f"{FILES}/Customjars", "accept_license": True}


def complete_sample(store, vault):
    """The sign-in and agent settings of the simulation. Records from an earlier release do not have them."""
    s = store.settings()
    ssh = {"user": "svc-bwupgrade", "port": 22, "method": "password", "key_file": "", "run_as": "tibco"}
    store.set_settings(ssh={**{e: ssh for e in COUNTS}, **s["ssh"]}, agents={**{
        e: {"ems_url": f"tcp://ems-{e.lower().replace('-', '')}:7222", "ems_user": "bwagent"} for e in COUNTS}, **s["agents"]})
    there = vault.names()
    for name in (f"{kind}:{e}" for kind in ("ssh", "oracle", "ems", "activation") for e in COUNTS):
        if name not in there:
            vault.set(name, "simulated")


def sample_database(env):
    tag = env.upper().replace("-", "")
    return {"host": f"oradb-{tag.lower()}", "port": 1521, "service": f"BW{tag}", "user": f"BWADMIN613_{tag}",
            "driver_jar": f"{FILES}/dependencies/oraclejar"}


def seed(store):
    store.clear()
    store.set_settings(databases={env: sample_database(env) for env in COUNTS},
                       installs={env: sample_install(env) for env in COUNTS})
    for env, count in COUNTS.items():
        tag = env.lower().replace("-", "")
        first = None
        for n in range(1, count + 1):
            sv = store.put("servers", {
                "name": f"{env} {n}", "env": env, "status": "not started",
                "old_host": f"bw610-{tag}-{n:02}", "new_host": f"bwnew-{tag}-{n:02}",
                "old_home": "/opt/tibco/esb", "new_home": "/opt/tibco/esb",
                "old_agent": f"{tag}-old-{n:02}", "new_agent": f"{tag}-new-{n:02}",
                "backup_dir": "/opt/tibco/tmp/BackupDomain", "installer_dir": f"{FILES}/bw",
                "response_file": "",
                "agent_config": ""})
            first = first or sv
        dom = store.put("domains", {"name": f"Retail-{tag.upper()}", "env": env, "lead_id": first["id"],
                                    "status": "not started"})
        for team, names in TEAMS.items():
            for name in names:
                store.put("apps", {
                    "name": name, "version": "1.0", "ear": f"{name}_1.0.0.ear", "team": team, "env": env,
                    "domain_id": dom["id"], "domain": dom["name"], "appspace": team.replace(" ", "") + "Space",
                    "state": "on old", "note": ""})
    start = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(days=7)
    for i, team in enumerate(TEAMS):
        store.put("waves", {
            "name": f"{team} apps", "team": team, "env": "DEV", "status": "planned", "note": "",
            "planned_at": (start + timedelta(days=i)).isoformat(), "auto_start": False,
            "app_ids": [a["id"] for a in store.all("apps") if a["env"] == "DEV" and a["team"] == team]})
