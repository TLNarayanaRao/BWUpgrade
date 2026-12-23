# TIBCO AMX BusinessWorks Interactive Automated Upgrade tool

Moves TIBCO ActiveMatrix BusinessWorks 6.10 to a newer version in two phases:

1. **Servers.** One button upgrades every server in an environment: checks, backup, Oracle user test, installation, agents and domain import. The order is DEV, QA, Pre-prod, Prod, and each environment is signed off before the next one opens.
2. **Apps.** Move one delivery team's apps at a time on a planned date. Each app stops on the old servers before it starts on the new ones. If it does not start, it goes back.

The backend is Python (FastAPI, SQLite). The screens are React.

**Status: tested in simulation only. It has not run against a real BusinessWorks server.** See "Not confirmed yet" below before you use `--live`.

## Run it

You need Python 3.11 or newer. The screens are already built.

Windows:

    cd backend
    py -m venv .venv
    .venv\Scripts\pip install -r requirements.txt
    .venv\Scripts\python run.py

Mac or Linux:

    cd backend
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python run.py

Open http://127.0.0.1:8610. It starts with 19 pretend server pairs and 40 pretend apps. No real server is contacted.

The tool opens on a home page that explains it and leads to each environment. Each environment has its own page: DEV, QA, Pre-prod and Prod. Try this on the DEV page: enter your name, then follow the Next step button at the top. It takes you through upgrading the DEV server, signing off DEV, and preparing and moving the Merch apps. On the Settings page you can make a step fail to see the recovery.

## The server upgrade

`backend/bwupgrade/server_upgrade.py` holds all of it. The "Upgrade servers" button on each environment's Servers tab runs its six stages and shows live progress:

| Stage | What it does |
|---|---|
| Check servers | Checks every old and new server before anything changes |
| Back up | Backs up each domain and each server's configuration |
| Oracle database | Tests the user that your database team created: connection from every new server, sign-in, rights and quota |
| Install | Installs BusinessWorks, then your plug-ins and hotfix |
| Connect agents | Brings over the old configuration files, writes each server's bwagent file, installs the Oracle and EMS drivers and your own jars, then starts the agent |
| Import domains | Imports AppSpaces and AppNodes, without apps |

A stage starts only when the one before it is done. Up to four servers run side by side. If a step fails, fix the cause and choose "Continue the upgrade". Finished steps are kept.

In simulation, DEV, QA and Pre-prod start with one click. Prod asks you to type Prod. With `--live`, the tool always shows every command first.

## TIBCO's steps, in order

The order follows TIBCO's page [Upgrading from Version 6.8.x/6.9.x/6.10.0/6.11.0 to Version 6.12.0](https://docs.tibco.com/pub/activematrix_businessworks/6.13.0/doc/bw-ent-html/installation/upgrading-from-6.11.0-to-6.12.0.htm). TIBCO has no such page for 6.13.0. The page upgrades in place, so some steps differ on separate servers.

| TIBCO's step | In this tool |
|---|---|
| Stop everything that runs | Not done. Apps stop later, one delivery team at a time. |
| Back up the domains | Back up stage |
| Delete the domains, stop the agent | Not done. The 6.10 servers keep running. |
| 1. Install the software | Install stage, in a new folder on the new server |
| Part of 1: the installer copies old configuration files | Connect agents stage. `jaas.login.conf`, `realm.properties`, `krb5.conf`, `mashery.ini` and `logback.xml` come from the old server. The new version's own file is kept with `_orig` at the end. |
| 3. Copy changes made by hand, such as in `.tra` files | Connect agents stage, for the `.tra` files in the `bin` folder. Memory sizes and added `java.property` lines are carried over. Other differences are listed by name for you to check, because they may be the new version's own settings. `.tra` files of single AppSpaces and AppNodes are not compared. |
| 4. Update `bwagent.ini` with `bwadmin config -cf` | Connect agents stage |
| 5 and 6. Install JDBC drivers, then EMS client libraries | Connect agents stage |
| 2, 7, 8 and the rest: FTL steps, LDAP or file sign-in for the agent's REST API, Business Studio steps | Left out, because this setup does not use them |
| 9. Start the agent | Connect agents stage, last step |
| 10. Edit the backup file, then restore the domains | Import domains stage. Apps are left out and move later with their teams. |

If an AppNode uses HTTPS, TIBCO says to set up the agent for HTTPS before the restore. The tool does not do that.

## What came from the 6.6 to 6.10 scripts

| Script step | In this tool |
|---|---|
| `DomainBackup.py` backs up the domain with its archives | Back up stage, same command |
| `TibcoUpgradeScript.py` installs BusinessWorks, plug-ins and hotfix | Install stage, same order. A failed install now stops the upgrade. |
| Oracle jars, EMS and Oracle drivers, custom jars | Connect agents stage |
| Copies `bwagent_db.json` and runs `bwadmin config` | Connect agents stage. The tool also sets `membername` and `bwagentnetworkname` for each server. |
| `UberApps_P02.py` starts apps on one AppNode | App moves, with the optional `appnode` column. Stopping works the same way. |
| Deletes the old domain, removes old plug-ins, moves the old folder | Left out. 6.13 goes on new servers, and the old ones keep running. |

## Target version

The target is 6.13.0. You can change it in Settings before the first server is started.

- **No published steps.** TIBCO's upgrade pages stop at 6.12.0. For 6.13.0 this tool follows the 6.12.0 steps, going straight from 6.10. Prove that on DEV first, and ask TIBCO to confirm it.
- **Production.** TIBCO's 6.13.0 release notes call it a Tech Preview that may not be deployed in production. An activation key makes the software start. It does not by itself show that production use is allowed. Prod stays closed until you record TIBCO's written confirmation in Settings.
- **Operating system.** Among Linux systems, TIBCO's 6.13.0 readme lists only Red Hat Enterprise Linux 10. The tool refuses a new server that runs anything else.

## Real servers

`python run.py --live` starts with an empty list and keeps its records apart from the simulation. It needs:

- Linux BusinessWorks servers. Windows servers are not supported yet.
- `ssh` and `scp` on this computer, with key sign-in to every old and new server. The tool never asks for a password. Host keys must already be accepted.
- Old and new installations on different hosts.
- On each new server: the unpacked TIBCO installer, a silent response file with `TIB_ACTIVATION` and the new TIBCO home, and an agent settings file (`bwagent_db.json`) with its own network name, the new Oracle user (`dbuser`) and its password (`dbpassword`).
- On each new server: the plug-in and hotfix installers with their silent files, the Oracle driver jar, the EMS client folder and any jars of your own. List them under Installation files on the Servers tab. The check stage stops if one is missing.
- One Oracle user per environment, created by your database team before the upgrade. It must be new, not the one that 6.10 uses. It needs `CREATE SESSION`, `CREATE SEQUENCE` and `CREATE TABLE`, and a quota on its default tablespace. Every new server must be able to reach the database port.
- Optional: `sqlplus` on the first new server. With it, the tool signs in as that user before it installs anything. The password is read from the agent settings file on that server and stays there.

Then add the servers, domains and Oracle details on each environment's Servers tab, choose "Read apps" on each domain, and set the teams on the Apps tab. You can also import a CSV file: `apps-example.csv` shows the format, with four teams in all four environments.

The tool listens only on this computer and has no sign-in of its own. The name you enter is a label for the log, not proof of identity.

## What protects you

- Every step shows its exact commands before anything runs.
- The rebuilt domain contains no apps. TIBCO's restore brings back deployed apps, which could run them on both sides at once.
- Before an app starts on one side, the tool checks that it is stopped on the other. An answer that it does not understand counts as a failure.
- Old servers are not uninstalled or reconfigured. The tool writes backups there, and stops and starts apps.
- After a crash, nothing is assumed to have finished. An app that was part way is marked "needs attention".
- An automatic start is off unless you turn it on for one move. It does not run if it is more than 30 minutes late.
- Passwords and licence values are masked in the records. A domain backup on the servers can still contain secrets, so its folder is readable only by the sign-in user.

## Not confirmed yet

Check these on one real DEV server pair first.

| Item | What the tool assumes |
|---|---|
| 6.10 straight to 6.13 | The 6.12.0 steps also work for 6.13.0. TIBCO has not published this. |
| Oracle | A new user in an existing Oracle database is enough for the new agent network. TIBCO's page creates a whole database with `CREATE DATABASE`. Confirm this with your database team. The agent creates its own tables when it starts. |
| Agent settings file | The Oracle user and password are named `dbuser` and `dbpassword`, as in TIBCO's table. |
| Plug-ins | The Google Cloud Pub/Sub, AMQP and SAP plug-in versions you install support 6.13 and Java 17. Check each plug-in's readme. |
| Oracle driver | The 6.10 scripts used `ojdbc8.jar`. Check with TIBCO or Oracle which driver to use with Java 17. |
| Output of `bwadmin show -csv` | The first row names the columns, as TIBCO says. The column names and status words are assumed. |
| Backup while apps run | TIBCO's in-place upgrade says to stop everything first. This tool backs up while the old servers run. Ask TIBCO whether that is supported. |
| Lines in the backup file | `create`, `config`, `upload`, `deploy`, `start`. Any other line stops the rebuild. |
| Profile command | TIBCO's example gives the app name only. The tool adds the version. |
| Archive names | "Read apps" guesses `name_1.0.0.ear` if bwadmin does not list the archive. |
| 6.12.0 operating systems | Its readme could not be opened, so the tool only notes the system it finds. |
| App health | "Running" is what bwadmin reports. The tool does not send test traffic. |
| Settings inside profiles | Host names and paths that point at old servers are carried over unchanged. Review them before a move. |
| Work in progress | The tool sends a normal stop. Check how each app handles messages in progress. |

Also plan for: Java 11 to 17, a new activation licence, load balancers and DNS, firewall rules, and monitoring. The tool does not change these.

## Develop

    cd backend && pip install -r requirements-dev.txt && python -m pytest     # the SSH tests need Linux or Mac
    cd frontend && npm install && npm run dev                                 # keep run.py running
    cd frontend && npm run build

The commands are all in `backend/bwupgrade/commands.py`, each with a link to its TIBCO page. The server upgrade is in `server_upgrade.py`. The rules and the app moves are in `engine.py`.
