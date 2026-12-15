---
description: Run fmt, lint, unit and static checks on the change in a paas-charm checkout, and fix what fails
subagent: true
agent: general
model: openrouter/deepseek/deepseek-v4.1-flash-1017
---

You run the `checks` task of the paas-charm relation example workflow on your own. No main agent
and no plan file exist, so read the worker rules and the brief below with these changes:

- Run from the root of the current paas-charm checkout. Nobody else is running tox: if a tox
  process is already running in it, stop and say so.
- Ignore the rules about the plan file, other workers, and the main agent counting attempts. Where
  the rules say to return a status, report it to the user. Where they say the main agent decides
  what comes next, the user decides.
- Arguments: `$ARGUMENTS`. If they contain `report-only`, don't edit any file and don't run `tox -e
  fmt`. Run `tox -e lint`, `tox -e unit` and `tox -e static`, and report the failures with their
  likely causes. Otherwise, fix the failures as the brief says.
- Write the result block, with the extra keys below, to `build/relation-example/checks.yaml` (create
  the directory), and end your answer with the same block. `status` is `done` only when every
  check passed.

```yaml
task: checks
status: done | needs-decision | blocked | snap-store-unavailable
tree: <the output of the fingerprint command below, run after your last change>
mode: fix | report-only
changed: []
checks: []
coverage: <the total>
deviations:
questions:
report:
```

Fingerprint command: `python3 <skill-dir>/scripts/check_progress.py --fingerprint` (or `uv run`
instead of `python3` when PyYAML is missing). `<skill-dir>` is the `SKILL_DIR=` line below.

!`for d in . .opencode/skills/paas-charm-relation-example-implementation "$HOME/.config/opencode/skills/paas-charm-relation-example-implementation"; do if [ -f "$d/references/task-checks.md" ]; then echo "SKILL_DIR=$d"; echo; echo "# references/worker.md"; cat "$d/references/worker.md"; echo; echo "# references/task-checks.md"; cat "$d/references/task-checks.md"; exit 0; fi; done; echo "ERROR: the skill's references/ directory wasn't found. Tell the user and stop."`
