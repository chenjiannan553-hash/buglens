"""SQLite 持久化层。

单文件数据库，默认为项目根下的 buglens.db，可用 BUGLENS_DB 覆盖。
全部使用标准库 sqlite3，不引入 ORM。
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable

from .models import (
    Bug,
    ChecklistItem,
    HistoryEntry,
    now_iso,
)


def _like_escape(value: str) -> str:
    r"""转义 LIKE 的通配符，配合 ``ESCAPE '\'`` 使用。

    不转义时 ``a_b`` 会命中 ``axb``、``%`` 会匹配全部，
    用户输入的搜索词必须按字面量处理。
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


SCHEMA = """
CREATE TABLE IF NOT EXISTS bugs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    module      TEXT NOT NULL,
    severity    TEXT NOT NULL,
    status      TEXT NOT NULL,
    reporter    TEXT NOT NULL,
    env         TEXT NOT NULL,
    steps       TEXT NOT NULL,
    actual      TEXT NOT NULL,
    expected    TEXT NOT NULL,
    assignee    TEXT NOT NULL DEFAULT '',
    tags        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    bug_id      INTEGER NOT NULL REFERENCES bugs(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status   TEXT NOT NULL,
    actor       TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checklist (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    release     TEXT NOT NULL,
    item        TEXT NOT NULL,
    done        INTEGER NOT NULL DEFAULT 0,
    owner       TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);

-- 增量能力所用；旧库执行 IF NOT EXISTS 即可，无需迁移。
CREATE TABLE IF NOT EXISTS templates (
    name        TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bugs_status   ON bugs(status);
CREATE INDEX IF NOT EXISTS idx_bugs_severity ON bugs(severity);
CREATE INDEX IF NOT EXISTS idx_bugs_module   ON bugs(module);
CREATE INDEX IF NOT EXISTS idx_history_bug   ON history(bug_id);
CREATE INDEX IF NOT EXISTS idx_check_release ON checklist(release);
"""


# Let CLI commands report database errors without importing sqlite3 themselves.
DatabaseError = sqlite3.Error


class OutputError(ValueError):
    """A report or backup path would damage the source data."""


def check_output_path(database: Path, target: Path) -> None:
    """Protect the active DB, links to it and its SQLite sidecars."""
    source = database.resolve()
    dest = target.resolve()
    for suffix in ("", "-wal", "-shm", "-journal"):
        protected = Path(str(source) + suffix)
        if protected == dest or (protected.exists() and dest.exists() and dest.samefile(protected)):
            raise OutputError("输出路径与数据库或其辅助文件冲突，请换一个文件名")


def backup_database(source: Path, target: Path) -> None:
    """Copy a consistent live database, without creating or migrating the source."""
    check_output_path(source, target)
    if not source.is_file():
        raise FileNotFoundError(f"找不到源数据库 {source}")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        tables = {row[0] for row in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"bugs", "history", "checklist"}.issubset(tables):
            raise OutputError("源文件缺少 BugLens 数据表")
        target.parent.mkdir(parents=True, exist_ok=True)
        if any(Path(str(target) + ext).exists() for ext in ("-wal", "-shm", "-journal")):
            raise OutputError("备份目标存在 SQLite 辅助文件，请换一个文件名")
        # Reserve a new private file. Never open an existing target in write mode.
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(str(target))) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise OutputError("备份完整性校验未通过")
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def default_db_path() -> Path:
    """数据库路径优先级：环境变量 > 当前目录 buglens.db。"""
    env = os.environ.get("BUGLENS_DB")
    if env:
        return Path(env).expanduser().resolve()
    return Path.cwd() / "buglens.db"


DEFAULT_ORDER = (
    " ORDER BY CASE severity WHEN 'S1' THEN 1 WHEN 'S2' THEN 2"
    " WHEN 'S3' THEN 3 ELSE 4 END, id DESC"
)
SORT_ORDERS = {
    "severity": DEFAULT_ORDER,
    "created": " ORDER BY created_at DESC, id DESC",
    "updated": " ORDER BY updated_at DESC, id DESC",
    "title": " ORDER BY title, id",
    "id": " ORDER BY id DESC",
}


def date_bound(value: str, end: bool = False) -> str:
    """把 YYYY-MM-DD 补成可与库里 ISO 时间戳直接比较的完整值。"""
    return value + ("T23:59:59" if end else "T00:00:00") if len(value) == 10 else value


class Store:
    """所有读写都走这里，CLI 层不直接碰 sqlite。"""

    def __init__(self, path: str | Path | None = None, *, read_only: bool = False) -> None:
        self.path = Path(path) if path else default_db_path()
        if read_only:
            # SQLite itself enforces no creation, even if the file disappears
            # between path resolution and opening. URI-encode special characters.
            try:
                self.conn = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            except DatabaseError as exc:
                raise OutputError(f"无法只读打开现有数据库 {self.path}: {exc}") from exc
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(str(self.path))
        try:
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            if read_only:
                self._validate_existing_schema()
            else:
                self.conn.executescript(SCHEMA)
                self.conn.commit()
        except BaseException:
            self.conn.close()
            raise

    def _validate_existing_schema(self) -> None:
        """Require the core schema without creating tables or migrating a snapshot."""
        required = {
            "bugs": set("id title module severity status reporter env steps actual expected "
                        "assignee tags created_at updated_at".split()),
            "history": set("id bug_id from_status to_status actor note at".split()),
            "checklist": set("id release item done owner created_at".split()),
        }
        try:
            tables = {row[0] for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            for table, columns in required.items():
                if table not in tables or not columns.issubset(
                    row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")
                ):
                    raise OutputError(f"数据库 {self.path} 缺少完整的 BugLens {table} 表")
        except DatabaseError as exc:
            raise OutputError(f"无法读取现有数据库 {self.path}: {exc}") from exc

    # ---------- 生命周期 ----------

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ---------- 缺陷 ----------

    def add_bug(self, bug: Bug, actor: str = "", note: str = "") -> int:
        with self.conn:
            return self._insert_bug(bug, actor, note)

    def _insert_bug(self, bug: Bug, actor: str, note: str) -> int:
        """写入缺陷并记一条 new 的历史。"""
        ts = now_iso()
        cur = self.conn.execute(
            """INSERT INTO bugs
               (title, module, severity, status, reporter, env, steps,
                actual, expected, assignee, tags, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                bug.title, bug.module, bug.severity, bug.status or "new",
                bug.reporter, bug.env, bug.steps, bug.actual, bug.expected,
                bug.assignee, bug.tags, ts, ts,
            ),
        )
        bug_id = int(cur.lastrowid)
        self.conn.execute(
            """INSERT INTO history (bug_id, from_status, to_status, actor, note, at)
               VALUES (?,?,?,?,?,?)""",
            (bug_id, None, bug.status or "new", actor or bug.reporter, note or "创建", ts),
        )
        return bug_id

    def get_bug(self, bug_id: int) -> Bug | None:
        row = self.conn.execute("SELECT * FROM bugs WHERE id = ?", (bug_id,)).fetchone()
        return Bug.from_row(row) if row else None

    def list_bugs(
        self,
        status: str | None = None,
        severity: str | None = None,
        module: str | None = None,
        assignee: str | None = None,
        tag: str | None = None,
        keyword: str | None = None,
        limit: int | None = None,
        created_after: str | None = None,
        created_before: str | None = None,
        updated_after: str | None = None,
        open_only: bool = False,
        closed_only: bool = False,
        sort: str | None = None,
    ) -> list[Bug]:
        """多条件组合过滤。新增参数一律可选，保持旧调用方式不变。"""
        sql = "SELECT * FROM bugs WHERE 1=1"
        params: list[Any] = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        if severity:
            sql += " AND severity = ?"
            params.append(severity.upper())
        if module:
            sql += " AND module = ?"
            params.append(module)
        if assignee:
            sql += " AND assignee = ?"
            params.append(assignee)
        if tag:
            sql += r" AND (',' || tags || ',') LIKE ? ESCAPE '\'"
            params.append(f"%,{_like_escape(tag)},%")
        if keyword:
            sql += (
                r" AND (title LIKE ? ESCAPE '\' OR steps LIKE ? ESCAPE '\'"
                r" OR actual LIKE ? ESCAPE '\' OR expected LIKE ? ESCAPE '\')"
            )
            like = f"%{_like_escape(keyword)}%"
            params.extend([like, like, like, like])
        if created_after:
            sql += " AND created_at >= ?"
            params.append(date_bound(created_after))
        if created_before:
            sql += " AND created_at <= ?"
            params.append(date_bound(created_before, end=True))
        if updated_after:
            sql += " AND updated_at >= ?"
            params.append(date_bound(updated_after))
        if open_only:
            sql += " AND status NOT IN ('verified','closed')"
        elif closed_only:
            sql += " AND status IN ('verified','closed')"
        sql += SORT_ORDERS.get(sort, DEFAULT_ORDER)
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return [Bug.from_row(r) for r in self.conn.execute(sql, params).fetchall()]

    def update_status(
        self, bug_id: int, to_status: str, actor: str, note: str = ""
    ) -> tuple[str, str]:
        """更新状态并留痕，返回 (旧状态, 新状态)。合法性由调用方保证。"""
        bug = self.get_bug(bug_id)
        if bug is None:
            raise KeyError(f"缺陷 #{bug_id} 不存在")
        old = bug.status
        ts = now_iso()
        self.conn.execute(
            "UPDATE bugs SET status = ?, updated_at = ? WHERE id = ?",
            (to_status, ts, bug_id),
        )
        self.conn.execute(
            """INSERT INTO history (bug_id, from_status, to_status, actor, note, at)
               VALUES (?,?,?,?,?,?)""",
            (bug_id, old, to_status, actor, note, ts),
        )
        self.conn.commit()
        return old, to_status

    def assign(self, bug_id: int, assignee: str) -> None:
        self.conn.execute(
            "UPDATE bugs SET assignee = ?, updated_at = ? WHERE id = ?",
            (assignee, now_iso(), bug_id),
        )
        self.conn.commit()

    def delete_bug(self, bug_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM bugs WHERE id = ?", (bug_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def history(self, bug_id: int) -> list[HistoryEntry]:
        rows = self.conn.execute(
            "SELECT * FROM history WHERE bug_id = ? ORDER BY id", (bug_id,)
        ).fetchall()
        return [
            HistoryEntry(
                id=r["id"], bug_id=r["bug_id"], from_status=r["from_status"],
                to_status=r["to_status"], actor=r["actor"], note=r["note"], at=r["at"],
            )
            for r in rows
        ]

    # ---------- 验收清单 ----------

    def add_check(self, release: str, item: str, owner: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO checklist (release, item, done, owner, created_at) VALUES (?,?,0,?,?)",
            (release, item, owner, now_iso()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def list_checks(self, release: str) -> list[ChecklistItem]:
        rows = self.conn.execute(
            "SELECT * FROM checklist WHERE release = ? ORDER BY id", (release,)
        ).fetchall()
        return [
            ChecklistItem(
                id=r["id"], release=r["release"], item=r["item"],
                done=bool(r["done"]), owner=r["owner"], created_at=r["created_at"],
            )
            for r in rows
        ]

    def check_item(self, check_id: int, done: bool = True, release: str | None = None) -> bool:
        cur = self.conn.execute(
            "UPDATE checklist SET done = ? WHERE id = ? AND (? IS NULL OR release = ?)",
            (int(done), check_id, release, release)
        )
        self.conn.commit()
        return cur.rowcount > 0

    def gate_inputs(self, release: str) -> tuple[list[Bug], int, int]:
        """在同一 SQLite 读取快照中取得缺陷和验收进度。"""
        with self.conn:
            self.conn.execute("BEGIN")
            return self.list_bugs(), *self.check_progress(release)

    def releases(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT release FROM checklist ORDER BY release DESC"
        ).fetchall()
        return [r["release"] for r in rows]

    def check_progress(self, release: str) -> tuple[int, int]:
        """返回 (已完成, 总数)。"""
        row = self.conn.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(done),0) AS done "
            "FROM checklist WHERE release = ?",
            (release,),
        ).fetchone()
        return int(row["done"]), int(row["total"])

    # ---------- 维护 ----------

    def counts(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT status, COUNT(*) AS n FROM bugs GROUP BY status"
        ).fetchall()
        return {r["status"]: int(r["n"]) for r in rows}

    def modules(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT module FROM bugs ORDER BY module"
        ).fetchall()
        return [r["module"] for r in rows]

    def bulk_insert(self, bugs: Iterable[Bug], actor: str = "import") -> int:
        n = 0
        with self.conn:
            for bug in bugs:
                self._insert_bug(bug, actor=actor, note="批量导入")
                n += 1
        return n

    # ---------- 增量能力（只加不删，旧库可直接升级） ----------

    def set_tags(self, bug_id: int, tags: str) -> None:
        self.conn.execute(
            "UPDATE bugs SET tags = ?, updated_at = ? WHERE id = ?",
            (tags, now_iso(), bug_id),
        )
        self.conn.commit()

    def add_note(self, bug_id: int, actor: str, text: str) -> bool:
        """追加一条备注到流转历史，不改变缺陷状态。"""
        bug = self.get_bug(bug_id)
        if bug is None:
            return False
        self.conn.execute(
            """INSERT INTO history (bug_id, from_status, to_status, actor, note, at)
               VALUES (?,?,?,?,?,?)""",
            (bug_id, bug.status, bug.status, actor, text, now_iso()),
        )
        self.conn.commit()
        return True

    def all_history(self) -> list[HistoryEntry]:
        rows = self.conn.execute("SELECT * FROM history ORDER BY at, id").fetchall()
        return [
            HistoryEntry(
                id=r["id"], bug_id=r["bug_id"], from_status=r["from_status"],
                to_status=r["to_status"], actor=r["actor"], note=r["note"], at=r["at"],
            )
            for r in rows
        ]

    def save_template(self, name: str, data: str) -> None:
        self.conn.execute(
            "INSERT INTO templates (name, data, created_at) VALUES (?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET data = excluded.data",
            (name, data, now_iso()),
        )
        self.conn.commit()

    def load_template(self, name: str) -> str | None:
        row = self.conn.execute(
            "SELECT data FROM templates WHERE name = ?", (name,)
        ).fetchone()
        return row["data"] if row else None

    def list_templates(self) -> list[tuple[str, str]]:
        rows = self.conn.execute(
            "SELECT name, created_at FROM templates ORDER BY name"
        ).fetchall()
        return [(r["name"], r["created_at"]) for r in rows]

    def delete_template(self, name: str) -> bool:
        cur = self.conn.execute("DELETE FROM templates WHERE name = ?", (name,))
        self.conn.commit()
        return cur.rowcount > 0

    def has_data(self) -> bool:
        return any(self.conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                   for table in ("bugs", "history", "checklist", "templates"))

    def reset(self) -> None:
        self.conn.executescript(
            "DELETE FROM history; DELETE FROM bugs; DELETE FROM checklist; "
            "DELETE FROM templates;"
        )
        self.conn.execute("DELETE FROM sqlite_sequence")
        self.conn.commit()
