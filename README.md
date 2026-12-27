# BugLens

简体中文 · [English](README.en.md)

**本地缺陷跟踪与发布验收工具。** 用一条命令检查发布条件，查看哪些缺陷和验收项仍在阻断上线。

![python](https://img.shields.io/badge/python-3.9%2B-blue)
![deps](https://img.shields.io/badge/dependencies-0-brightgreen)
![license](https://img.shields.io/badge/license-MIT-blue)

[![CI](https://github.com/chenjiannan553-hash/buglens/actions/workflows/ci.yml/badge.svg)](https://github.com/chenjiannan553-hash/buglens/actions/workflows/ci.yml)

---

## 从一次发布检查开始

[English workflow](docs/WORKFLOW.en.md) · [使用手册](docs/USAGE.md) · [报告问题或分享使用体验](https://github.com/chenjiannan553-hash/buglens/issues/new/choose) · [参与贡献](CONTRIBUTING.md)

BugLens 把缺陷和验收记录保存在本地 SQLite 文件中。测试人员可以在浏览器筛选待处理的问题，构建脚本可以读取 JSON 或 JUnit XML，判断是否继续发布。运行时只需 Python 3.9 或以上版本。

在仓库根目录运行 `python3 scripts/check-release.py`，脚本会在临时目录演示一次发布，退出时自动清理。你会看到三次检查的结果。

| 场景 | 发布结果 | 触发规则 |
| --- | --- | --- |
| 回归检查尚未完成 | 阻断 | `checklist` |
| 完成验收，当前没有阻断缺陷 | 放行 | 全部阻断规则通过 |
| 导入示例 CSV 后出现新的 S1 | 再次阻断 | `open_s1` |

[查看可执行示例](scripts/check-release.py) · [查看示例数据](examples/sample.csv) · [查看版本变化](CHANGELOG.md)

---

## 功能

| 模块 | 能力 | 命令 |
| --- | --- | --- |
| 结构化录入 | 8 个必填字段强校验，一次报全所有问题 | `add` / `add -i` |
| 状态机 | 7 状态、显式流转表，非法迁移拒绝并给出可选目标 | `set` |
| 审计留痕 | 每次状态变更记录操作人、备注、时间 | `show` |
| 指纹查重 | 标题 55% + 步骤 30% + 实际结果 15% 加权相似度 | `add` 自动 / `dedupe` |
| 发布门禁 | 可要求验收清单，输出文本、JSON 或 JUnit XML | `gate` |
| 验收清单 | 按版本管理 Checklist，联动门禁 | `check` |
| 多维查询 | 状态/级别/模块/处理人/标签/关键词六维组合 | `list` / `search` |
| 统计看板 | 分布、条形图、滞留时长、新增趋势 | `stats --trend 7` |
| 五种导出 | Markdown / CSV / HTML / JSON / JSONL | `export` |
| 容错导入 | CSV / TSV / JSON / JSONL，支持整批校验 | `import --dry-run` |
| 本地看板 | 离线搜索与筛选、深色模式、窄屏布局 | `serve` |
| 完整备份 | 保留缺陷、历史、清单和模板，校验副本 | `backup` |
| 示例数据 | 一条命令造出可演示的数据集 | `demo` |
| **增量能力** | 批量操作、6 张报表、审计、模板、SLA、时间筛选等 **30 条** | `bulk` / `report` / `audit` / `template` / `tag` / `note` |
| 工程配套 | 自动化测试、三平台 CI 和 Ruff 检查 | — |

[1.1 功能清单](docs/FEATURES.md)记录上一版本的 30 项功能。1.2 沿用原有数据库结构。

---

## 快速上手

```bash
git clone https://github.com/chenjiannan553-hash/buglens.git
cd buglens

python3 scripts/check-release.py
python3 -m buglens --db buglens-demo.db demo
python3 -m buglens --db buglens-demo.db serve
```

浏览器打开本地看板后，点「未闭环 S1」查看 3 条阻断缺陷，再选择「账号」模块，可定位到一条登录故障。按 Ctrl+C 停止服务。重复试用时可直接启动已有示例库。

要保存到本地，或把结果提供给自动化工具，可运行以下命令。最后一条会因示例中的阻断项返回退出码 1。

```bash
python3 -m buglens --db buglens-demo.db backup --out export/before.db
python3 -m buglens --db buglens-demo.db export --open-only --format html --out export/open.html
python3 -m buglens --db buglens-demo.db gate --release 2.4.0 --require-checklist --format json
```

不需要 `pip install` 任何东西。想装成全局命令：

```bash
pip install .
buglens --help
```

---

## 如何判定发布条件

### 录入：缺一项就退回

```console
$ buglens add --title "登录挂了" --module 账号 --reporter 张三 \
    --env "" --steps "点一下" --actual "报错" --expected "不报错"

[X] 录入被退回，以下问题必须补齐：
  - 缺少必填字段：复现环境（env）
  - 标题过短（4 字符，至少 6）：'登录挂了'
  - 复现步骤过短（3 字符，至少 10）：'点一下'
  - 实际结果过短（2 字符，至少 4）：'报错'
  - 期望结果过短（3 字符，至少 4）：'不报错'
  - 复现步骤只有 1 步，至少需要 2 步（一行一步或用分号分隔）

$ echo $?
2
```

注意它**一次报全**，不会让你改一个再问下一个。

### 状态机：跳步不存在

```console
$ buglens set 6 fixed
[X] 不允许 已关闭 → 待验证。可选目标：reopened

$ buglens set 1 fixed --actor 李承 --note "已加防抖"
[OK] #1 修复中 → 待验证
```

```
new ──► triaged ──► in_progress ──► fixed ──► verified ──► closed
 │          │            │            │           │          │
 │          └────────────┴────────────┴───────────┴──────────┘
 │                              (误报/重复，可直达 closed)
 └──► reopened ──► triaged / in_progress
```

### 门禁：有退出码，能挂自动化

```console
$ buglens gate --release 2.4.0

发布门禁评估：2.4.0

  [FAIL] S1 清零 — 未闭环 S1：#8、#3、#1
  [PASS] S2 不超过 3 条 — 当前未闭环 S2 2 条
  [FAIL] 高级别已指派 — 1 条 S1/S2 未指派：#3
  [FAIL] 验收清单完成 — 已完成 0/5
  [PASS] 待验证不堆积 — 1 条待验证

结论：阻断发布。3 项未通过：S1 清零、高级别已指派、验收清单完成

$ echo $?
1
```

CI 建议同时使用 `--require-existing-db --require-checklist`：前者只读打开已初始化的 BugLens 数据库，路径错误或核心表缺失时退出 2，不创建数据库或报告；后者阻断空验收清单。默认行为保持不变。

规则表：

| # | 规则 | 阻断 | 说明 |
| --- | --- | --- | --- |
| 1 | S1 清零 | 是 | 未闭环 S1 一律阻断，不接受口头豁免 |
| 2 | S2 ≤ 阈值 | 是 | 默认 3，`--max-s2` 可调 |
| 3 | S1/S2 已指派 | 是 | 没人负责的高级别缺陷视为未处理 |
| 4 | 验收清单完成 | 有条件 | 有未完成项就阻断。空清单默认警告，`--require-checklist` 可改成阻断 |
| 5 | 待验证不堆积 | 否 | > 5 条给 WARN |

---

## 命令速查

| 命令 | 说明 | 例子 |
| --- | --- | --- |
| `init` | 初始化数据库 | `buglens init` |
| `add` | 录入缺陷 | `buglens add -i` |
| `list` | 条件列表 | `buglens list --severity S1 --status new` |
| `show` | 详情 + 流转历史 | `buglens show 3` |
| `set` | 变更状态 | `buglens set 3 triaged --actor 分诊员` |
| `assign` | 指派 | `buglens assign 3 李承` |
| `search` | 全文搜索 | `buglens search 回调` |
| `stats` | 统计概览 | `buglens stats --trend 14` |
| `dedupe` | 全量查重 | `buglens dedupe --threshold 0.8` |
| `gate` | 发布门禁 | `buglens gate --release 2.4.0 --report gate.txt` |
| `backup` | 创建完整备份 | `buglens backup --out export/rc1.db` |
| `report` | 机器可读报表 | `buglens report trend --days 7 --json` |
| `check` | 验收清单 | `buglens check add --release 2.4.0 --item "回归通过"` |
| `export` | 导出 | `buglens export --format html --out board.html` |
| `import` | 导入 | `buglens import data.jsonl --strict --dry-run` |
| `serve` | 本地看板 | `buglens serve --port 8770` |
| `demo` | 示例数据 | `buglens --db buglens-demo.db demo` |
| `rm` | 删除 | `buglens rm 5 --yes` |
| `config` | 当前配置 | `buglens config` |

退出码约定：

| 码 | 含义 |
| --- | --- |
| 0 | 成功 / 门禁通过 |
| 1 | 门禁阻断 / 目标不存在 |
| 2 | 校验失败 / 非法状态流转 / 数据库输入无效 |
| 3 | 疑似重复，需 `--force` 确认 |

---

## 挂到 Git 钩子上

`scripts/pre-push.sh` 会在推送前跑门禁，阻断项不为零就不让推：

```bash
cp scripts/pre-push.sh .git/hooks/pre-push
chmod +x .git/hooks/pre-push
```

```bash
# .git/hooks/pre-push
RELEASE="${BUGLENS_RELEASE:-next}"
buglens gate --release "$RELEASE" || {
  echo "门禁未通过，推送已中止。加 BUGLENS_SKIP_GATE=1 可临时跳过。"
  exit 1
}
```

---

## 数据模型

```
bugs ──1:N──► history          （状态流转审计）
  │
  └── checklist（按 release 分组，独立表）
```

| 表 | 关键字段 |
| --- | --- |
| `bugs` | title, module, severity(S1-S4), status, reporter, env, steps, actual, expected, assignee, tags |
| `history` | bug_id, from_status, to_status, actor, note, at |
| `checklist` | release, item, done, owner |
| `templates` | name, data, created_at |

数据库默认在 `./buglens.db`，用 `BUGLENS_DB` 环境变量或 `--db` 覆盖。

---

## 代码结构

```
buglens/
├── buglens/
│   ├── cli.py            argparse 入口
│   ├── models.py         数据类与常量
│   ├── db.py             SQLite 持久化，唯一的数据访问层
│   ├── validator.py      强校验
│   ├── state_machine.py  流转表
│   ├── dedupe.py         difflib 加权相似度
│   ├── gate.py           门禁规则
│   ├── stats.py          统计聚合
│   ├── report.py         导出与文件写入
│   ├── dashboard.py      离线 HTML 看板
│   ├── importer.py       CSV / TSV / JSON / JSONL 解析
│   ├── web.py            http.server 只读看板
│   ├── table.py          中文等宽表格
│   ├── extras.py         批量 / 报表 / 审计 / 模板（30 条增量能力）
│   └── demo.py           示例数据
├── tests/                自动化测试
├── scripts/              30 条能力端到端冒烟
├── docs/                 使用手册、架构说明、功能清单
└── .github/workflows/    CI
```

设计约束：**除 `db.py` 外任何模块都不碰 sqlite**，所以换存储只需改一个文件。

详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

---

## 反馈与贡献

欢迎分享真实使用体验，例如一次 CI 接入、一次从表格迁移的过程，或一项难以理解的门禁提示。请用匿名示例替换项目与人员信息，无需上传数据库。

- [使用反馈 / Field report](https://github.com/chenjiannan553-hash/buglens/issues/new?template=field_report.yml)
- [如何验证改动和提交贡献](CONTRIBUTING.md)

## 已知边界

- 单机单进程，没有并发写保护（SQLite 默认行为，多进程写会串行化）
- 不做账号与权限，"谁是测试谁能验证"靠流程约定而非技术强制
- 查重基于字符串相似度，语义相同但措辞完全不同的重复项会漏
- 看板只读，增删改走 CLI

这些是有意为之的取舍——每一条都是为了让工具能塞进一个文件里跑起来。

---

## License

[MIT](LICENSE)
