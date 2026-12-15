# OpenCode

## For the main agent

| Step | How |
| --- | --- |
| `<skill-dir>` | The base directory that OpenCode gives when it loads the skill. |
| Ask the user | The `question` tool. |
| Start a worker | The `subagent` tool with `agent: general`, `background: true` and `description`. Start all the ready workers in one message, one call each. |
| Set its model | `model: "<providerID/modelID>"`. |
| Collect its result | OpenCode notifies you when a background worker finishes. Never poll or sleep. |
| Continue a worker | The `subagent` tool with the worker's `sessionID`. The session keeps its model. |
| Cancel a worker | Tell the user which workers to stop; OpenCode has no cancel call. |
| Look up a model | `tools.opencode.models` inside `execute`, filtered to your provider. Use the exact `providerID/modelID` that it returns. |

All the features of the skill are available.

## For workers

Long commands (`vm.sh setup`, `vm.sh build`, `vm.sh wait`): run them with the `shell` tool's
`timeout` set to `0`.
