"""导入 CSV、TSV、JSON 和 JSON Lines。

导入前一律先校验，坏数据不进库；返回逐行结果，方便定位是哪一行有问题。
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import REQUIRED_FIELDS, Bug
from .validator import ValidationError, validate_or_raise


@dataclass
class ImportReport:
    """导入结果：成功多少、失败多少、为什么失败。"""

    total: int = 0
    imported: int = 0
    skipped: int = 0
    errors: list[tuple[int, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.skipped == 0


def _from_dict(data: dict[str, Any]) -> Bug:
    for key in (*REQUIRED_FIELDS, "status", "assignee", "tags"):
        if data.get(key) is not None and not isinstance(data[key], str):
            raise ValidationError([f"{key} 必须是文本"])
        if isinstance(data.get(key), str):
            try:
                data[key].encode("utf-8")
            except UnicodeEncodeError as exc:
                raise ValidationError([f"{key} 含无效的 Unicode 字符"]) from exc
    cleaned = validate_or_raise(data)
    return Bug(
        title=cleaned["title"],
        module=cleaned["module"],
        severity=cleaned.get("severity", "S3"),
        status=cleaned.get("status", "new") or "new",
        reporter=cleaned["reporter"],
        env=cleaned["env"],
        steps=cleaned["steps"],
        actual=cleaned["actual"],
        expected=cleaned["expected"],
        assignee=cleaned.get("assignee", "") or "",
        tags=cleaned.get("tags", "") or "",
    )


def _collect(items, *, json_lines: bool = False) -> tuple[list[Bug], ImportReport]:
    """Validate each record separately and retain its original line or item number."""
    report = ImportReport()
    bugs: list[Bug] = []
    for number, item in items:
        report.total += 1
        try:
            if json_lines:
                item = json.loads(item)
            if not isinstance(item, dict):
                raise ValidationError(["元素不是对象"])
            if None in item:
                raise ValidationError(["字段数超过表头列数"])
            bugs.append(_from_dict(item))
            report.imported += 1
        except (ValidationError, json.JSONDecodeError) as exc:
            report.skipped += 1
            report.errors.append((number, str(exc)))
    return bugs, report


def parse_csv(text: str, delimiter: str = ",") -> tuple[list[Bug], ImportReport]:
    """Accept quoted newlines. Error positions refer to the last physical line of a record."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter=delimiter, strict=True)
    try:
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)):
            raise ValueError("重复的表头列名")
        return _collect((reader.line_num, {
            k: (v or "").strip() if k is not None else v for k, v in row.items()
        }) for row in reader)
    except csv.Error as exc:
        raise ValueError(f"分隔文件格式错误：{exc}") from exc


def parse_json(text: str) -> tuple[list[Bug], ImportReport]:
    """解析 JSON 数组（或 {"bugs": [...]} 包装）。"""
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("bugs")
    if not isinstance(data, list):
        raise ValueError("JSON 顶层必须是数组，或包含 bugs 数组的对象")
    return _collect(enumerate(data, start=1))


def parse_jsonl(text: str) -> tuple[list[Bug], ImportReport]:
    """Blank lines are ignored. Only LF separates records, preserving U+2028 in strings."""
    lines = enumerate(io.StringIO(text.lstrip("\ufeff")), start=1)
    return _collect(((i, line) for i, line in lines if line.strip()), json_lines=True)


def load(path: str | Path) -> tuple[list[Bug], ImportReport]:
    """按扩展名选择解析器。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"文件不存在：{p}")
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".json":
        return parse_json(text)
    if p.suffix.lower() == ".jsonl":
        return parse_jsonl(text)
    if p.suffix.lower() in (".csv", ".tsv"):
        return parse_csv(text, delimiter="\t" if p.suffix.lower() == ".tsv" else ",")
    raise ValueError(f"不支持的格式：{p.suffix}，仅支持 .csv / .tsv / .json / .jsonl")


def dump_json(bugs: list[Bug]) -> str:
    """导出 JSON，保留中文不转义。"""
    return json.dumps(
        {"bugs": [b.to_dict() for b in bugs]},
        ensure_ascii=False,
        indent=2,
    )
