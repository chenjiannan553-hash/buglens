"""导出：Markdown / CSV / HTML 看板。

三个格式覆盖三种场景：
- Markdown：贴进周报、PR、Issue
- CSV：给别人在 Excel 里继续加工
- HTML：单文件看板，`buglens serve` 也复用它
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from .dashboard import to_html as to_html
from .models import SEVERITIES, STATUS_LABELS, Bug
from .stats import Summary


EXPORT_FIELDS = [
    "id", "title", "module", "severity", "status", "reporter", "assignee",
    "env", "steps", "actual", "expected", "tags", "created_at", "updated_at",
]


def to_csv(bugs: list[Bug]) -> str:
    """导出 CSV 字符串（含表头，UTF-8 BOM 由写文件方处理）。"""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=EXPORT_FIELDS, lineterminator="\n")
    writer.writeheader()
    for bug in bugs:
        row = bug.to_dict()
        writer.writerow({k: row.get(k, "") for k in EXPORT_FIELDS})
    return buf.getvalue()


def to_markdown(bugs: list[Bug], summary: Summary | None = None, title: str = "缺陷报告") -> str:
    """生成 Markdown 报告：概览 + 明细 + 建议动作。"""
    lines = [f"# {title}", ""]
    if summary:
        lines += [
            f"- 总计：**{summary.total}** 条",
            f"- 未闭环：**{summary.open_count}** 条（{summary.open_rate}%）",
            f"- S1 未闭环：**{summary.open_s1}** 条",
            f"- 未指派：**{summary.unassigned}** 条",
            f"- 平均滞留：**{summary.avg_age_days}** 天",
            "",
            "## 分布",
            "",
            "| 维度 | 值 | 数量 |",
            "| --- | --- | --- |",
        ]
        for sev in SEVERITIES:
            if summary.by_severity.get(sev):
                lines.append(f"| 严重级别 | {sev} | {summary.by_severity[sev]} |")
        for st, n in summary.by_status.items():
            lines.append(f"| 状态 | {STATUS_LABELS.get(st, st)} | {n} |")
        for mod, n in summary.by_module.items():
            lines.append(f"| 模块 | {mod} | {n} |")
        lines.append("")

    lines += [
        "## 明细",
        "",
        "| ID | 级别 | 状态 | 模块 | 标题 | 处理人 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for bug in bugs:
        lines.append(
            f"| #{bug.id} | {bug.severity} | {STATUS_LABELS.get(bug.status, bug.status)} "
            f"| {bug.module} | {_md(bug.title)} | {bug.assignee or '—'} |"
        )

    s1_open = [b for b in bugs if b.severity == "S1" and b.status not in ("closed", "verified")]
    if s1_open:
        lines += ["", "## 需要立刻处理的 S1", ""]
        for bug in s1_open:
            lines += [
                f"### #{bug.id} {bug.title}",
                "",
                f"- 模块：{bug.module}",
                f"- 环境：{bug.env}",
                f"- 复现步骤：{_md(bug.steps)}",
                f"- 实际：{_md(bug.actual)}",
                f"- 期望：{_md(bug.expected)}",
                "",
            ]
    return "\n".join(lines)


def _md(text: str) -> str:
    return str(text).replace("\n", "<br>").replace("|", "\\|")


def write(path: str | Path, content: str, bom: bool = False) -> Path:
    """写文件，CSV 默认加 BOM 以便 Excel 正确识别中文。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = ("\ufeff" + content) if bom else content
    p.write_text(data, encoding="utf-8")
    return p
