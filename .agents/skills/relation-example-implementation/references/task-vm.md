# Task: run the relation's Juju-level module in the VM

Make the relation's Juju-level module pass in a multipass VM. Your prompt names the module, the VM
and the attempt number. Do all VM work with `<skill-dir>/scripts/vm.sh`, run on the host from the
checkout's root. `vm.sh --help` describes its commands.

Paths that you may edit: the juju-test task's files, which are the module,
`tests/integration/integrations/conftest.py`, `spread.yaml` and the host setup script. When the
cause is in a sample app, an example charm or `src/paas_charm`, return `needs-decision` with the
cause and the fix that you suggest. The main agent gives it to the owner.

Attempt limit: 2 failed runs with the same failure, then return `blocked` (`worker.md`). The main agent counts the runs across workers and stops after 3. Each run costs 10 to 60 minutes.

`vm.sh setup`, `vm.sh build` and `vm.sh wait` can take an hour. Run them as the "For workers" section
of your harness note says.

## Steps

1. Check the VM with `vm.sh info`. If the VM is missing or not provisioned, run `vm.sh setup`. It
   creates the VM with 8 CPUs, 16 GB of RAM and a 100 GB disk, mounts the checkout, installs the
   tools, provisions Juju 3.6 as CI uses, and holds automatic snap refreshes. The first time takes
   20 to 40 minutes. `vm.sh info` also shows the Juju version and the storage capacity for new
   volumes.
2. Build with `vm.sh build --modules <module>`. It copies the checkout into the VM's build copy,
   builds the rocks and charms that the module deploys whose sources changed since their last
   build, and pushes the images. Changes in `src/paas_charm` need no build: the tests put the
   working tree's `src/paas_charm` into each charm.
3. Iterate, keeping the deployments between runs:

   ```bash
   vm.sh run --label dev --model testing --reuse-model -- <module>
   vm.sh wait --label dev
   ```

   The first run deploys the provider, which can take 20 minutes. Later runs reuse it. After a fix
   in a sample app or example charm, build again first.
4. When it passes, confirm it in a fresh model:

   ```bash
   vm.sh run --label new -- <module>
   vm.sh wait --label new
   ```

`vm.sh run` runs the module's `PRE_SCRIPT` from `spread.yaml` before each run, and adds
`-m "not juju4_incompatible"` on Juju 4. `vm.sh wait` prints the summary, and exits with 0 only
when every run passed.

## Debugging a failure

- The logs are in the checkout: `test-logs/<label>-summary.log`, and one log per run.
- Run commands in the VM's build copy with `vm.sh exec '<command>'`. Name the controller in Juju's
  `-m` option, `concierge-k8s:<model>` or `localhost:<model>`: an interrupted run can leave the
  client on the LXD controller. The dev runs use the model `testing`.
  - The charm's view: `juju status --relations`, `juju debug-log --replay --include <unit> |
    tail -n 200`, and `juju show-unit <unit>` for relation data.
  - Workload logs: `sudo k8s kubectl logs <app>-0 -c app -n <model> --tail 200`. The charm can be
    active while the app crash-loops.
  - A provider on LXD: `juju status -m localhost:<model>`, then `lxc exec <container> --
    <command>`.
  - What a charm packs: `python3 -m zipfile -l <file>.charm`. `paas-config.yaml` must be at the
    root.
  - Pending pods and volumes: `sudo k8s kubectl get events -n <model> --sort-by=.lastTimestamp`.
- The unit's environment endpoint shows what the app received.

### Known causes

| Symptom | Cause | Owner and fix |
| --- | --- | --- |
| A case gets a 500 response or a refused connection soon after `juju integrate`, and the case passes on a rerun | The provider saw the relation late: across controllers, it can run `relation-created` only after its next `update-status` hook. Compare the hook times: `juju debug-log -m localhost:<model> --replay --include <provider>/0 \| grep -E 'update-status\|relation-created'` | The test: poll the status endpoint, as `<skill-dir>/references/task-juju-test.md` shows |
| A `--reuse-model` run hangs in the provider fixture until its timeout | The fixture waits for an active provider on every call, and the provider is `blocked` | The test: wait only after deploying (`<skill-dir>/references/task-juju-test.md`, section 2) |
| A unit stays `waiting`, and the events show `provisioning failed for PVC` | The storage driver is out of capacity. It counts the controller's 20 GiB volume, so 25 GB of free disk can leave almost none | Free disk to keep about 30 GB free. The craft build environments take about 3 GB each: run `charmcraft clean` and `ROCKCRAFT_ENABLE_EXPERIMENTAL_EXTENSIONS=True rockcraft clean` in the built projects with `vm.sh exec`, then rerun |
| A rock build fails in a part's build step with `File exists` | Stale state in the build environment | The same `rockcraft clean` in that project, then `vm.sh build` again |
| `vm.sh setup` or `vm.sh build` fails in `snap install` or `snap refresh` (concierge, astral-uv, rockcraft, charmcraft, or the snaps in a craft build environment), or `tox` fails in `sudo snap install charmcraft`, with `cannot install`, `cannot refresh` or a failed request to `api.snapcraft.io` | The Snap Store is occasionally unavailable | None to fix, and it doesn't count as an attempt. Stop the task, and return `snap-store-unavailable` with the command and its error lines (`worker.md`) |
| `juju` fails with `cannot connect to k8s api server` in the middle of a run | A snap auto-refresh restarted Kubernetes: `vm.sh exec 'snap changes'` | Rerun the case. `vm.sh setup` holds automatic refreshes |
| On Juju 4.0, a provider on LXD ignores every relation after the first one is removed, with `permission denied` in its `update-status` hook | A cross-controller relation bug seen on Juju 4.0.16 | Run the module on Juju 3.6, as CI does |
| The provider fixture fails on a fresh model with `ERROR ambiguous relation` | The provider offers more than one endpoint that the companion can relate to, such as `opensearch`'s `certificates` and `ldap-certificate-transfer` to `self-signed-certificates`. `--reuse-model` runs hide it | The test: name both endpoints in `juju.integrate`, such as `opensearch:certificates` and `self-signed-certificates:certificates` |
| The provider refuses to create the relation's index, database or bucket, such as OpenSearch's `FORBIDDEN/10/cluster create-index blocked`, and `df` in its container shows the disk almost full | Stopped craft build environments and old models fill the VM's disk, and LXD providers share it | Free disk as for the PVC row. Delete only the craft build containers (`lxc list` in the craft projects) and the models that earlier runs left. Don't delete the LXD controller's machine container: if it's gone, `juju add-model` times out, and the LXD controller must be bootstrapped again |

## Report

- `juju_version`: from `vm.sh info`.
- `runs`: the label, result, duration and summary log of each run.
- For `needs-decision`: `cause`, `evidence` (the key log lines), `suggested_fix` and `owner`, which
  is the framework or the test.
