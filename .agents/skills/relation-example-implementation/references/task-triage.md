# Task: gather evidence for Juju-level failures

Find out whether failing Juju-level cases fail because of the change. Your prompt lists the
failures with their logs, and the base branch. You change no files, and you don't decide: the main
agent classifies the failures from your evidence.

Do all VM work with `<skill-dir>/scripts/vm.sh`, run on the host from the checkout's root, one run
at a time. Run `vm.sh wait` as the "For workers" section of your harness note says.

## For each failure

1. Read its log. Find the failing assertion or timeout, then the charm's and the workload's view.
   The run destroyed its models, so rerun with `--keep-models` when you need to look inside them:
   `vm.sh exec 'juju debug-log -m concierge-k8s:<model> --replay | tail -n 200'` and
   `vm.sh exec 'sudo k8s kubectl logs <app>-0 -c app -n <model> --tail 200'`. Name the controller
   in Juju's `-m` option, as here: an interrupted run can leave the client on the LXD controller.
2. Rerun the case alone, in a fresh model:

   ```bash
   vm.sh run --label rerun-<n> -- "<module> -k <case>"
   vm.sh wait --label rerun-<n>
   ```

   If it passes alone, suspect a race or interference between cases.
3. If it fails again and the change isn't clearly involved, compare with the base branch in the
   same VM. `vm.sh base` makes a copy of the base branch and builds what the module needs there.
   The compared runs alternate between the base and the branch:

   ```bash
   vm.sh base --ref <base> --modules <module>
   vm.sh run --label compare-<n> --compare --repeat 3 -- "<module> -k <case>"
   vm.sh wait --label compare-<n>
   ```

4. If the change could slow something that a race depends on, measure it in both variants. For
   example, Spring Boot logs "Started Application in N seconds".

## Known causes

- The Snap Store is occasionally unavailable: `vm.sh setup` or `vm.sh build` fails in
  `snap install` or `snap refresh`, or tox fails in `sudo snap install charmcraft`. Stop and return
  `snap-store-unavailable` with the command and its error lines, as `worker.md` says. Don't
  classify it as a failure of the case.
- The VM differs from CI, which runs most modules on Juju 3.6:
  - The `rabbitmq-server` machine charm's install hook calls `leader-get`, which Juju 4 removed.
  - The Django `allowed-host` case expects the model to be named `testing`. Rerun it with
    `vm.sh run --model testing -- "<module> -k allowed-host"`. A `--model` inside the quoted
    pytest arguments has no effect, because `vm.sh run` adds its own `--model` last.
  - Every case of a module errors in setup at once with `juju ... returned non-zero exit status
    46` and `transient scope not created in 10s`: snapd failed to start the `juju` command, before
    Juju was reached. Rerun the module alone; it's environment if the rerun gets past setup.
  - Charmhub requests fail with `connection reset by peer`: a network blip. Rerun.
  - The disk is full, or the storage capacity for new volumes is low. `vm.sh info` shows both.
  - A snap auto-refresh restarted Kubernetes or LXD during the run: `vm.sh exec 'snap changes'`.
- Modules whose provider runs in another controller, such as a machine charm on LXD, can see the
  relation late, and a test that sends a single request is racy there. The symptoms and fixes of
  these and other causes are in the known causes of `<skill-dir>/references/task-vm.md`.
- Some modules need more setup:
  - The OAuth module needs Chromium's system libraries. Install them without leaving files owned
    by root in the tox environment:
    `vm.sh exec 'sudo .tox/integration/bin/python -B -m playwright install-deps chromium'`.
  - The S3 and tracing modules install MicroCeph through `s3-installation.sh`, which `vm.sh run`
    runs as their `PRE_SCRIPT`.

## Report

For each failure:

- `case` and `log`.
- `alone`: passed or failed, with the log.
- `compare`: the base and branch results, such as "base 1/3, branch 0/3", with the summary log.
- `lines`: the key log lines.
- `suspected`: race, pre-existing, environment or change, with one line on why.
