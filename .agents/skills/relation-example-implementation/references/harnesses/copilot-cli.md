# GitHub Copilot CLI

This note also applies to the Copilot harness in VS Code, which runs the same agent and tools.

## For the main agent

| Step | How |
| --- | --- |
| `<skill-dir>` | The directory that holds this skill's `SKILL.md`, as Copilot reported when it loaded the skill, such as `.github/skills/<name>`, `.agents/skills/<name>`, `.claude/skills/<name>` or `~/.copilot/skills/<name>`. |
| Ask the user | The `ask_user` tool. If it is disabled (`--no-ask-user`), ask in your reply and end your turn. |
| Start a worker | The `task` tool with `agent_type: "general-purpose"`, `mode: "background"`, a short `name`, a `description` and the `prompt`. Start all the ready workers in one message, one call each. Keep the agent ID that it returns. |
| Set its model | The `task` tool's `model` argument, with a model ID such as `claude-sonnet-5.5`, `claude-opus-5.5`, `gpt-6.1-sol` or `gpt-6.2-astra`. |
| Collect its result | Copilot notifies you when a background worker completes. Then call `read_agent` with its `agent_id` once, to read the result. Don't call `read_agent` to check whether a worker is done. |
| Continue a worker | `write_agent` with its `agent_id`. A finished background worker stays idle and accepts follow-ups; `list_agents` shows which workers are idle. If `write_agent` fails, start a new worker as [Reruns](../../SKILL.md#reruns) says for a different model. |
| Cancel a worker | No tool cancels a worker. Ask the user to stop it in `/tasks` (select it, then `X`), and don't send it more work. |
| Look up a model | Map the name from `models.md` to its ID: lower case, with hyphens, such as `Opus 5.5` → `claude-opus-5.5`, `Sonnet 5.5` → `claude-sonnet-5.5`, `GPT-6.1 Sol` → `gpt-6.1-sol` and `GPT-6.2 Astra` → `gpt-6.2-astra`. The `task` tool or `/model` lists the IDs that are available. Skip a model that isn't listed. |

Limits:

- **Cost guard.** Copilot may run a worker on the session's model when the requested model costs
  more than the session's model, without saying so. Before you start the first worker, tell the
  user: "Copilot may run workers on this session's model when I ask for a more expensive one.
  Start the session on the most capable model that you want workers to use." When you report a
  worker's model, say that it is the requested one.
- **A worker's model** can also be fixed by `/subagents` settings or a custom agent's
  `model-policy: required`. Then the `model` argument has no effect: tell the user.
- **Bring-your-own-key and custom providers** may ignore `model`. Then follow the rule for a
  missing model: don't set it, and tell the user.

## For workers

Long commands (`vm.sh setup`, `vm.sh build`, `vm.sh wait`): run them with the `bash` tool in
`mode: "async"`. Copilot notifies you when the command completes; then read its output with
`read_bash`. Don't poll, and don't start the command again while it runs.
