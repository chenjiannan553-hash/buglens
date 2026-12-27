"""Strict CI gate input must never silently initialize a missing snapshot."""

import io
import json
import os
import sqlite3
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET

from buglens.cli import main
from tests.test_cli import CliCase


class TestExistingGateDB(CliCase):
    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def strict(self, *args, db=None, fmt="json"):
        prefix = ["--db", str(db)] if db is not None else []
        return self.invoke(*prefix, "gate", "--release", "rc", "--require-existing-db",
                           "--format", fmt, *args)

    def assert_bad_input(self, result):
        code, stdout, stderr = result
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("数据库", stderr)

    def test_missing_explicit_path_creates_nothing(self):
        db = Path(self.tmp.name) / "missing" / "snapshot.db"
        report = Path(self.tmp.name) / "output" / "gate.json"
        self.assert_bad_input(self.strict("--report", str(report), db=db))
        self.assertFalse(db.parent.exists())
        self.assertFalse(report.parent.exists())

    def test_missing_environment_path_and_default(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.dict(os.environ, {"BUGLENS_DB": str(root / "missing" / "snapshot.db")}):
                self.assert_bad_input(self.strict())
                self.assertFalse((root / "missing").exists())
            with patch.dict(os.environ, {"BUGLENS_DB": ""}), patch("buglens.db.Path.cwd", return_value=root):
                self.assert_bad_input(self.strict())
                self.assertFalse((root / "buglens.db").exists())

    def test_invalid_inputs_do_not_change_file_or_report(self):
        report = Path(self.tmp.name) / "gate.json"
        report.write_text("previous report", encoding="utf-8")
        for name, contents in [("empty.db", b""), ("invalid.db", b"not sqlite")]:
            with self.subTest(name=name):
                db = Path(self.tmp.name) / name
                db.write_bytes(contents)
                self.assert_bad_input(self.strict("--report", str(report), db=db))
                self.assertEqual(db.read_bytes(), contents)
                self.assertEqual(report.read_text(encoding="utf-8"), "previous report")

    def test_partial_schema_rejected_even_when_tables_exist(self):
        db = Path(self.db)
        with closing(sqlite3.connect(str(db))) as conn:
            conn.executescript("CREATE TABLE bugs(id); CREATE TABLE history(id); "
                               "CREATE TABLE checklist(id);")
        before = db.read_bytes()
        self.assert_bad_input(self.strict(db=db))
        self.assertEqual(db.read_bytes(), before)

    def test_valid_clean_snapshot_supports_formats_and_checklist(self):
        self.assertEqual(self.run_cli("init")[0], 0)
        db = Path(self.db)
        before = db.read_bytes()
        code, stdout, stderr = self.strict(db=db)
        self.assertEqual((code, stderr), (0, ""))
        self.assertTrue(json.loads(stdout)["passed"])
        code, stdout, _ = self.strict("--require-checklist", db=db)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(stdout)["blockers"], ["checklist"])
        code, stdout, _ = self.strict(db=db, fmt="text")
        self.assertEqual(code, 0)
        self.assertIn("可以发布", stdout)
        self.assertEqual(db.read_bytes(), before)

    def test_blocking_snapshot_junit_report_and_database_unchanged(self):
        self.seed()
        db = Path(self.db)
        before = db.read_bytes()
        report = Path(self.tmp.name) / "report.xml"
        code, stdout, stderr = self.strict("--report", str(report), db=db, fmt="junit")
        self.assertEqual((code, stderr), (1, ""))
        self.assertGreater(int(ET.fromstring(stdout).get("failures")), 0)
        self.assertEqual(stdout.strip(), report.read_text(encoding="utf-8").strip())
        self.assertEqual(db.read_bytes(), before)

    def test_special_filename_and_legacy_initialization(self):
        # '?' is not legal in Windows filenames; '#' and '%' still need URI encoding.
        name = "snapshot 空格 # 100%" + ("?" if os.name != "nt" else "") + ".db"
        db = Path(self.tmp.name) / name
        code, stdout, _ = self.invoke("--db", str(db), "gate", "--release", "rc",
                                      "--format", "json")
        self.assertEqual(code, 0)
        self.assertTrue(db.is_file())
        code, stdout, stderr = self.strict(db=db)
        self.assertEqual((code, stderr), (0, ""))
        self.assertTrue(json.loads(stdout)["passed"])
