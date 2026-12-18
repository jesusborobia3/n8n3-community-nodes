"""Build the page, the feed and a copy of the data: python3 -m n3n.site data site"""
import csv
import html
import json
import pathlib
import re
import shutil
import sys
from email.utils import format_datetime
from datetime import datetime, timezone

REPO = "https://github.com/jesusborobia3/n8n3-community-nodes"
URL = "https://jesusborobia3.github.io/n8n3-community-nodes/"
DOCS = "https://docs.n8n.io/changelog/v30-breaking-changes"
HERE = pathlib.Path(__file__).resolve().parent
LABEL = {"verified": "Verified", "other": "Newest version not verified", "no": "Not verified"}
esc = html.escape


def status(pkg, verified):
    entry = verified.get(pkg["name"])
    if not entry:
        return "no"
    return "verified" if pkg["version"] in entry["versions"] else "other"


def outcome(scenario, verified):
    """Do the packages with an unverified version load in this scenario?"""
    bad = [p["loads"] for n, p in scenario["packages"].items()
           if p["version"] not in verified.get(n, {"versions": []})["versions"]]
    if not bad:
        raise ValueError("the probe has no unverified package")
    return "load" if all(bad) else "gone" if not any(bad) else "mixed"


WORDS = {"load": "still loaded", "gone": "did not load", "mixed": "loaded only in part"}


def findings(probe, verified):
    s = probe["scenarios"]
    kept, lost, explicit = (outcome(s[k], verified) for k in ("kept", "lost", "explicit"))
    out = [f"<li><b>Same data folder, no extra setting:</b> unverified packages {WORDS[kept]}."]
    if kept == "load":
        out[0] += (f" n8n's <a href='{DOCS}'>upgrade notes</a> say they stop loading, so don't count on this: "
                   "a later 3.x release may enforce it.")
    out[0] += "</li>"
    out.append("<li><b>Package files gone, n8n reinstalls them</b> "
               "(<code>N8N_REINSTALL_MISSING_PACKAGES=true</code>, usual when <code>~/.n8n/nodes</code> "
               f"isn't on a volume): unverified packages {WORDS[lost]}.</li>")
    out.append(f"<li><b>With <code>N8N_UNVERIFIED_PACKAGES_ENABLED=true</code>:</b> they {WORDS[explicit]}.</li>")
    out.append("<li><b>Installing or updating</b> to a version that isn't verified is refused unless that "
               "variable is <code>true</code>. Being on the list is not enough: n8n checks the exact version.</li>")
    return "\n".join(out)


def page(verified, popular, probe):
    packages = verified["packages"]
    rows, count = [], {"verified": 0, "other": 0, "no": 0}
    for i, pkg in enumerate(popular["packages"]):
        st = status(pkg, packages)
        if i < 100:
            count[st] += 1
        entry = packages.get(pkg["name"])
        rows.append(
            f'<tr data-s="{st}"><td><a href="https://www.npmjs.com/package/{esc(pkg["name"])}">{esc(pkg["name"])}</a>'
            f'<div class="d">{esc(pkg["description"])}</div></td><td>{esc(pkg["version"])}</td>'
            f'<td>{esc(entry["latest"]) if entry else "–"}</td><td class="{st}">{LABEL[st]}</td>'
            f'<td class="n">{pkg["weekly"]:,}</td></tr>')
    old, new = (probe["scenarios"][k]["n8n"] for k in ("before", "kept"))
    text = (HERE / "page.html").read_text()
    values = {
        "URL": URL, "REPO": REPO, "DOCS": DOCS, "ROWS": "\n".join(rows),
        "FINDINGS": findings(probe, packages), "OLD": esc(old), "NEW": esc(new),
        "PROBE_DATE": esc(probe["date"]), "DATE": esc(verified["date"]),
        "VERIFIED": f"{len(packages):,}", "TOTAL": f'{popular["npm_total"]:,}',
        "SHOWN": f"{len(rows):,}", "TOP_NO": str(count["no"]), "TOP_OTHER": str(count["other"]),
    }
    # One pass, because package descriptions may contain "{{...}}" too.
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: values[m[1]], text)


def feed(events):
    items = []
    for e in events[:100]:
        verb = "is now verified" if e["type"] == "verified" else "left the verified list"
        day = datetime.strptime(e["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        guid = f'{e["date"]}-{e["type"]}-{e["package"]}'
        items.append(f"<item><title>{esc(e['package'])} {verb} ({esc(e['version'])})</title>"
                     f"<link>https://www.npmjs.com/package/{esc(e['package'])}</link>"
                     f'<guid isPermaLink="false">{esc(guid)}</guid><pubDate>{format_datetime(day)}</pubDate></item>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            f"<title>n8n verified community nodes</title><link>{URL}</link>"
            "<description>Packages that join or leave n8n's verified list</description>"
            + "".join(items) + "</channel></rss>\n")


def write_packages(path, packages, verified):
    def cell(value):
        # Quoting a CSV field alone does not prevent formula evaluation.
        return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value

    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["name", "npm_version", "verified_version", "status", "weekly_downloads"])
        for pkg in packages:
            latest = verified.get(pkg["name"], {}).get("latest", "")
            writer.writerow([cell(pkg["name"]), cell(pkg["version"]), cell(latest),
                             LABEL[status(pkg, verified)], pkg["weekly"]])


def build(data, site):
    data, site = pathlib.Path(data), pathlib.Path(site)
    load = lambda n: json.loads((data / n).read_text())
    verified = load("verified.json")
    site.mkdir(parents=True, exist_ok=True)
    popular = load("popular.json")
    write_packages(site / "packages.csv", popular["packages"], verified["packages"])
    (site / "index.html").write_text(page(verified, popular, load("probe.json")))
    (site / "feed.xml").write_text(feed(load("events.json")))
    shutil.copy(HERE / "check.js", site / "check.js")
    slim = {n: {"latest": e["latest"], "versions": e["versions"]} for n, e in verified["packages"].items()}
    (site / "verified.json").write_text(
        json.dumps({"date": verified["date"], "packages": slim}, separators=(",", ":")))


if __name__ == "__main__":
    build(*sys.argv[1:3])
