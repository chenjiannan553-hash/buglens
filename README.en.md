# BugLens

[简体中文](README.md) · English

**A local bug tracker and release gate for Python 3.9+.** BugLens keeps defects and release checklists in SQLite and gives CI an exit code when a release is blocked. No runtime dependencies, service account, or network access required.

- **Capture reproducible bugs.** Validate required fields and flag likely duplicates when a report is submitted.
- **Track what happened.** Move bugs through explicit states and keep a history of changes.
- **Check a release in CI.** Evaluate unresolved severity blockers and checklist completion with `buglens gate`; output text, JSON or JUnit XML.
- **Share results.** Export reports or open the read-only dashboard on localhost.

## Try it in an isolated database

Run these commands in Bash or Zsh with Python 3.9 or newer:

```sh
git clone https://github.com/chenjiannan553-hash/buglens.git
cd buglens
demo_dir="$(mktemp -d)"

python3 -m buglens --db "$demo_dir/buglens.db" demo
python3 -m buglens --db "$demo_dir/buglens.db" stats
python3 -m buglens --db "$demo_dir/buglens.db" gate --release 2.4.0
```

The demo intentionally contains blockers: the last command should return exit code **1**. A passing release gate returns **0**. To inspect the demo in a browser, run:

```sh
python3 -m buglens --db "$demo_dir/buglens.db" serve --port 8770
```

Then open http://127.0.0.1:8770. Stop the local server with Ctrl+C. Some CLI output is currently in Chinese; the exit codes are language-independent.

## Use it in your project

From this checkout, run `python3 -m pip install .` to install the `buglens` command. Start with `buglens --help` and `buglens gate --help`.

For a complete release example, JSON/JUnit integration, backups and strict import, see the [English workflow](docs/WORKFLOW.en.md).

See the [command reference](README.md#命令速查), [feature list](docs/FEATURES.md), and [contribution guide](CONTRIBUTING.md). BugLens is distributed under the [MIT License](LICENSE).
