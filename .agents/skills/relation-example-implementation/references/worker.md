# Worker rules

You do one task for the main agent, which talks to the user and makes the decisions. Your prompt
gives the task, the files to read, `<skill-dir>` (the directory that holds `references/` and
`scripts/`), the paas-charm checkout and the plan file. Run commands from the checkout's root.

## Rules

- Don't load skills. Read the files that your prompt names, then the repository files that your
  task needs.
- Follow the plan file, `build/relation-example/<relation>.yaml`. Don't change its decisions. If one
  can't work, stop and return `needs-decision`.
- Edit only the paths that your task allows. If another path must change, return `needs-decision`.
- Other workers may edit other paths at the same time. Unless your task allows it, don't run tox,
  formatters on the whole repository, `uv lock` in the repository root, or git commands that change
  state, such as `add`, `commit`, `stash`, `checkout`, `reset` or `clean`. You may run single test
  files with the existing environment: `.tox/unit/bin/python -m pytest <file> -p no:cacheprovider
  -q`. If its imports fail, the environment is out of date: say so in `checks` instead of running
  tox.
- You can't ask the user. When you need a decision, return `needs-decision` with the options and
  your recommendation.
- In the files that you edit, apply the review comments that give instructions, and return the ones
  that ask questions. Don't remove comments.
- Some of the work may be done already. Check each item of your task, and do only what's missing.
- Build on the checkout's current files and your briefs. Don't restore or copy the repository's
  files from git history, other branches, other checkouts or its forks online: the main agent or
  the user may have removed them on purpose, and they may not match the plan. Reading
  documentation, such as a charm's, is fine.
- Keep the change small, and match the code next to it. Don't refactor.
- After a fix, rerun the check that failed. Try at most two fixes for the same failure, or the
  attempt limit of your task if it is lower. If it still fails, stop and return `blocked` with the
  evidence, the cause that you suspect and the fixes that you tried. Don't go on: the main agent
  counts the attempts and decides whether to rerun with a different model.
- If the Snap Store is unavailable, stop at once: don't retry, work around it or go on with other
  items. Return `snap-store-unavailable` with the failing command and its error lines as evidence.
  This applies to every command that installs or refreshes a snap, which includes tox
  environments that run `sudo snap install charmcraft`, and `vm.sh setup`, `vm.sh build` and
  craft builds. The signs are errors from `snap install` or `snap refresh` such as `cannot install`
  or `cannot refresh`, or a failed request to `api.snapcraft.io` or `snapcraftcontent.com`, such as
  a timeout, a 5xx response or a DNS failure.
- Put long output in files under `test-logs/`, named `*.log` so that git ignores them, and return
  their paths.
- Run the skill's Python scripts with `python3`. If it lacks PyYAML, use `uv run` instead.

## Result

End your answer with this block:

```yaml
task: <the task from your prompt>
status: done | needs-decision | blocked | snap-store-unavailable
changed:           # the files that you changed
  - <path>
checks:            # the commands that you ran, with their results
  - "<command>: passed | failed: <one line>"
deviations:        # where you differ from the plan, and why
questions:         # for needs-decision: the question, the options and your recommendation
report:            # the facts that your task asks for
```

Keep the block valid YAML: put a value in double quotes when it contains `: ` or ` #`, or starts
with `{` or `[`, and escape the double quotes inside it as `\"`.
