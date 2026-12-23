"""End-to-end coverage for CI output, data portability and safe maintenance."""

from __future__ import annotations

import csv
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from buglens.cli import main
from buglens.db import Store
from buglens.demo import demo_bugs
from buglens.importer import parse_json, parse_jsonl
from buglens.report import to_html
from buglens.stats import trend
from buglens.web import make_handler, serve
from tests.test_cli import CliCase


class TestGateOutput(CliCase):
    def test_missing_checklist_warning_and_blocker(self):
        for extra, code, key in [((), 0, "warnings"), (("--require-checklist",), 1, "blockers")]:
            rc, text = self.run_cli("gate", "--format", "json", "--release", "rc", *extra)
            result = json.loads(text)
            self.assertEqual(rc, code)
            self.assertEqual(result[key], ["checklist"])
            self.assertEqual(result["passed"], code == 0)

    def test_json_matches_saved_file_and_reports_ids(self):
        self.seed()
        path = Path(self.tmp.name) / "out" / "gate.json"
        rc, text = self.run_cli("gate", "--release", "2.4.0", "--format", "json",
                                "--report", str(path))
        self.assertEqual(rc, 1)
        data = json.loads(text)
        self.assertEqual(data, json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(data["blockers"], ["open_s1", "unassigned", "checklist"])
        self.assertEqual(data["checks"][0]["bug_ids"], [8, 3, 1])

    def test_junit_escapes_input_and_marks_warning_skipped(self):
        rc, text = self.run_cli("gate", "--format", "junit", "--release", 'v1<&"\x01')
        suite = ET.fromstring(text)
        self.assertEqual(rc, 0)
        self.assertEqual(suite.get("name"), 'BugLens v1<&"�')
        self.assertEqual(suite.get("skipped"), "1")
        self.assertEqual(len(suite.findall("testcase/skipped")), 1)
        self.assertEqual(suite.findall("testcase/failure"), [])

    def test_junit_failures(self):
        self.seed()
        rc, text = self.run_cli("gate", "--format", "junit", "--release", "2.4.0")
        suite = ET.fromstring(text)
        self.assertEqual(rc, 1)
        self.assertEqual(suite.get("failures"), "3")
        self.assertEqual(len(suite.findall("testcase/failure")), 3)
        self.assertEqual(suite.get("tests"), str(len(suite.findall("testcase"))))

    def test_invalid_gate_settings(self):
        for args in [("--release", " "), ("--release", "rc", "--max-s2", "-1")]:
            self.assertEqual(self.run_cli("gate", *args)[0], 2)
        self.assertFalse(Path(self.db).exists())

    def test_checklist_scope(self):
        self.run_cli("check", "add", "--release", "A", "--item", "verify build")
        for action in ("done", "undo"):
            self.assertEqual(self.run_cli("check", action, "--release", "B", "--id", "1")[0], 1)
        with Store(self.db) as store:
            self.assertEqual(store.check_progress("A"), (0, 1))
        self.assertEqual(self.run_cli("check", "done", "--id", "1")[0], 0)
        self.assertEqual(self.run_cli("gate", "--release", "A", "--require-checklist")[0], 0)

    def test_missing_check_arguments(self):
        for args in [("add",), ("add", "--item", " "), ("done",), ("undo",)]:
            self.assertEqual(self.run_cli("check", *args)[0], 2)

    def test_all_report_kinds_write_only_json(self):
        self.seed()
        for kind in ("module", "assignee", "reporter", "aging", "trend", "sla"):
            rc, text = self.run_cli("report", kind, "--days", "3", "--json")
            data = json.loads(text)
            self.assertEqual(rc, 0)
            self.assertEqual(data["total"], 8)
            self.assertEqual(data["kind"], kind)
            if kind == "trend":
                self.assertEqual(len(data["rows"]), 3)
                self.assertEqual(sum(int(row[1]) for row in data["rows"]), 8)

    def test_previous_year_not_in_current_trend(self):
        old = demo_bugs()[0]
        old.created_at = "2025-01-01"
        with patch("buglens.stats._now", return_value=datetime(2026, 1, 1)):
            self.assertEqual(trend([old], days=1), [("01-01", 0)])


class TestExchange(CliCase):
    def test_export_filters_and_jsonl_import(self):
        self.seed()
        dest = Path(self.tmp.name) / "subset.jsonl"
        rc, _ = self.run_cli("export", "--open-only", "--module", "账号", "--format",
                             "jsonl", "--out", str(dest))
        self.assertEqual(rc, 0)
        record = json.loads(dest.read_text(encoding="utf-8"))
        self.assertEqual(record["id"], 1)
        self.db = str(dest.with_suffix(".db"))
        self.assertEqual(self.run_cli("import", str(dest), "--strict")[0], 0)
        with Store(self.db) as store:
            self.assertEqual(store.get_bug(1).title, record["title"])
            self.assertEqual(store.get_bug(1).steps, record["steps"])

    def test_tsv_bom_multiline_and_commas(self):
        path = Path(self.tmp.name) / "mixed.TSV"
        bug = demo_bugs()[0].to_dict()
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=bug.keys(), delimiter="\t")
            writer.writeheader()
            writer.writerow(bug)
        self.assertEqual(self.run_cli("import", str(path), "--strict")[0], 0)
        with Store(self.db) as store:
            self.assertEqual(store.get_bug(1).steps, bug["steps"])
            self.assertEqual(store.get_bug(1).tags, bug["tags"])

    def test_jsonl_errors_preserve_physical_lines(self):
        bug = demo_bugs()[0].to_dict()
        bug["title"] += "\u2028extra"
        text = "\ufeff\n{broken\n" + json.dumps(bug, ensure_ascii=False) + "\n42\n"
        bugs, report = parse_jsonl(text)
        self.assertEqual(report.total, 3)
        self.assertEqual([i for i, _ in report.errors], [2, 4])
        self.assertEqual(bugs[0].title, bug["title"])

    def test_strict_or_dry_run_never_writes_partial_batch(self):
        path = Path(self.tmp.name) / "batch.jsonl"
        path.write_text(json.dumps(demo_bugs()[0].to_dict()) + "\n{bad\n", encoding="utf-8")
        for extra in [("--strict",), ("--strict", "--dry-run"), ("--dry-run",)]:
            rc, _ = self.run_cli("import", str(path), *extra)
            self.assertEqual(rc, 2 if "--strict" in extra else 0)
            self.assertFalse(Path(self.db).exists())
        self.assertEqual(self.run_cli("import", str(path))[0], 0)
        with Store(self.db) as store:
            self.assertEqual(len(store.list_bugs()), 1)

    def test_invalid_records_cannot_hide_open_bugs(self):
        valid = demo_bugs()[0].to_dict()
        invalid = [dict(valid, status="unknown"), dict(valid, steps=[1, 2]),
                   dict(valid, actual="\ud800")]
        bugs, report = parse_json(json.dumps(invalid + [valid]))
        self.assertEqual(report.skipped, 3)
        self.assertEqual(len(bugs), 1)
        with self.assertRaises(ValueError):
            parse_json('{"items": []}')

    def test_bulk_failure_rolls_back_bugs_and_history(self):
        def interrupted():
            yield demo_bugs()[0]
            raise RuntimeError("interrupted")

        with Store(self.db) as store:
            store.add_bug(demo_bugs()[1])
            with self.assertRaises(RuntimeError):
                store.bulk_insert(interrupted())
            self.assertEqual(len(store.list_bugs()), 1)
            self.assertEqual(len(store.all_history()), 1)


class TestProtection(CliCase):
    def test_live_backup_includes_every_table_and_can_be_reopened(self):
        self.seed()
        target = Path(self.tmp.name) / "out" / "版本 #1.db"
        with Store(self.db) as source:
            source.save_template("regression", "{}")
            source.add_note(1, "qa", "test passed")
            source.check_item(1)
            self.assertEqual(self.run_cli("backup", "--out", str(target))[0], 0)
            with Store(target) as copy:
                self.assertEqual(copy.list_bugs(), source.list_bugs())
                self.assertEqual(copy.all_history(), source.all_history())
                self.assertEqual(copy.list_checks("2.4.0"), source.list_checks("2.4.0"))
                self.assertEqual(copy.list_templates(), source.list_templates())
                copy.delete_bug(1)
                self.assertIsNotNone(source.get_bug(1))

    def test_missing_source_does_not_create_database(self):
        dest = Path(self.tmp.name) / "copy.db"
        self.assertEqual(self.run_cli("backup", "--out", str(dest))[0], 2)
        self.assertFalse(dest.exists())
        self.assertFalse(Path(self.db).exists())

    def test_backup_rejects_invalid_source_and_existing_target(self):
        dest = Path(self.tmp.name) / "copy.db"
        Path(self.db).write_bytes(b"not a database")
        self.assertEqual(self.run_cli("backup", "--out", str(dest))[0], 2)
        self.assertFalse(dest.exists())
        Path(self.db).unlink()
        self.seed()
        dest.write_bytes(b"keep this file")
        self.assertEqual(self.run_cli("backup", "--out", str(dest))[0], 2)
        self.assertEqual(dest.read_bytes(), b"keep this file")

    def test_writers_refuse_active_database_and_sidecars(self):
        self.seed()
        for dest in (self.db, self.db + "-wal", self.db + "-journal", self.db + "-shm"):
            for args in [("export", "--out"), ("gate", "--release", "rc", "--report"),
                         ("backup", "--out")]:
                rc, _ = self.run_cli(*args, dest)
                self.assertEqual(rc, 2)
        with Store(self.db) as store:
            self.assertEqual(len(store.list_bugs()), 8)

    def test_demo_preserves_checklist_and_template_only_databases(self):
        with Store(self.db) as store:
            store.save_template("mine", "{}")
            self.assertEqual(self.run_cli("demo")[0], 1)
            store.delete_template("mine")
            store.add_check("rc", "verify")
            self.assertEqual(self.run_cli("demo")[0], 1)
            self.assertEqual(store.check_progress("rc"), (0, 1))

    def test_sort_alone_is_not_a_bulk_filter(self):
        self.seed()
        self.assertEqual(self.run_cli("bulk", "rm", "--sort", "title", "--yes")[0], 2)
        for action in ("assign", "tag", "untag", "set-status"):
            self.assertEqual(self.run_cli("bulk", action, "--ids", "1")[0], 2)
        with Store(self.db) as store:
            self.assertEqual(len(store.list_bugs()), 8)

    def test_dashboard_escapes_attributes_and_omits_private_fields(self):
        bug = demo_bugs()[0]
        bug.module = 'A"><script>alert(42)</script>'
        bug.assignee = "</td><img src=x>"
        bug.steps = "private reproduction steps"
        page = to_html([bug])
        self.assertEqual(page.count("<script>"), 1)
        self.assertNotIn("<img", page)
        self.assertNotIn(bug.steps, page)
        self.assertIn('data-groups="open s1"', page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("https://", page)

    def test_local_dashboard_serves_fresh_rows_and_rejects_other_paths(self):
        with Store(self.db) as store:
            handler = make_handler(store)

            def fetch(path):
                conn = Mock()
                conn.makefile.return_value = io.BytesIO(
                    f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode()
                )
                handler(conn, ("127.0.0.1", 7777), Mock())
                return b"".join(call.args[0] for call in conn.sendall.call_args_list)

            self.assertIn("暂无缺陷数据".encode(), fetch("/"))
            store.add_bug(demo_bugs()[0])
            page = fetch("/index.html")
            self.assertIn(b"Cache-Control: no-store", page)
            self.assertIn(demo_bugs()[0].title.encode(), page)
            self.assertIn(b"404 Not Found", fetch("/other"))

    def test_dynamic_port_url(self):
        with Store(self.db) as store, patch("buglens.web.http.server.HTTPServer") as server:
            server.return_value.server_address = ("127.0.0.1", 43123)
            _, url = serve(store, port=0, open_browser=False)
            self.assertEqual(url, "http://127.0.0.1:43123/")

    def test_failure_writes_no_partial_json(self):
        self.seed()
        stdout = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            rc = main(["--db", self.db, "gate", "--format", "json", "--release", "rc",
                       "--report", self.db])
        self.assertEqual(rc, 2)
        self.assertEqual(stdout.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
