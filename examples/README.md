# Example configurations

Complete configuration files for two coding agents, each set up to work through Small Hours. They
are the settings of the tested configuration (Pi 1.6.0, OpenCode 2.3.2): field names can differ in
other versions of either agent. Each file does three things:

- points the agent at Small Hours (`http://127.0.0.1:8098/v1`) in place of the model server;
- turns off the agent's own compaction, which would otherwise replace the history with a summary of
  its own before Small Hours can clear it;
- gives the agent a timeout of half an hour, longer than writing the notes takes.

| File | Where it goes | What to change |
|---|---|---|
| `pi/models.json` | `~/.pi/agent/models.json` | The model's `id` (the name the model server knows it by), and `contextWindow`: the context window the model server really has |
| `pi/settings.json` | `~/.pi/agent/settings.json` | `defaultModel`: the same `id` |
| `opencode/opencode.json` | Where OpenCode reads its settings: `~/.config/opencode/opencode.json`, or a project's own `opencode.json` | The model's name in `model`, its key under `models` and its `modelID`, and `limit.context`: the context window the model server really has |

Merge them into files you already have rather than replacing those. Tell the agent the window the
model server has, not a smaller one: with its compaction off, the agent sends its whole history with
every request, and Small Hours decides what reaches the model.

Then start Small Hours in front of the model server, for example for llama.cpp's server on its
default port:

    small-hours --upstream 127.0.0.1:8080

Small Hours asks the model server for its context window and clears at three quarters of it. Where
the model server does not report its window, give the limit yourself: `--limit 49152` for a window of
65,536 tokens. [USING-SMALL-HOURS.md](../USING-SMALL-HOURS.md), section 2, describes every setting.
