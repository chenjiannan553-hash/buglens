"""A standalone, read-only board. All filters run locally on the displayed fields."""

from __future__ import annotations

from html import escape

from .models import SEVERITIES, STATUS_LABELS, Bug
from .stats import OPEN_STATUSES, Summary, summarize

CSS = """
:root {
  color-scheme: light dark;
  --paper: #f3f6f9; --surface: white; --ink: #172940; --muted: #53677e;
  --line: #dce4ec; --accent: #086c62; --wash: #e3f5ef; --urgent: #b62a42;
  --orange: #9a4c0a; --blue: #2459a6;
}
@media (prefers-color-scheme: dark) {
  :root {
    --paper: #0f1924; --surface: #172535; --ink: #edf4ff; --muted: #adc0d5;
    --line: #304253; --accent: #70e3c7; --wash: #163e3c; --urgent: #ff8ea0;
    --orange: #ffc079; --blue: #94bcff;
  }
}
* { box-sizing: border-box }
body { margin: 0; font: 14px/1.55 system-ui, sans-serif; background: var(--paper); color: var(--ink) }
main { width: min(1140px, 94vw); margin: 36px auto 64px }
header, .brand, .toolbar, footer { display: flex; align-items: center; gap: 10px; flex-wrap: wrap }
header, footer { justify-content: space-between }
.brand { font-size: 17px; font-weight: 750; letter-spacing: -.5px }
.logo { width: 18px; height: 18px; border-radius: 50%; border: 4px solid var(--accent); position: relative }
.logo:after { content: ""; position: absolute; width: 9px; height: 4px; background: var(--accent);
  bottom: -5px; right: -8px; transform: rotate(45deg); border-radius: 2px }
h1 { font-size: clamp(24px, 3vw, 32px); margin: 22px 0 16px; overflow-wrap: anywhere }
label, .meta, th, footer, .id { font-size: 13px; color: var(--muted) }
.totals { display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 22px }
.metric, section { background: var(--surface); border: 1px solid var(--line); border-radius: 14px }
.metric { padding: 15px 18px; text-align: left; color: var(--muted); font-size: 13px }
.metric strong { display: block; color: var(--ink); font-size: 27px; font-weight: 650; margin-top: 4px }
.metric[data-scope=s1] strong, .S1 { color: var(--urgent) }
.S2 { color: var(--orange) } .S3 { color: var(--blue) } .S4 { color: var(--muted) }
button, select, input { font: inherit; background: var(--surface); color: var(--ink); max-width: 100% }
button, select { cursor: pointer }
button:hover, button[aria-pressed=true] { background: var(--wash); border-color: var(--accent); color: var(--accent) }
:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px }
.toolbar { align-items: flex-end; padding: 18px }
label { min-width: 0; flex: 1 1 120px }
label:first-child { flex: 2.5 1 240px }
select, input, #reset { border-radius: 8px; height: 38px; padding: 6px 10px; border: 1px solid var(--line) }
select, input { display: block; width: 100%; font-size: 14px; margin-top: 5px }
#reset { color: var(--accent) }
table { border-collapse: collapse; width: 100%; text-align: left }
td, th { border-block: 1px solid var(--line); padding: 13px 12px; overflow-wrap: anywhere }
th { background: var(--paper); font-weight: 500; white-space: nowrap }
td:first-child, th:first-child { padding-left: 18px }
td:last-child, th:last-child { padding-right: 18px }
td:nth-child(3) { width: 39%; font-weight: 550 }
td:nth-child(6) { max-width: 140px }
tbody tr:hover { background: var(--wash) }
.tag { display: inline-block; background: var(--paper); border-radius: 5px; color: var(--muted);
  margin: 2px; font-size: 12px; padding: 2px 7px; max-width: 100% }
.level { font: bold 13px ui-monospace, monospace; white-space: nowrap }
.level:before { content: "●"; margin-right: 5px; font-size: 10px }
footer { padding: 13px 18px }
#empty { padding: 25px; text-align: center; color: var(--muted) }
[hidden] { display: none !important }
@media (max-width: 790px) {
  main { margin-top: 18px }
  .totals { grid-template-columns: repeat(2, 1fr); gap: 8px }
  .metric { padding: 10px 14px }
  .metric strong { font-size: 22px }
  .metric:last-child { grid-column: 1/-1; display: flex; justify-content: space-between; align-items: center }
  .metric:last-child strong { margin: 0 }
  .toolbar { padding: 12px; gap: 8px }
  label, label:first-child { flex-basis: calc(50% - 8px) }
  label:first-child { flex-basis: 100% }
  #reset { flex: 1 }
  thead { display: none }
  table, tbody { display: block }
  tr { display: flex; flex-wrap: wrap; gap: 8px 14px; border-top: 1px solid var(--line); padding: 14px }
  td, td:first-child, td:last-child { padding: 0; border: 0; max-width: 100% }
  td:nth-child(3) { width: 100%; font-size: 16px }
  td:nth-child(4):before { content: "模块 · " }
  td:nth-child(6):before { content: "处理人 · " }
  td:last-child:not(:empty) { width: 100% }
}
@media print { .toolbar, #reset { display: none } tr { break-inside: avoid } }
"""

SCRIPT = """
(() => {
  const byId = id => document.getElementById(id);
  const records = Array.from(document.querySelectorAll("tbody tr"), row => ({
    row, text: Array.from(row.cells, cell => cell.textContent).join(" ").toLowerCase()
  }));
  const scopes = Array.from(document.querySelectorAll("[data-scope]"));
  let scope = "all";
  function apply() {
    const query = byId("query").value.trim().toLowerCase();
    const level = byId("severity").value;
    const status = byId("status").value;
    const module = byId("module").value;
    let count = 0;
    for (const {row, text} of records) {
      const data = row.dataset;
      const visible = (scope === "all" || data.groups.split(" ").includes(scope))
        && (!level || level === data.severity) && (!status || status === data.status)
        && (!module || module === data.module) && text.includes(query);
      row.hidden = !visible;
      if (visible) count++;
    }
    for (const button of scopes) {
      button.setAttribute("aria-pressed", String(button.dataset.scope === scope));
    }
    byId("empty").hidden = count > 0;
    byId("count").textContent = "显示 " + count + " / " + records.length + " 条";
  }
  const form = byId("filters");
  form.addEventListener("submit", event => event.preventDefault());
  form.addEventListener("input", apply);
  form.addEventListener("change", apply);
  byId("reset").addEventListener("click", () => {
    form.reset();
    scope = "all";
    apply();
  });
  for (const button of scopes) {
    button.addEventListener("click", () => {
      scope = button.dataset.scope === scope ? "all" : button.dataset.scope;
      apply();
    });
  }
  form.hidden = false;
  apply();
})();
"""


def _row(bug: Bug) -> str:
    groups = []
    if bug.status in OPEN_STATUSES:
        groups.append("open")
        if bug.severity == "S1":
            groups.append("s1")
        if not bug.assignee:
            groups.append("unassigned")
    level = escape(bug.severity)
    status = escape(STATUS_LABELS.get(bug.status, bug.status))
    tags = " ".join(f'<span class="tag">{escape(t)}</span>' for t in bug.tag_list)
    return (
        f'<tr data-groups="{" ".join(groups)}" data-status="{escape(bug.status)}" '
        f'data-severity="{level}" data-module="{escape(bug.module)}">'
        f'<td class="id">#{escape(str(bug.id))}</td>'
        f'<td><span class="level {level}">{level}</span></td>'
        f'<td>{escape(bug.title)}</td><td>{escape(bug.module)}</td>'
        f'<td>{status}</td><td>{escape(bug.assignee or "—")}</td><td>{tags}</td></tr>'
    )


def _options(pairs) -> str:
    return "".join(f'<option value="{escape(k)}">{escape(v)}</option>' for k, v in pairs)


def to_html(bugs: list[Bug], summary: Summary | None = None, title: str = "缺陷看板") -> str:
    """Render a full table even in viewers that disable scripts."""
    summary = summary or summarize(bugs)
    metrics = [
        ("all", "全部缺陷", summary.total),
        ("open", "未闭环", summary.open_count),
        ("s1", "未闭环 S1", summary.open_s1),
        ("unassigned", "未指派 · 未闭环", summary.unassigned),
    ]
    buttons = "".join(
        f'<button type="button" class="metric" data-scope="{key}" '
        f'aria-pressed="{"true" if key == "all" else "false"}">{label}<strong>{n}</strong></button>'
        for key, label, n in metrics
    )
    rows = "\n".join(_row(bug) for bug in bugs)
    modules = sorted({bug.module for bug in bugs})
    empty = "没有匹配的缺陷，请调整筛选条件" if bugs else "暂无缺陷数据"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · BugLens</title>
<style>{CSS}</style>
</head>
<body>
<main>
<header><div class="brand"><span class="logo" aria-hidden="true"></span>BugLens</div>
<span class="meta">本地只读看板 · 共 {len(bugs)} 条</span></header>
<h1>{escape(title)}</h1>
<div class="totals">
  {buttons}
  <div class="metric">平均滞留（天）<strong>{summary.avg_age_days}</strong></div>
</div>
<section aria-label="缺陷明细">
<form class="toolbar" id="filters" hidden>
  <label>搜索<input id="query" type="search" placeholder="标题、编号、处理人或标签"></label>
  <label>级别<select id="severity"><option value="">全部级别</option>
    {_options((v, v) for v in SEVERITIES)}</select></label>
  <label>状态<select id="status"><option value="">全部状态</option>
    {_options(STATUS_LABELS.items())}</select></label>
  <label>模块<select id="module"><option value="">全部模块</option>
    {_options((v, v) for v in modules)}</select></label>
  <button type="button" id="reset">重置</button>
</form>
<table aria-label="缺陷列表">
  <thead><tr><th>编号</th><th>级别</th><th>标题</th><th>模块</th>
  <th>状态</th><th>处理人</th><th>标签</th></tr></thead>
  <tbody>{rows}</tbody>
</table>
<p id="empty" {"hidden" if bugs else ""}>{empty}</p>
<footer><span id="count" role="status">共 {len(bugs)} 条</span><span>顶部统计基于全部记录</span></footer>
</section>
</main>
<script>{SCRIPT}</script>
</body>
</html>
"""
