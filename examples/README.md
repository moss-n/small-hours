# Example configurations

Complete configuration files for three coding agents. They were written for, and tried with,
OpenClaw 2026.10.10, Pi 1.6.0 and OpenCode 2.3.2: field names can differ in other versions of an
agent. [SETUP.md](../SETUP.md) takes each way step by step, with a check for every step and what
goes wrong where one is skipped.

| File | The way | Where it goes | What to change |
|---|---|---|---|
| `openclaw-plugin/openclaw.json` | OpenClaw with the plugin | Applied to OpenClaw's configuration as a patch (below) | The model's `id` and the same name in `agents.defaults.model.primary`, `baseUrl`, and `contextWindow`: the context window the model server really has |
| `openclaw-plugin/smaller-prompt.json` | OpenClaw with the plugin; optional | The same | Nothing |
| `openclaw-proxy/openclaw.json` | OpenClaw behind the proxy | The same | The model's `id` and the same name in `agents.defaults.model.primary`. **Not** `contextWindow` |
| `pi/models.json` | Pi behind the proxy | `~/.pi/agent/models.json` | The model's `id` (the name the model server knows it by), and `contextWindow`: the context window the model server really has |
| `pi/settings.json` | Pi behind the proxy | `~/.pi/agent/settings.json` | `defaultModel`: the same `id` |
| `opencode/opencode.json` | OpenCode behind the proxy | Where OpenCode reads its settings: `~/.config/opencode/opencode.json`, or a project's own `opencode.json` | The model's name in `model`, its key under `models` and its `modelID`, and `limit.context`: the context window the model server really has |

For OpenClaw there are two sets, one for each way of running Small Hours with it. They are
alternatives: use one, not both.

## OpenClaw

The three OpenClaw files hold only the settings they change, and are applied with OpenClaw's own
command. Keep a copy of your `openclaw.json` first (`openclaw config file` prints its path), change
the values above in a copy of the example, and apply the copy:

    openclaw config patch --file COPY --dry-run
    openclaw config patch --file COPY

OpenClaw validates the result and says whether its Gateway has to be restarted.

### With the plugin: `openclaw-plugin/openclaw.json`

OpenClaw talks to the model server itself, and the plugin, installed first, sits in OpenClaw's
context-engine slot.

| Setting | What it is for |
|---|---|
| `models.providers.local` | A provider for the model server: its address in `baseUrl`, the Chat Completions API (`"api": "openai-completions"`), and a key that says nothing, since llama.cpp's server asks for none. Give the provider another name where you have one called `local` |
| `timeoutSeconds`: 900, in the provider | How long OpenClaw waits for a model server that sends nothing: 300 seconds for a local one unless told otherwise. A model that reads a full window before its first word can take longer |
| `request.allowPrivateNetwork` | Lets OpenClaw reach a model server at an address in a private network, on another machine or in another container |
| `contextWindow` | **The window the model server really has.** OpenClaw asks the plugin for a clear when its own count comes near this number |
| `maxTokens`: 8192 | The most tokens of one answer of the model's |
| `compat.supportsTools`, `compat.toolSchemaProfile`: `llamacpp` | The model calls tools, and their descriptions are sent in the form llama.cpp's server takes |
| `compat.supportsReasoningEffort`: false | OpenClaw sends no reasoning-effort field |
| `compat.supportsUsageInStreaming` | OpenClaw asks the model server for its token counts, also where the server is on another machine |
| `agents.defaults.model.primary` | Makes this model the default for your agents. Take the line out to keep your default, and choose the model for the session that does the job |
| `agents.defaults.compaction.timeoutSeconds`: 900 | **More time for a compaction.** OpenClaw ends one after 180 seconds unless told otherwise, and the plugin's request for the notes with it |
| `agents.defaults.heartbeat.every`: `0m` | No turn that OpenClaw starts by itself every 30 minutes |
| `plugins.entries.small-hours`, `plugins.slots.contextEngine` | The plugin enabled and in the slot, as the install leaves it; and `notesTokens`: 8192, for a model that thinks before it writes its notes |
| `tools.exec.timeoutSeconds`: 10800 | Three hours for one command of the agent's, in place of OpenClaw's 1,800 seconds |

`openclaw-plugin/smaller-prompt.json` is optional, and for an OpenClaw that does one job. OpenClaw
sends its instructions and the descriptions of all its tools with every request; this file leaves
the agent five tools (`read`, `write`, `edit`, `exec`, `process`) and switches off OpenClaw's
skills, its memory plugin and memory search, its web search and web fetch, its tool search, its
elevated tools, and its adding of the workspace's own files, such as `AGENTS.md`, to the prompt.
On a small window that is room for the work. On an OpenClaw you use for other things, it takes
away what those need.

### Behind the proxy: `openclaw-proxy/openclaw.json`

OpenClaw talks to Small Hours, which talks to the model server. This is the way for
`openclaw agent exec`, which uses no context engine and so not the plugin. The plugin must not be
in the slot at the same time.

| Setting | What it is for |
|---|---|
| `models.providers.small-hours` | A provider at Small Hours' address, `http://127.0.0.1:8098/v1`, in place of the model server's |
| `timeoutSeconds`: 1800, in the provider | OpenClaw's request waits while the notes are written: as long as Small Hours itself waits for the model server |
| `contextWindow`: 1000000000 | **Not the real window: a number OpenClaw's own count never reaches.** OpenClaw counts its whole history itself. Told the real window, it compacts that history by itself when its count passes it, even with its compaction off, and Small Hours then hands OpenClaw's summary on as the task |
| `agents.defaults.compaction.enabled`: false | No compaction of OpenClaw's own at the end of a turn |
| `agents.defaults.heartbeat.every`, `tools.exec.timeoutSeconds`, the `compat` fields | As above |

Then start Small Hours in front of the model server (below).

## Pi and OpenCode

Each of these files does three things:

- points the agent at Small Hours (`http://127.0.0.1:8098/v1`) in place of the model server;
- turns off the agent's own compaction, which would otherwise replace the history with a summary of
  its own before Small Hours can clear it;
- gives the agent a timeout of half an hour, longer than writing the notes takes.

Merge them into files you already have rather than replacing those. Tell the agent the window the
model server has, not a smaller one: with its compaction off, the agent sends its whole history with
every request, and Small Hours decides what reaches the model.

## Starting the proxy

For every file but the two in `openclaw-plugin/`, start Small Hours in front of the model server,
for example for llama.cpp's server on its default port:

    small-hours --upstream 127.0.0.1:8080

Small Hours asks the model server for its context window and clears at three quarters of it. Where
the model server does not report its window, give the limit yourself: `--limit 49152` for a window of
65,536 tokens. [USING-SMALL-HOURS.md](../USING-SMALL-HOURS.md), section 2, describes every setting.
