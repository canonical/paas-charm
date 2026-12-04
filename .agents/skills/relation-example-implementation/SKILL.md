---
name: paas-charm-relation-example-implementation
description: >
  Adds a relation that paas-charm implements to the paas-charm example charms
  and sample apps (Flask, Django, FastAPI, Go, ExpressJS, Spring Boot), so the
  examples show how to use it and serve as its charm-level (ops.testing) and
  Juju-level (jubilant) integration tests. The main agent plans the change and
  checks the work, and subagents implement each framework, write the tests
  and run them in a multipass VM. Works in OpenCode, GitHub Copilot CLI and
  GitHub Copilot in VS Code.
  WHEN: add relation to paas-charm examples, add relation to example charms,
  showcase paas-charm relation, extend relation to other frameworks, register
  builtin relation, Spring Boot relation properties, add status endpoint to
  sample app, add charm-level relation tests, add jubilant integration test,
  add opensearch to flask django fastapi go expressjs examples, run paas-charm
  integration tests in multipass
license: Apache-2.0
compatibility: >
  An agent harness with subagents: OpenCode, GitHub Copilot CLI or GitHub
  Copilot in VS Code (see references/harnesses/). Needs a paas-charm checkout with git, uv and
  tox, and multipass for the Juju-level tests, in a VM with 16 GB of RAM and a
  100 GB disk.
metadata:
  version: "0.6.1"
  summary: >-
    Add a paas-charm relation to the framework example charms and sample apps,
    with subagents for each framework, the tests and the VM runs.
  tags:
    - relations
    - integration-tests
---

# Add a paas-charm relation to the framework examples

paas-charm's example charms (`examples/<framework>/charm`) and their sample apps are both
documentation and the integration tests of every relation. This skill adds one relation that
paas-charm already implements to the examples of the chosen frameworks, with the code, settings and tests that prove it works.

You're the main agent. You talk to the user, make the decisions and check the work. Workers, which are subagents, edit the code, write the tests and use the VM. Each task has a brief in
`references/`. Read your briefs only when you reach their task, and leave the workers' briefs to
the workers.

## Your harness

Before anything else, read the note for the harness that you run in, and use it wherever this skill says to start, collect, continue or cancel a worker, ask the user, or look up a model:

| Harness | Note |
| --- | --- |
| OpenCode | `references/harnesses/opencode.md` |
| GitHub Copilot CLI, or the Copilot harness in VS Code | `references/harnesses/copilot-cli.md` |
| GitHub Copilot in VS Code, Local harness | `references/harnesses/copilot-vscode.md` |

Its limits override this skill where they differ. Tell the user at the start which harness you use and which features it lacks. If your harness has no note, use the closest one and map its steps to your own tools; without a subagent tool, do each worker's task yourself, one at a time, following `references/worker.md` and the task's briefs.

`<skill-dir>` is the directory that holds this `SKILL.md`; the note says how your harness reports it. Run commands from the root of the paas-charm checkout. Run the Python scripts with `python3`, or with `uv run` if `python3` lacks PyYAML.

## Inputs

| Input | Required | Default |
| --- | --- | --- |
| `relation` | yes | None. It's the endpoint name, such as `opensearch`. If it's missing, stop and say: "Please provide the relation name that you want to include in examples." |
| `frameworks` | no | `flask`, `django`, `fastapi`, `go`, `expressjs`, `springboot`. "All except X" removes X. Include `flask-minimal` only when the user names it, because it tests a charm with minimal integrations. |
| `clients` | no | A client library per framework. Otherwise, you choose them in the plan. |
| `provider` | no | The provider charm and channel. Otherwise, you choose them in the plan. |
| `vm` | no | `paas-charm`. The VM task creates it if needed. |
| `base` | no | `upstream/main` if that remote exists, otherwise `main`. |
| `worker-model` | no | None, so you choose each worker's model with `references/models.md` ([Choosing worker models](#choosing-worker-models)). When the user gives one, pass it as the model of every worker and skip that choice. |
| `minimize-cost` | no | Off. When the user asks to minimize the cost, choose the cheapest models. |

## Working with the user

- At each checkpoint, show what you found or changed, ask the user as your harness note says, and wait. Between checkpoints, keep going.
- Ask the user the questions that workers return, several at once.
- Keep the change small. Don't refactor existing code or tests unless the user agrees.
- Don't commit, push or open a pull request unless asked. When asked, follow `AGENTS.md`: signed commits with the CLA sign-off, and draft pull requests only.

## The loop

1. Run the progress check:

   ```bash
   python3 <skill-dir>/scripts/check_progress.py --relation <relation> [--frameworks <names>]
   ```

   It reads the tree, the plan file `build/relation-example/<relation>.yaml` and the status file next to it. It lists the tasks, then what's next for you and which worker tasks are ready, with
their briefs. When you start or resume, also read `git status` and `git diff <base>...HEAD`, and tell the user where you continue.

2. Check the prerequisites of your next task and of the ready worker tasks, as
   [Dependencies](#dependencies) says. Then do your next task, or start the ready workers.
3. When a worker returns, check its work, then run the progress check again.

## Tasks

The briefs are in `references/`.

| Task | Who | Brief | Checkpoint |
| --- | --- | --- | --- |
| `plan` | you, with library research workers | `plan.md` | the user approves the plan and its `charm_tests` |
| `register` | you | `plan.md` | the user approves the registration |
| `framework:<pilot>` | one worker | `task-framework.md` and the framework's card | none |
| `pilot-review` | you | none | the user approves the pilot's diff as the pattern |
| `framework:<other>` | one worker each, in parallel | `task-framework.md` and the framework's card | none |
| `juju-test` | one worker, beside the framework workers | `task-juju-test.md` | none |
| `charm-tests` | one worker | `task-charm-tests.md` | none |
| `checks` | one worker | `task-checks.md` | none |
| `review` | you | none | the user approves the changes before the VM work |
| `new-module` | one worker | `task-vm.md` | none |
| `modules` | you | `modules.md` | the user approves the module list and its duration |
| `affected` | you, with a triage worker | `modules.md` | none |
| `finish` | you | `finish.md` | none |

Record what the tree can't show with `check_progress.py --relation <relation> --mark <gate>`:

- `plan`, `pilot`, `review` and `modules`, when the user approves.
- `checks`, `new-module` and `affected`, when they pass. These marks hold only for the tree that passed: a later code change reopens the task.
- `report`, when you've reported.

At `review`, show the `charm_tests` cases as written, with the arrange, act and assert lines of any new test.

A worker may change code after a task that holds only for its tree, such as the VM worker fixing a fixture after `checks`. The progress check then reopens that task and the ones after it. Rerun the reopened checks yourself when no worker runs, such as lint and the unit tests on the changed files, then mark the tasks again; ask the user again only for a checkpoint whose subject changed.

### Dependencies

A task needs every task on its path from `plan`, and the tasks in parentheses:

```text
plan
└── register
    ├── juju-test
    └── framework:<pilot>
        └── pilot-review
            └── framework:<other>, one per other target
                └── charm-tests (and every framework:<name>)
                    └── checks (and juju-test)
                        └── review
                            └── new-module
                                └── modules
                                    └── affected
                                        └── finish
```

Without a pilot, each `framework:<name>` comes right after `register`.

A task is done only when its work or its mark holds and every task that it needs is done. The
progress check follows this tree: a task whose prerequisites aren't done shows as `waiting`, with
what it waits for, even when its work is in the checkout.

Before you start a task, check that every task that it needs is `done`. Check it also when you
resume a job, because a previous session or earlier commits may have left work in the checkout
before an earlier task was done. Continue from the earliest task that isn't done, and ask the user
again for each checkpoint that has no mark.

## Starting workers

Start each ready task as a worker, as your harness note says: in the background and all the ready tasks at once when the harness allows it. Set the worker's model to `worker-model` if the user gave one, otherwise to the model that [Choosing worker models](#choosing-worker-models) gives for the task. The prompt:

```text
You're a worker for the paas-charm relation example of <relation>: task <task>.
Don't load skills. <skill-dir> is <path>. Harness: <your harness note's path>; follow its "For workers" section.
Read first: <the task's briefs from the progress check>.
Repository: <checkout>. Plan: build/relation-example/<relation>.yaml.
Progress: <the task's line from the progress check>.
<When relevant: the reference implementation (the pilot's changed files), the failure to fix and
the attempt number, or the user's answer.>
End with the result block from worker.md.
```

- **Library research:** start one worker per ecosystem with `worker.md` and `task-library.md`. Give it the ecosystem, its frameworks, the names that the charm sets and the provider's server version.
- **Pilot:** give the other framework workers the pilot's changed files as their reference.
- **One at a time:** only one task runs tox, and only one uses the VM. The task order ensures it, so don't run tox yourself while workers run.
- **When a worker returns:**
  1. Read its result block.
  2. Check that `changed` stays within the paths that its brief allows, and read the diff of those files, without lock files.
  3. Run the progress check. The task must be `done`. If the check doesn't find the sample app's
     endpoint, read the app's source to see whether the route is missing or declared in a way
     that the check doesn't recognize, and tell the worker which.
  4. For `needs-decision`, `blocked` or a task that isn't `done`, follow [Reruns](#reruns). For `snap-store-unavailable`, follow [Snap Store unavailable](#snap-store-unavailable).
- **Juju-level fixes:** the VM and triage workers return the cause and a suggested fix. Give it to the owner's worker, then start the VM task again. Count the attempts with `check_progress.py --relation <relation> --attempt "<failure>"`.

## Reruns

A worker fixes and rechecks a failure at most twice (`worker.md`). If it still fails, the worker
returns `blocked`, so you get the chance to change the model before the third attempt. Collect a worker's result as your harness note says, and never poll in a loop, sleep or check on a
running worker. Every further rerun is your decision, taken when a worker returns:

1. Read the result block and run the progress check. If the task is `done`, go on.
2. If the task failed (`blocked`, a failed check, or a task that isn't `done`), count the worker's attempts, which are its fixes plus the first try, with `check_progress.py --relation <relation> --attempt "<failure>"`, once for each. Don't count `needs-decision` or `snap-store-unavailable`.
3. Choose the model for the next attempt with [Choosing worker models](#choosing-worker-models), using the new attempt count. This is when the model can go up: after more than two failed attempts of the task, only Recommended models qualify. Keep a list of the models that you tried for each failure. When a Recommended model has also failed twice (the worker returned `blocked` again), don't use it again for that failure: take the next cheapest Recommended model that isn't on the list. If every available Recommended model has failed, stop and report with `references/finish.md`, listing the models tried.
4. Choose how to rerun:
   - Same model as the last attempt (the worker hasn't yet failed twice with it): continue the worker (harness note), and give it the failure and what to fix.
   - A different model (an upgrade, or the next Recommended model): start a new worker. A continued session keeps its model. Give it the failure, the attempt number, the models already tried and the files the last worker changed.
   - `needs-decision`: ask the user, then continue the worker (harness note).
5. Stop when the stop conditions say so.

## Choosing worker models

`references/models.md` lists, for each task, the models in three categories (Minimum, Default and
Recommended) and a `Cost` list in increasing estimated cost. Read it when you first start a
worker, then choose each worker's model by these rules, unless the user gave `worker-model`:

1. Find the worker's section. Use `library research worker` for library research workers, and `triage worker` for the triage worker (the `checks, new-module and triage worker` section). Use `framework:<pilot>` and `framework:<other>` for `framework:<name>`. `juju-test`, `charm-tests`, `checks` and `new-module` have their own sections. `plan` and `affected` are yours, not a worker's, so they have no section.
2. Build the candidate list from the task's categories:
   - After more than two failed attempts of that task: Recommended only.
   - The user asked to minimize the cost: Minimum, Default and Recommended together. A category that says `none` adds nothing.
   - Otherwise: Default and Recommended together.
3. Pick the candidate that is first in the `Cost` list, which is the cheapest. A model that isn't in the `Cost` list has no rank: skip it, unless no other candidate is left.
4. Look the model up as your harness note says to get its exact ID, and don't guess it. If the harness can't set a worker's model, skip this section and tell the user. If it isn't available, take the next cheapest candidate. If none is available, don't set `model`, so the worker uses your model, and tell the user.

Count the failed attempts per task, not per run. Use the count from
`check_progress.py --relation <relation> --attempt`, and don't count `snap-store-unavailable`.
A continued session keeps its model, so [Reruns](#reruns) says when to start a new worker instead.
Tell the user which model each worker
uses and why when you start it.

## Snap Store unavailable

The Snap Store is occasionally unavailable. Tasks that run tox, `vm.sh` or craft builds (`register`,
`charm-tests`, `checks`, `new-module`, and the triage worker) then fail on a snap install or
refresh. A worker returns `snap-store-unavailable` for it, and you see the same failure yourself in
`register`. It isn't a failure of the change, so don't count it as an attempt. Then:

1. Cancel at once every running worker that isn't an implementation worker: library research,
   `checks`, `new-module` and triage. Don't wait for them.
2. Wait for the running implementation workers (`framework:<name>`, `juju-test` and
   `charm-tests`) to return. Don't start any new worker, and don't continue them with new work.
3. Stop the process, and report with `references/finish.md`: the failing command, the error lines,
   the tasks that were done and the ones cancelled, and that a rerun can resume with
   `check_progress.py`.

## Stop conditions

- The Snap Store is unavailable.
- No relation name: ask "Please provide the relation name that you want to include in examples."
- No implementation, or its unit tests fail (`plan`).
- An existing Spring Boot class uses names that differ from the plan's. The springboot worker returns it.
- The same failure persists after 10 attempts at charm level, or 3 at Juju level.
- The user declines a checkpoint.

When you stop, report with the template in `references/finish.md`.
