# Run the affected Juju-level modules (the modules and affected tasks)

1. List the modules that the change can affect:

   ```bash
   python3 <skill-dir>/scripts/affected_modules.py
   ```

   It compares the tree with the base branch, and selects modules with these rules:

   | What changed | Modules |
   | --- | --- |
   | A test module | that module |
   | A fixture or helper in `tests/integration` | the modules that use it, directly or through other fixtures |
   | A sample app (a rock) or an example charm | the modules that deploy it |
   | `src/paas_charm/<framework>/` | the modules that deploy that framework's charms |
   | Other code in `src/paas_charm` | the modules that deploy any example charm, usually all of them |
   | A `PRE_SCRIPT` in `spread.yaml`, or the script it runs | that task's module |
   | Unit tests and documentation | none |

   It prints each module with its reasons and an estimated duration, from logs in `test-logs/` or
   from a run on an 8-CPU, 16 GB VM. It also lists the changed files that can affect every module,
   such as `tox.ini`.
2. Review the list. Add the modules that the rules can't see, such as the ones that check a setting
   that packing `paas-config.yaml` turned on: Prometheus, Loki and logging. The framework workers
   reported those settings. When the change only adds an optional relation and a route to the
   examples, also offer a smoke set: one module per changed framework that deploys its example
   (such as `django/test_django.py`, `flask/test_charm.py`, `go/test_go.py`) plus
   `general/test_config.py`, about an hour instead of several. Show the list with the estimate, and
   ask the user to approve it with the question tool. Then run `check_progress.py --relation
   <relation> --mark modules`.
3. Build and run, with the shell tool's `timeout` set to 0, or in the background:

   ```bash
   <skill-dir>/scripts/vm.sh build --modules <module>...
   <skill-dir>/scripts/vm.sh run --label affected -- <module>...
   <skill-dir>/scripts/vm.sh wait --label affected
   ```

4. Read `test-logs/affected-summary.log`. If any run failed, start one worker with
   `references/worker.md` and `references/task-triage.md` for all the failures. Give it the failing
   cases, their logs and the base branch.
5. Classify each failure with the worker's evidence:
   - **Caused by the change:** it fails on the branch and passes on the base. Give the fix to the
     owner's worker, then rebuild and rerun. Count the attempts with
     `check_progress.py --relation <relation> --attempt "<case>"`, and stop after 3.
   - **Pre-existing or flaky:** it also fails on the base, or it passes when it runs alone.
   - **Environment:** the VM differs from CI, such as Juju 4 instead of 3.6.
6. When every failure is fixed or classified with evidence, run
   `check_progress.py --relation <relation> --mark affected`.
