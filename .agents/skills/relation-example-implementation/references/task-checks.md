# Task: static checks and the unit suite

Run the repository's checks on the whole change, and fix what fails. No other worker runs now, so
you may run tox and the formatters.

Paths that you may edit: the files that the change already touches (`git status`), to fix what the
checks report. Don't change behavior. If a fix needs a behavior change, return `needs-decision`.

Attempt limit: 2 failed attempts at the same failure, then return `blocked` (`worker.md`). The main agent counts the attempts across workers and stops after 10.

## Steps

1. Run `tox -e fmt`, then `git diff --stat` to see what it changed.
2. Run `tox -e lint`, `tox -e unit` and `tox -e static`. Coverage must stay at 90% or more.
3. Fix the failures, and rerun the environments that failed.

## Known causes

- The Snap Store is occasionally unavailable, and `tox -e unit` or `tox -e lint` fails in
  `sudo snap install charmcraft`. It isn't a failure of the change, and it doesn't count as an
  attempt. Stop and return `snap-store-unavailable`, as `worker.md` says.

## Without sudo

The `unit` and `lint` environments start with `sudo snap install charmcraft`. When sudo isn't
available, create the environments with `tox -e unit --notest` and `tox -e lint --notest`, run the
tools directly, and say in `checks` that tox itself didn't run:

```bash
PYTHONPATH=.:examples/flask/charm/src:examples/flask/charm/lib:src \
  .tox/unit/bin/python -m pytest tests/unit -q -p no:cacheprovider
.tox/lint/bin/pylint src/paas_charm tests
```

`pylint tests` skips `tests/unit/general/`, which has no `__init__.py`. Lint the files that you
changed there directly, and compare with the warnings that they already had.

## Report

- `results`: one line per tox environment.
- `coverage`: the total.
