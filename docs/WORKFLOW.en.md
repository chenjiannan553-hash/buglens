# Try a release check with BugLens

[中文使用手册](USAGE.md) · [Example CSV](../examples/sample.csv) · [MIT license](../LICENSE)

BugLens is a local issue tracker for teams that want a repeatable release check. It runs on Python 3.9+ with the standard library and stores data in SQLite. No account or service is required.

## Run a complete example

From a checkout of this branch, run the following command.

```sh
python3 scripts/check-release.py
```

The script uses a temporary database and removes it on exit. It verifies all three decisions below. The script itself returns zero when the decisions match expectations.

| Input | Expected gate exit code | Reason |
| --- | --- | --- |
| An unfinished regression check | 1 | `checklist` |
| All checks completed | 0 | No blocking rules failed |
| A new critical issue from the sample CSV | 1 | `open_s1` |

## Explore the dashboard

```sh
python3 -m buglens --db buglens-demo.db demo
python3 -m buglens --db buglens-demo.db serve
```

The read-only dashboard listens on the loopback interface. Select the S1 counter to see three unresolved critical issues. Combine it with the module or status selector to narrow the list. The footer shows how many rows match. Stop the server with Ctrl+C. To reuse an existing demo database, skip the first command.

To create an offline report, limit the data before sharing it. Rows hidden in the browser remain in the HTML file.

```sh
python3 -m buglens --db buglens-demo.db export --format html --open-only --out export/open.html
```

## Connect a release gate to CI

Prepare a current database snapshot before running CI. Make sure the job can read the intended file. By default, an incorrect path can create an empty database. Use `--require-existing-db` to open an initialized BugLens database read-only: missing or invalid core tables cause exit code 2, without creating a database or report. Combine it with `--require-checklist` to also block an empty checklist. SQLite may still need access to WAL sidecar files for a live database. The release name selects a checklist. Defect checks consider the entire database.

```sh
python3 -m buglens --db buglens-demo.db gate --release 2.4.0 --require-existing-db --require-checklist --format json
python3 -m buglens --db buglens-demo.db gate --release 2.4.0 --require-existing-db --format junit --report export/gate.xml
```

Run these examples separately. Both return 1 for the demo data. In a real pipeline, preserve the gate exit code and collect the report even if the gate blocks deployment.

- JSON output includes `passed`, `blockers`, `warnings` and `checks`. Use stable rule keys and `bug_ids` to locate the relevant defects. Some human-readable messages are in Chinese.
- JUnit reports blocking failures as failed test cases and warnings as skipped cases.
- A missing checklist gives a warning by default. Use `--require-checklist` to block releases without acceptance evidence. An incomplete checklist always blocks a release.

## Keep a restorable copy

```sh
python3 -m buglens --db buglens-demo.db backup --out export/before.db
python3 -m buglens --db export/before.db stats
python3 -m buglens --db buglens-demo.db import examples/sample.csv --strict --dry-run
```

Backup requires a fresh destination and retains IDs, timestamps, history, checklists and templates. To resume work, copy the snapshot to a fresh location and pass the working copy to `--db`. CSV, TSV, JSON and JSONL imports append new records. Use `--strict` to reject a batch if any record fails validation.

## Contributing

[Report a problem or share field feedback](https://github.com/chenjiannan553-hash/buglens/issues/new/choose). Include the command, expected result, actual output and Python version. Remove private records, credentials and company URLs.

To contribute a fix, add a regression test and run the following from the repository root.

```sh
python3 -m unittest discover -s tests -t .
python3 scripts/smoke-features.py
python3 scripts/check-release.py
```

Keep runtime dependencies limited to the standard library. Place SQLite access in `buglens/db.py`. Document any changed exit codes or blocking rules in the [usage guide](USAGE.md).
