# GitHub Copilot in VS Code

VS Code runs Copilot chat sessions on a harness. The chat title shows which one.

- **Copilot harness** (the default): it runs the same agent and tools as the Copilot CLI. Follow
  `copilot-cli.md`, and ignore the rest of this note.
- **Local harness** (deprecated, removed in February 2027): follow this note.

## For the main agent, on the Local harness

| Step | How |
| --- | --- |
| `<skill-dir>` | The directory that holds this skill's `SKILL.md`, as VS Code reported when it loaded the skill, such as `.github/skills/<name>` or `.agents/skills/<name>`. |
| Ask the user | The `askQuestions` tool (`#vscode/askQuestions`). If it isn't enabled, ask in your reply and end your turn. |
| Start a worker | The `runSubagent` tool (`#agent/runSubagent`) with the prompt. The user must enable it under **Configure Tools**; if it is missing, ask them to. It returns when the worker finishes. |
| Set its model | `runSubagent`'s model, by the name that the session's model picker shows. A model above the main model's cost tier, or not available, fails with an error that suggests other models: take the next candidate. |
| Collect its result | `runSubagent` returns it. |
| Continue a worker | Not available: each call is stateless. Start a new worker with the failure, the attempt number, the models tried and the files that the last worker changed. |
| Cancel a worker | Not available. Don't start new workers, and tell the user. |
| Look up a model | Use the names in the session's model picker. The names in `models.md` usually match them. |

Limits:

- **Workers run in the foreground.** Start the ready workers one at a time, in the order that the
  progress check lists them, and run the progress check after each one returns. "Beside" in the
  task table and "in parallel" mean one after the other here.
- **The cost tier caps the worker's model.** Tell the user at the start to pick the most capable
  model that workers should use as the chat's model.
- **The Snap Store rule** cancels running workers. None run while you act on it: skip steps 1 and
  2 of [Snap Store unavailable](../../SKILL.md#snap-store-unavailable).

## For workers, on the Local harness

Long commands (`vm.sh setup`, `vm.sh build`, `vm.sh wait`): run them with `runInTerminal`
(`#execute/runInTerminal`) and `isBackground: true`, then read the output with
`getTerminalOutput` (`#execute/getTerminalOutput`), using the terminal ID that `runInTerminal`
returned, until the command ends. Don't start the command again while it runs.
