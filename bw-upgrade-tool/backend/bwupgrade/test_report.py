"""One round of testing as a page that people print, save as PDF, or attach to a change ticket."""
from html import escape as e

STYLE = """
body{font:15px/1.5 "Segoe UI",system-ui,sans-serif;color:#17171c;max-width:1000px;margin:32px auto;padding:0 24px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:30px 0 8px;border-bottom:2px solid #17171c;padding-bottom:4px}
table{border-collapse:collapse;width:100%;margin:8px 0}th,td{text-align:left;vertical-align:top;border-bottom:1px solid #d5d5dd;padding:7px 12px 7px 0}
td:first-child{min-width:62px}th{font-size:13px;color:#55565f}.quiet{color:#55565f}dl{display:grid;grid-template-columns:190px 1fr;gap:6px 16px}dt{font-weight:600}dd{margin:0;white-space:pre-wrap}
.Passed,.yes{color:#0c7a43;font-weight:600}.Failed,.no{color:#b81c2b;font-weight:600}.Blocked{color:#8a5300;font-weight:600}
.sign{display:grid;grid-template-columns:repeat(3,1fr);gap:28px;margin-top:48px}.sign div{border-top:1px solid #17171c;padding-top:6px}
.tip{background:#eef0fb;border-radius:8px;padding:10px 14px}@media print{.tip{display:none}body{margin:0;max-width:none}h2{break-after:avoid}tr{break-inside:avoid}}
"""


def _table(heads, rows):
    if not rows:
        return "<p>None.</p>"
    return ("<table><thead><tr>" + "".join(f"<th>{h}</th>" for h in heads) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>")


def _when(at):
    return at[:16].replace("T", " ") + " UTC"


def build(env, c, d, apps, settings):
    runs = [r for r in d["testruns"] if r["cycle_id"] == c["id"]]
    case, app = ({x["id"]: x for x in d[k]} for k in ("cases", "apps"))
    result = lambda r: r["logs"][-1]["result"] if r["logs"] else "Not run"  # noqa: E731
    tag = lambda w: f'<span class="{w.split()[0]}">{w}</span>'  # noqa: E731
    kinds = ("Passed", "Failed", "Blocked", "Incomplete", "Not run")
    plan = [("Kind", c["kind"]), ("Dates", f"{c['start']} to {c['end']}"), ("Status", "Closed" if c["closed"] else "Open"), ("Goal", c["goal"]), ("Test lead", c["lead"]),
            ("Testers", c["testers"]), ("Delivery teams", ", ".join(c["teams"]) or "All"), ("Not in scope", c["out_of_scope"]),
            ("Environment and test data", c["setup"]), ("Risks and what we do about them", c["risks"]),
            ("BusinessWorks", f"{settings['source_version']} to {settings['target_version']}")]
    ids = {a["id"] for a in apps} | {r["app_id"] for r in runs}
    bugs = [x for x in d["defects"] if x["app_id"] in ids]
    needs = [q for q in d["requirements"] if not q["app_id"] or q["app_id"] in ids]
    by_case = {r["case_id"]: r for r in runs}
    files = {}                                # each file once: those added to an app, and those of a result in this cycle
    for f in d["evidence"]:
        if f["app_id"] in ids:
            files[f["id"]] = (f["name"], app[f["app_id"]]["name"], f.get("note", ""), f["by"])
    for r in runs:
        for x in r["logs"]:
            for f in x["files"]:
                files[f["id"]] = (f["name"], app[r["app_id"]]["name"], f"{r['number']}, {x['result']}", x["by"])
    simulated = settings["mode"] != "live"
    out = [f"<h1>{e(c['name'])}</h1><p class=quiet>Test report for {e(env)}. {e(c['number'])}, {'simulation, no real servers' if simulated else 'real servers'}.</p>",
           "<p class=tip>To keep this as a file, choose Print and then Save as PDF.</p>",
           "<h2>Test plan</h2><dl>" + "".join(f"<dt>{k}</dt><dd>{e(v)}</dd>" for k, v in plan if v) + "</dl>"]
    if c["entry"]:
        out.append("<h2>Before testing started</h2>" + _table(("Condition", "Met"), [(e(p["text"]), '<span class=yes>Yes</span>' if p["done"] else '<span class=no>No</span>') for p in c["entry"]]))
    out.append("<h2>Is testing done?</h2>" + _table(("Rule", "Met", "Detail"), [
        (e(r["text"]), '<span class=yes>Yes</span>' if r["ok"] else '<span class=no>No</span>', e(r["note"])) for r in c["rules"]]))
    out.append("<h2>Decisions</h2>" + _table(("When", "Who", "Decision", "Why", "Rules not met then"), [
        (_when(s["at"]), e(s["by"]), e(s["decision"]), e(s["note"]), e("; ".join(s["missed"])) or "None") for s in c["signoffs"]]))
    out.append("<h2>Results by app</h2>" + _table(("App", "Team", "Tests", *kinds), [
        (f"{e(a['name'])} {e(a['version'])}<br><span class=quiet>{e(a['domain'])} / {e(a['appspace'])}</span>", e(a["team"]), len(mine),
         *(sum(result(r) == k for r in mine) for k in kinds))
        for a in d["apps"] if a["id"] in ids for mine in [[r for r in runs if r["app_id"] == a["id"]]]]))
    out.append("<h2>Every test</h2>" + _table(("Run", "App", "Test", "Result", "Tested by", "BusinessWorks", "What happened"), [
        (r["number"], e(app[r["app_id"]]["name"]), e(x["case"] if x else case[r["case_id"]]["name"]), tag(result(r)),
         f"{e(x['by'])}<br><span class=quiet>{_when(x['at'])}</span>" if x else "", e(x["version"]) if x else "", e(x["actual"]) if x else "")
        for r in runs for x in [r["logs"][-1] if r["logs"] else None]]))
    out.append("<h2>Requirements</h2>" + _table(("Number", "Requirement", "Priority", "Tests in this cycle"), [
        (q["number"], e(q["title"]), q["priority"], ", ".join(f"{k['number']}: {tag(result(by_case[k['id']]))}" for k in d["cases"]
                                                              if q["id"] in k["requirement_ids"] and k["id"] in by_case) or "None") for q in needs]))
    out.append("<h2>Defects of these apps</h2>" + _table(("Number", "App", "Defect", "Severity", "Status", "Assigned to", "Link"), [
        (x["number"], e(app[x["app_id"]]["name"]), e(x["title"]), x["severity"], x["status"], e(x["assigned"]), e(x["link"])) for x in bugs]))
    out.append("<h2>Evidence files</h2>" + _table(("File", "App", "Note", "Added by"), [tuple(map(e, f)) for f in files.values()]))
    out.append("<div class=sign><div>Test lead</div><div>Delivery team</div><div>Date</div></div>")
    return f'<!doctype html><html lang=en><meta charset=utf-8><title>{e(c["name"])}, {e(env)} test report</title><style>{STYLE}</style><body>{"".join(out)}'
