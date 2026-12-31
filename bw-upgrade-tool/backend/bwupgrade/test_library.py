"""Ready-made test cases for an app that goes from BusinessWorks 6.10 to 6.13.

The first four are the core set, which every app gets with one click. The others are for the apps that use
the thing they test, and people choose them. All are a starting point that people edit to fit the app.
"why" says what in the new version makes the test worth doing. Where it names a release, it comes from
TIBCO's release notes: https://docs.tibco.com/pub/activematrix_businessworks/6.13.0/relnotes/Default.htm
"""


def _t(name, group, type_, priority, why, before, steps, data="", core=False):
    return {"name": name, "group": group, "type": type_, "priority": priority, "description": why, "precondition": before, "data": data,
            "steps": [{"do": d, "expect": e} for d, e in steps], "core": core}


LIBRARY = [
    # The core set. These names are how the tool knows that an app has a test already, so they stay as they are.
    _t("The app starts and stays running", "Core", "Smoke", "Critical", "Shows that the app deploys and starts on the new version.",
       "The app is deployed on the servers of this environment.", [
           ("Open the app in the Admin UI or with bwadmin.", "Its status is Running on every AppNode it belongs to."),
           ("Open its components.", "Every component is started. None is missing."),
           ("Look at the AppNode log since the start.", "There are no errors from this app."),
           ("Look again after 30 minutes.", "The app still runs, and it has not restarted by itself.")], core=True),
    _t("Its connections work", "Core", "Integration", "Critical", "The new servers have other addresses, so firewalls, accounts and drivers can stop a connection that worked before.",
       "The app is running.", [
           ("List the systems it uses, such as Oracle, EMS, SAP, HTTP or files.", "The list is complete."),
           ("Compare each address in the app's profile with the systems of this environment.", "No value points at another environment or at an old BusinessWorks server."),
           ("Send one message or request that uses each of them.", "Each system answers without an error.")], core=True),
    _t("The main flow gives the same result as before", "Core", "Regression", "Critical", "Finds changes in mapping, dates, numbers and text.",
       "A test message and its known result from the old version.", [
           ("Send the test message.", "The app accepts it."),
           ("Compare the output with the known result, field by field.", "They are the same, apart from times and generated ids."),
           ("Check the record in the system that receives it.", "It arrived once, complete and correct.")],
       "The same message that was used on the old version, and the output it gave there.", core=True),
    _t("Errors are handled", "Core", "Functional", "High", "Error paths are rarely used, so a change in them is easy to miss.", "The app is running.", [
        ("Send a message that is not valid.", "The app reports the error the way it did before."),
        ("Look for the error in the log and in the place where support looks.", "It is there, with enough detail to act on."),
        ("Send a valid message again.", "The app still works.")], "One message that breaks a rule, such as a missing required field.", core=True),

    _t("JMS messages are received and sent once", "Connections", "Integration", "Critical", "The EMS client libraries are installed again on the new servers.",
       "The app is stopped on the old servers, so that only the new one reads the queue.", [
           ("Note how many messages wait on each queue it uses.", "The numbers are written down."),
           ("Send ten numbered messages.", "All ten are processed. None is missing or doubled."),
           ("Stop the app while messages wait, then start it again.", "The waiting messages are processed after the start."),
           ("Check the durable subscribers and the dead message queue.", "The names are the same as before, and no messages were left behind.")], "Ten messages with numbers from 1 to 10."),
    _t("Database reads and writes are correct", "Connections", "Integration", "Critical", "The Oracle driver on the new servers can differ from the old one.", "The app's database user works from the new servers.", [
        ("Run a flow that reads from the database.", "The values match the table, including dates, decimals and empty values."),
        ("Run a flow that writes to the database.", "The row is there once, with the right values."),
        ("Force an error after the write.", "The change is rolled back, as it was before."),
        ("Watch the number of open connections for 15 minutes.", "It stays within the pool size and falls again when the app is idle.")]),
    _t("REST and SOAP services answer callers", "Connections", "Integration", "High", "Since 6.11 an HTTP Receiver can refuse content types, and a SOAP fault can have more fields.",
       "The callers, or a tool such as SoapUI or Postman, can reach the new servers.", [
           ("Call each operation with a valid request.", "The status code, headers and body match the old version."),
           ("Call it with the Content-Type that real callers send.", "It is accepted."),
           ("Send a request that causes a fault.", "The status code and the fault have the layout that callers expect."),
           ("Open the service description (WSDL or Swagger).", "It opens, and the address in it is the one that callers use.")], "Saved requests and answers from the old version."),
    _t("SAP calls and IDocs work", "Connections", "Integration", "High", "The SAP plug-in is installed again on the new servers and must support the new version.",
       "The SAP connection is open for the new servers, and the program ID is not in use by the old ones.", [
           ("Call one RFC or BAPI that the app uses.", "It returns the same data as before."), ("Send one IDoc to SAP.", "SAP shows it with a success status."),
           ("Receive one IDoc from SAP.", "The app processes it once.")]),
    _t("Google Pub/Sub or AMQP messages arrive", "Connections", "Integration", "High", "These plug-ins are installed again on the new servers.", "The new servers can reach the service, and the keys are in place.", [
        ("Publish one message from the app.", "It arrives in the topic or queue with its attributes."), ("Send one message to the app.", "The app processes it and confirms it, and it does not come back.")]),
    _t("Files are picked up and written", "Connections", "Functional", "Medium", "Folders, shares and rights are set up again on the new servers.", "The folders exist on the new servers, with the same rights.", [
        ("Put a test file in the input folder.", "The app picks it up once."), ("Open the output file.", "Its name, encoding and line ends are the same as before."),
        ("Check who owns the files.", "The next system can read them.")], "A small file with accents or other special characters in it."),

    _t("Large messages are accepted", "Data", "Regression", "High", "Since 6.12 a text value in JSON has a limit of 5,000,000 characters. The property bw.json.string.length.limit raises it.",
       "The size of the largest real message is known.", [
           ("Send a message as large as the largest real one.", "It is processed without an error."), ("Send one that is twice as large.", "It is processed, or refused with a clear error."),
           ("Look at the memory of the AppNode afterwards.", "It returns to its normal level.")], "The largest message of the last three months."),
    _t("Dates, numbers and special characters are unchanged", "Data", "Regression", "High", "The new version runs on Java 17, and the new servers have their own language and time zone settings.",
       "The time zone and language of the new servers are the same as on the old ones.", [
           ("Send dates around midnight and around a clock change.", "Date, time and time zone match the old version."), ("Send amounts with many decimals and very large numbers.", "Nothing is rounded or written in another form."),
           ("Send accents, symbols and other scripts.", "They arrive unchanged.")]),
    _t("Own Java code and jars work", "Data", "Regression", "High", "The new version runs on Java 17. Older code that reaches into Java's own classes no longer runs there.",
       "The app uses Java activities or jars of your own.", [
           ("Run each flow that uses the Java code.", "It gives the same result as before."), ("Search the log for ClassNotFound, NoSuchMethod, UnsupportedClassVersion and InaccessibleObject.", "None of them is there.")]),

    _t("Encrypted connections and certificates work", "Security", "Integration", "High", "Java 17 refuses TLS 1.0 and 1.1 by default.", "The key stores and trust stores are on the new servers.", [
        ("Call each HTTPS service that the app offers.", "The connection opens, with a certificate that callers trust."), ("Let the app call each HTTPS service that it uses.", "No connection fails because of the certificate or the TLS version."),
        ("Check when the certificates expire.", "None expires within 60 days.")]),
    _t("Sign-in and rights are the same", "Security", "Functional", "High", "Security files are carried over, and the originals stay beside them with _orig at the end.", "One account with access and one without.", [
        ("Call a protected service with the right account.", "It answers."), ("Call it with a wrong password.", "It is refused."), ("Call it with an account that has no access.", "It is refused.")], "Test accounts only, never a real person's password."),

    _t("Speed and memory are as good as before", "Running", "Performance", "High", "Memory settings are carried over, but the new version and the new servers use memory in their own way.",
       "Numbers from the old version for the same load.", [
           ("Send the load of a normal busy hour.", "The average and the slowest answer times are no worse than before."), ("Watch processor and memory for the whole hour.", "Both stay at a steady level."),
           ("Send twice that load for 15 minutes.", "Messages queue up, but none are lost."), ("Stop the load.", "The backlog clears and memory returns to normal.")], "Messages per minute in a busy hour, taken from the old servers."),
    _t("The app recovers after a restart", "Running", "Functional", "High", "Shows what happens when a server is patched or fails.", "Nobody else is testing on this AppNode.", [
        ("Stop and start the AppNode while messages are being processed.", "The app starts by itself with the AppNode."), ("Compare the messages sent and received.", "None is missing or doubled."),
        ("Stop one AppNode of the AppSpace, if there are several.", "The others take over the work.")]),
    _t("Timers and scheduled work run once", "Running", "Functional", "Medium", "While both versions exist, a timer could run on both.", "The app has a timer or scheduled flow, and is stopped on the old servers.", [
        ("Wait for the next planned time, or shorten the interval for the test.", "The flow starts at the right time, in the right time zone."), ("Count how often it ran, on the old and new servers together.", "It ran once.")]),

    _t("Support can see the app", "Operations", "Functional", "Medium", "The new servers have to be added to monitoring. Since 6.12 TIBCO deprecates process monitoring through UDP and CSV.", "Monitoring knows the new servers.", [
        ("Find the app in the monitoring tool.", "It is shown with the new server names."), ("Stop the app for a moment.", "An alert reaches the right people."), ("Look at the log files.", "They are in the agreed place, and old ones are removed in time.")]),
    _t("The app can go back to the old version", "Operations", "Functional", "High", "Proves the way back before it is needed.", "The app runs on the new servers and is stopped on the old ones.", [
        ("Agree on the time with everyone who uses the app.", "Nobody is testing."), ("Use Move back on the App moves tab.", "The app stops on the new servers, then runs on the old ones."),
        ("Send one test message.", "The old version processes it."), ("Move the app to the new servers again.", "It runs there, and the messages that waited are processed.")]),
]
CORE = [t["name"] for t in LIBRARY if t["core"]]
