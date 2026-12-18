import csv
import json
import pathlib
import tempfile
import unittest
import xml.dom.minidom

from n3n import fetch, site, versions
from probe import merge, record

ROOT = pathlib.Path(__file__).resolve().parent.parent


def row(name, version, older=(), **extra):
    return {"packageName": name, "npmVersion": version,
            "nodeVersions": [{"npmVersion": v} for v in older], **extra}


def scenario(name, n8n="3.6.5", loads=True):
    return {"scenario": name, "n8n": n8n, "log": ["ignored"], "packages": {
        "n8n-nodes-x": {"version": "1.0.0", "listed": True, "failed_loading": not loads, "node_types": int(loads)}}}


def probe(**loads):
    return [scenario(s, loads=loads.get(s, True)) for s in merge.SCENARIOS]


class Fetch(unittest.TestCase):
    def test_group_joins_nodes_and_versions(self):
        got = fetch.group([row("n8n-nodes-a", "1.10.0", ["1.9.0"], displayName="One"),
                           row("n8n-nodes-a", "1.9.0", None or [], isOfficialNode=True, displayName="Two"),
                           row(None, "1.0.0")])
        self.assertEqual(got, {"n8n-nodes-a": {"latest": "1.10.0", "versions": ["1.9.0", "1.10.0"],
                                               "official": True, "nodes": ["One", "Two"]}})

    def test_prerelease_sorts_before_release(self):
        self.assertLess(fetch.version_key("1.0.0-rc.1"), fetch.version_key("1.0.0"))

    def test_verified_rows_reads_every_page(self):
        def get(url):
            page = 2 if "page%5D=2" in url else 1
            return {"data": [{"attributes": {"packageName": str(page)}}], "meta": {"pagination": {"pageCount": 2, "total": total}}}
        total = 2
        self.assertEqual([r["packageName"] for r in fetch.verified_rows(get)], ["1", "2"])
        total = 3
        with self.assertRaises(ValueError):
            fetch.verified_rows(get)

    def test_changes(self):
        a, b = {"latest": "1.0.0"}, {"latest": "2.0.0"}
        self.assertEqual([(e["package"], e["type"]) for e in fetch.changes({"a": a}, {"b": b}, "2026-12-17")],
                         [("a", "removed"), ("b", "verified")])


class Versions(unittest.TestCase):
    def test_newest_stable(self):
        rel = [{"tag_name": t, "prerelease": p} for t, p in (
            ("stable", False), ("n8n@3.7.1", True), ("n8n@3.6.5", False), ("n8n@3.6.10", False),
            ("n8n@2.50.14", False), ("n8n@1.123.110", False))]
        self.assertEqual(versions.newest(rel), ["2.50.14", "3.6.10"])


class Probe(unittest.TestCase):
    def test_record_counts_node_types(self):
        got = record.summarise([{"packageName": "n8n-nodes-x", "installedVersion": "1.0.0", "failedLoading": True}],
                               [{"name": "n8n-nodes-x.a"}, {"name": "n8n-nodes-xy.b"}], ["n8n-nodes-x@1.0.0", "n8n-nodes-q@2.0.0"])
        self.assertEqual((got["n8n-nodes-x"]["node_types"], got["n8n-nodes-x"]["failed_loading"]), (1, True))
        self.assertFalse(got["n8n-nodes-q"]["listed"])

    def test_merge_drops_unknown_fields(self):
        self.assertNotIn("log", json.dumps(merge.clean(probe())))

    def test_merge_rejects_bad_input(self):
        bad = probe()
        bad[1]["n8n"] = "<script>"
        for rows in (bad, probe()[:3], probe(before=False)):
            with self.assertRaises(ValueError):
                merge.clean(rows)


class Site(unittest.TestCase):
    def test_findings_follow_the_probe(self):
        text = lambda **k: site.findings({"scenarios": merge.clean(probe(**k))}, {})
        self.assertIn("still loaded. n8n's", text())
        self.assertNotIn("don't count on this", text(kept=False))

    def test_build_with_real_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = pathlib.Path(tmp, "data")
            data.mkdir()
            for name in ("verified.json", "popular.json", "events.json"):
                (data / name).write_text((ROOT / "data" / name).read_text())
            (data / "probe.json").write_text(json.dumps({"date": "2026-12-17", "scenarios": merge.clean(probe(lost=False))}))
            site.build(data, tmp + "/site")
            text = pathlib.Path(tmp, "site/index.html").read_text()
            self.assertNotRegex(text, r"\{\{(ROWS|URL|REPO|FINDINGS|NEW)\}\}")
            self.assertIn("n8n-nodes-evolution-api", text)
            self.assertIn('href="packages.csv"', text)
            with pathlib.Path(tmp, "site/packages.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            popular = json.loads((data / "popular.json").read_text())["packages"]
            self.assertEqual(len(rows), len(popular))
            self.assertEqual(rows[0]["weekly_downloads"], str(popular[0]["weekly"]))

    def test_package_csv_escapes_formulas_and_preserves_columns(self):
        packages = [{"name": "@scope/node", "version": "+1", "weekly": 1200},
                    {"name": "=x,y", "version": "1", "weekly": 0}]
        verified = {"@scope/node": {"versions": ["-2"], "latest": "-2"}}
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "packages.csv")
            site.write_packages(path, packages, verified)
            with path.open(encoding="utf-8", newline="") as stream:
                header, scoped, unknown = csv.reader(stream)
        self.assertEqual(header, ["name", "npm_version", "verified_version", "status", "weekly_downloads"])
        self.assertEqual(scoped, ["'@scope/node", "'+1", "'-2", site.LABEL["other"], "1200"])
        self.assertEqual(unknown, ["'=x,y", "1", "", site.LABEL["no"], "0"])

    def test_escapes_descriptions(self):
        pkg = {"name": "n8n-nodes-x", "version": "1.0.0", "weekly": 1, "description": "<script>x {{ROWS}}"}
        out = site.page({"date": "d", "packages": {}}, {"npm_total": 1, "packages": [pkg]},
                        {"date": "d", "scenarios": merge.clean(probe())})
        self.assertIn("&lt;script&gt;x", out)

    def test_feed_is_xml(self):
        xml.dom.minidom.parseString(site.feed([{"date": "2026-12-17", "package": "a&b", "type": "verified", "version": "1"}]))
        xml.dom.minidom.parseString(site.feed([]))


if __name__ == "__main__":
    unittest.main()
