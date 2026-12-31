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

The Progress page shows the complete upgrade: how much is done in all four environments, what runs now, the tests, the delivery teams and the next moves. Each environment counts for a quarter. In it, the servers, the domains, the sign-off and the app moves count the same.

The Live console shows everything the tool runs, while it runs: the step, the Python file and function behind it, each command on each server, how the tool got there, what the command prints, its exit code and its time. Open it from the bar at the bottom of any page, or as a page of its own. It covers server upgrades, checks, app moves, connection tests, reading apps from a domain and the Oracle connection for the test records. Choose an environment and a server to see only that server. "Download as text" saves what you see for a change ticket.

Saved passwords, the activation and values that look like a password are replaced with ****. The contents of installer and agent files, and text that the tool sends into a command, are not shown. The newest 1500 entries are kept in backend/data in console.jsonl, so they are there after a restart.

### When an upgrade stops

"Resume the upgrade" on the Servers tab, the Overview or the Progress page goes on from where it stopped, also after the tool or this computer was restarted. It first shows, for each server, how many steps are kept and at which step it continues. Finished steps do not run again.

The step that failed first looks at what its last try left on the server:

| What was cut off | What Resume does |
|---|---|
| A connection, or the tool itself, while an installer, backup or import runs | The command goes on on the server. Resume follows it, or takes its result if it has finished. |
| BusinessWorks' installer, half way | A note on the server (`installer-started` in the backup folder) shows that it did not finish, so it runs again even if bwadmin is already there. |
| A plug-in or hotfix installer | It runs again. |
| A domain backup | The unfinished one is set aside under a name with the date, and a new one is made. |
| The import of a domain | The half-built domain is removed from the new servers and built again, but only if this upgrade began it and it has no apps. |
| Any other step | It runs again from its beginning. |

TIBCO does not describe what its installer does over a half-finished installation, so try this on DEV. If you repaired or finished an installation yourself, tick "I finished this installation by hand" and the installer is not run again. For BusinessWorks the tool then checks that bwadmin is there. For a plug-in it relies on you.

Each stop and who resumed it stay in "Commands and results" and in the text report. A move of apps is different: an app that does not start goes back to the old servers by itself, and starting the move again only moves the apps that are left.

## Testing

DEV, QA and Pre-prod have a Testing tab. It is a record that people fill in, in the sections of qTest. The tool does not run any test.

| Section | What it holds |
|---|---|
| Test plan | Test cycles: one round of testing with its kind, goal, dates, lead, testers, teams, test data, risks, and what must be true before it starts and before it is signed off |
| Requirements | What must still work, linked to the test cases that prove it |
| Test design | Test cases for each app, grouped by domain and AppSpace, with steps and expected results |
| Test progress | For one cycle: results of each day, tests left per day until the end date, and the work of each delivery team and tester |
| Compare versions | The newest result of each test on the old and on the new version. Tests that got worse are at the top |
| Test execution | Test runs in a cycle. Record a result for each step and for the whole test, with notes, a link and files |
| Evidence | Files for each app, such as PDF, TXT and screenshots: those uploaded here, and those attached to a result |
| Defects | Problems found, with severity, status and a Jira key or link |
| Reports | Where each app stands in a cycle, and a report to print or save as PDF |
| Ledger | Every result, newest first. Download it as a CSV file |

A result cannot be changed or deleted. To correct one, record a new result; the newest one counts. Each result keeps the tester's name, the time, and the BusinessWorks version that the app ran on. The tool takes the version from the app's place in App moves.

**Sign-off.** For each cycle the tool checks that every app has a test, every test has a result, enough tests passed on the new version, no critical or high defect is open, and every critical or high requirement is proved. People tick the rest by hand. A decision (Go, Go with known problems, No go) is kept with the name, the time and the rules that were not met. It closes the cycle.

**Ready-made tests.** There are 20 for this upgrade, such as JMS, database, SAP, large messages, Java 17, certificates, speed, restart and moving back. The four core ones suit every app. They are in `backend/bwupgrade/test_library.py`, and some name the TIBCO release that makes them worth doing.

**Next environment.** "Copy tests" brings test cases and requirements from DEV to QA, or from QA to Pre-prod, for apps with the same AppSpace and name. Results are not copied. Before apps move in QA, Pre-prod or Prod, the tool warns when they were not tested on the new version in the environment before, when their newest test there did not pass, or when a serious defect is open. It only warns. If the test records are in Oracle and it does not answer, the move goes on without this warning.

To bring in written test cases, choose Import test cases in Test design. The sheet has one row for each step. Application Name, Test Case and Step are needed. The template, test-cases-template.xlsx, shows the other columns. The app must already be in Test design, and a test case that the app already has is left as it is.

To bring in many apps at once, choose Import apps in Test design. The sheet has five columns: S.No, Application Name, AppNode Name, AppSpace Name and DeliveryTeam. You choose the domain in the import window. If a sheet does have a Domain column, that column wins; Version, Assigned to and Environment are understood as well. `test-apps-template.xlsx` shows the format, and you can download it from the same window. You see what each row does before anything is saved. Imported apps are for testing only: the server upgrade and App moves do not use them. For such an app the tester chooses the BusinessWorks version with each result, unless the same app (domain, AppSpace and name) is on the Apps tab as well.

A file that was uploaded in Evidence can be removed there, and the Log keeps a line about it. A file that belongs to a result stays with the result. Files are up to 10 MB each and are kept with the rest of the test records. Nothing is sent to qTest or Jira. 

### Where the test records are kept

The first time the tool opens, it asks where to keep everything on the Testing tab, evidence files included. You can change it later in Settings.

| Choice | What it means |
|---|---|
| Oracle database | The tool creates three tables, `BWU_RECORDS`, `BWU_FILES` and `BWU_LOCK`, in the schema of the user that you enter. The user needs `CREATE SESSION`, `CREATE TABLE` and a quota. Use a separate user, not the one of the BusinessWorks agents. Oracle 12.1 or newer. |
| Files on this computer | In `backend/data`, which git skips. Back up that folder yourself. "Reset the simulation" also deletes the test records of the simulation. |

You enter the Oracle password once. It is kept in `backend/data/<mode>/storage.json`, encrypted for your Windows account, so another person or computer cannot read it. On Linux and Mac the file is only protected by its permissions. The connection itself is not encrypted, so use it inside your company network.

When you choose an empty place, the tool copies the records that you already have. The old ones stay where they are. When the new place already has records, the tool uses those after you confirm it. The simulation and real servers (`--live`) keep separate records and make this choice separately.

Server upgrades and app moves always keep their progress on this computer, so that a database problem cannot stop them halfway.

## The server upgrade

`backend/bwupgrade/server_upgrade.py` holds all of it. The "Upgrade servers" button on each environment's Servers tab runs its six stages and shows live progress:

| Stage | What it does |
|---|---|
| Check servers | Checks every old and new server, the domain, and the space for its backup, before anything changes |
| Back up | Backs up each domain and each server's configuration |
| Oracle database | Tests the user that your database team created: connection from every new server, sign-in, rights and quota |
| Install | Installs BusinessWorks, then your plug-ins and hotfix |
| Connect agents | Brings over the old configuration files, writes each server's bwagent file, installs the Oracle and EMS drivers and your own jars, then starts the agent |
| Import domains | Imports AppSpaces and AppNodes, without apps |

A stage starts only when the one before it is done. All servers of the environment run at the same time, so the 10 Prod servers take about as long as one. Only the first new agent starts alone, because it creates the tables in the Oracle user. If a step fails, the other servers finish that stage and the upgrade stops there. Fix the cause and choose "Resume the upgrade" (see below). While it runs, the Servers tab shows a line for each server with its stage, its step, the time and the newest line that the installer printed. Finished steps are kept, except those that used something you changed since, such as the Oracle details.

"Check first, change nothing" runs only the first stage and the Oracle test. You can use it at any time, also for an environment that is not open yet. "Download as text" on any run gives every command with its result, for a change ticket.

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
- An account that signs in to every old and new server over SSH, with a password or a key. If the installation runs as another user, such as `tibco`, the account must be allowed to run `sudo su - tibco` without a password.
- Old and new installations on different hosts.
- On each new server, at any path that `tibco` can read: the TIBCO installer, the plug-in and hotfix installers, the Oracle driver jar, the EMS client folder and any jars of your own. An installer can be an unpacked folder or the zip file from TIBCO. Unpacking needs `unzip` on that server. The tool does not send installers from this computer.
- One Oracle user per environment, created by your database team before the upgrade. It must be new, not the one that 6.10 uses. It needs `CREATE SESSION`, `CREATE SEQUENCE` and `CREATE TABLE`, and a quota on its default tablespace. Every new server must be able to reach the database port.
- The address of the EMS server for the new agents, with its user and password.
- Optional: `sqlplus` on the first new server. With it, the tool signs in as that user before it installs anything.

Then add the servers, domains and Oracle details on each environment's Servers tab, choose "Read apps" on each domain, and set the teams on the Apps tab. You can also import a CSV file: `apps-example.csv` shows the format, with four teams in all four environments.

### From Windows to Linux

On the Servers tab, enter the SSH connection, choose "Test the connections" and accept each server's host key once. The test also shows whether the user can write where it must, and whether the clocks of the servers agree. A server that shows another host key later is refused until you accept the new one.

Each command is sent as `sudo su - tibco`, with the command itself on the input. A sudo rule that allows only `su - tibco` is enough. Commands that take long, such as the installers, run on their own on the server, in `~/.bw-upgrade-tool`, which is emptied afterwards. If the connection drops or the tool is closed, they go on. The tool connects again, or picks them up when you choose "Resume the upgrade". Their output appears under "Commands and results" while they run.

The SSH connection uses the Python library paramiko, not the `ssh` program. Your `.ssh/config` file and jump hosts are not used.

### Files that the tool writes

Leave a file empty in the settings, and the tool writes it. Give a path, and your own file on the server is used.

| File | How the tool writes it |
|---|---|
| Silent file of BusinessWorks, a plug-in or a hotfix | It copies TIBCO's sample, `TIBCOUniversalInstaller*.silent`, and sets `installationRoot`, `acceptLicense` and, for BusinessWorks, `TIB_ACTIVATION`. Everything else stays as in the sample. TIBCO's licence is accepted only if you tick that box. |
| `bwagent_db.json` | It takes the file from the new installation and sets the agent name, network name, Oracle and EMS values. For an Oracle user with `##` in its name, it sets `userName` in `bwagent.ini`, as TIBCO asks. EMS over ssl needs your own file. |

The files go in the backup folder of that server and only the sign-in user can read them. The password of the account, the Oracle and EMS passwords and the activation are kept in `backend/data/live/secrets.json`, encrypted for your Windows account like the password of the test records.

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
| Agent settings file | The names in it, such as `dbuser` and `emsserverurl`, are those in your 6.10 file. The tool stops if one is missing in 6.13. |
| Silent file | TIBCO's samples name the TIBCO home `installationRoot` and the licence `acceptLicense`. The tool stops in the check stage if they do not. Other choices, such as the environment name, stay as in the sample. |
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

    cd backend && pip install -r requirements-dev.txt && python -m pytest     # the upgrade over SSH is tested only where sshd is installed
    cd frontend && npm install && npm run dev                                 # keep run.py running
    cd frontend && npm run build

The commands are all in `backend/bwupgrade/commands.py`, each with a link to its TIBCO page. The server upgrade is in `server_upgrade.py`. The rules and the app moves are in `engine.py`. The way to the servers is in `ssh.py`.
