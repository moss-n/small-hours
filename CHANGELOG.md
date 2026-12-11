# Changelog

Notable changes to Small Hours, newest first. Versions follow [Semantic Versioning](https://semver.org/);
before 1.0.0, a minor version may change a setting or a behaviour.

## 0.7.0 (2026-12-11)

- **The plugin keeps a long output whole.** OpenClaw cuts what a tool hands back to a share of the
  model's window (16,000 characters for windows under 100,000 tokens) and keeps only the
  beginning, so the end of a long output, where errors and totals usually are, did not reach the
  model, and the rest was kept nowhere the model could read it. The plugin now also runs in
  OpenClaw's tool-result middleware, which is handed a result before that cut: a result of `exec`
  or `process` longer than 12,000 characters is written whole to a file, and the model is handed
  the output's first lines, a line that says which lines are only in the file and the `read` call
  for the next of them, and the output's last lines (an output of one long line is cut by
  characters, with the command that prints the next piece). The path is in the result's details
  where OpenClaw names a spilled result. A shorter result, other tools, a command that is still
  running and `process log` are left alone. It is on by default; the new setting `longOutputs`
  takes `enabled`, `maxChars`, `tailChars`, `dir` and `keep`. The files and their record lines are
  made readable by their owner alone, like the rest of what the plugin keeps. The manifest declares
  the tool-result contract (`contracts.agentToolResultMiddleware`), which OpenClaw grants a plugin
  named in its context-engine slot. The line in the middle of a kept output is a new text the model
  reads. Tested with OpenClaw 2026.10.10, with a model and with a stand-in for one.
- The proxy is unchanged; its version moves with the plugin's.

## 0.6.0 (2026-12-09)

- **A plugin for OpenClaw.** The folder `openclaw-plugin/` holds the method as a plugin for
  OpenClaw's context-engine slot: one JavaScript file with no dependency, installed with
  `openclaw plugins install`. It needs neither the proxy nor Python. When OpenClaw asks for a
  compaction, the plugin asks the model for its notes, and from then on the model is sent one
  message in place of what came before: what the user wrote, word for word, the notes, and the next
  action. OpenClaw's own record of the conversation is not changed. It works in sessions that run
  through OpenClaw's Gateway, and has been tested with OpenClaw 2026.10.10: with a model from the
  command line, and with a stand-in for one in OpenClaw's chat page. Its page,
  `openclaw-plugin/README.md`, says what it does, what it does not do, and how it differs from the
  proxy. Its checks are `tests/test_openclaw_plugin.mjs`, which needs Node 20 or later and nothing
  else; the Python tests run them where Node is found.
- **A setup page for every way.** `SETUP.md` takes each way of running Small Hours step by step
  (the plugin; the proxy in front of OpenClaw, Pi, OpenCode or another agent), each step with a
  check, what happens where it is skipped, and how to undo it, and says for each statement whether
  it was run with a model, run against a stand-in for one, or read in the agent's documentation.
  It is written so that a coding assistant can carry it out. The README begins with the ways and
  which to pick.
- **Example configuration files for OpenClaw**, in `examples/`: `openclaw-plugin/openclaw.json` and
  `openclaw-plugin/smaller-prompt.json` for the plugin, and `openclaw-proxy/openclaw.json` for the
  proxy in front of OpenClaw. Behind the proxy OpenClaw has to be told a context window that its
  own count never reaches: told the real one, it compacts its history by itself, and Small Hours
  then hands OpenClaw's summary on as the task.
- The guide no longer says that nothing is summarized. The task is never summarized; what the model
  keeps of its own work is what it wrote into its notes.
- The proxy's behaviour and the texts the model reads are unchanged.

## 0.5.0 (2026-12-08)

- **Follow a session, and send it a message.** `small-hours watch` shows a session as it goes: what
  the tools return, what the model writes as the model server streams it (its thinking, its text and
  its tool calls), and each clear with its notes. `small-hours tell "..."` sends the session a
  message: it goes into the session's next request, after what the tools returned, stays at that
  place, and every clear hands it over verbatim, at the end of the message that takes the history's
  place, as counting over the next step where the two differ. What the view and the commands print
  shows control characters as harmless signs. `small-hours sessions` lists the sessions. A session's
  view and inbox are in a folder of its own under the new setting `SMALL_HOURS_LIVE` (`--live`; by
  default `small-hours-live` beside the record; `off` for none). Where no message is sent, what the
  model server receives is unchanged. The record has six new events (`told`, `told moved`,
  `told empty`, `told not removed`, `live`, `live not kept`) and new fields (`told_new` and
  `told_in` in `request`, `told_handed_over` and `told_left_out` in `clear`, `live` in `start`).
- **Starts in front of llama.cpp's server in router mode without a limit.** A router (one server for
  several models, each loaded when a request names it) answers `/props` for itself, with no window,
  and lists a model's window at `/v1/models` (`meta.n_ctx`) only while the model is loaded, so
  Small Hours found no window and, with `SMALL_HOURS_LIMIT` not set, did not start. It now starts,
  takes a model's window from there once the model has answered (asked again after the next
  response where none was reported yet), and gives that model's sessions three quarters of it.
  Until then a session is cleared only where the model server turns a request down for want of
  room. The `context_length` and `meta.n_ctx_train` listed there are the context a model was
  trained for, not its window, and are never taken. In front of a router, `limit` in the `start`
  event is null where no model is loaded, and so is `limit` in a `window` event that found none.
- **Released on GitHub.** The wheel and the source package are attached to the release `v0.5.0` on
  GitHub, and the README's quick start installs the wheel from there with pipx or uv. Small Hours is
  not published on PyPI.
- The texts the model reads are unchanged where no message is sent. Where one is sent, the model
  reads the message itself, a block of such messages at the end of the message that takes the
  history's place after a clear, and one sentence more in the request for the notes.

## 0.4.0 (2026-12-08)

- **The limit is checked against the model server's context window.** Once a model has answered,
  Small Hours asks the model server for that model's context window: llama.cpp's server at
  `/props`, Ollama at `/api/ps`, LM Studio at `/api/v1/models`, vLLM at `/v1/models`. A limit set
  at or above the window is lowered to three quarters of it, with a line on the console and a
  `window` event in the record. Before, a limit set too high went unnoticed: Ollama drops the
  oldest messages, the task first, to make a request fit, so its count never reached such a limit
  and no clear came. Where `SMALL_HOURS_LIMIT` is not set, each model gets three quarters of its
  own window, and at startup the window can come from any of the four servers (it was llama.cpp's
  alone); the `start` event then gives `window` and `window_at`. Where no window is reported, a
  `count stopped` warning says when a request grew and the server's count did not.
- **Every setting is an option of the command line as well** (`--upstream`, `--limit`, `--port` and
  the rest; `--help` lists them beside their variables), and an option wins over its variable.
- **A line on the console for each clear**, each refusal of the model server, each change of a
  model's limit and each warning. The notes stay in the record.
- **LM Studio's refusal of a request that is too long is recognized**, so that Small Hours makes room
  there as it does with llama.cpp's server.
- **Example configuration files** for Pi and OpenCode, in `examples/`.
- **The notes are no longer cut short by the agent's own limits.** The request for the notes carried
  the agent's `max_tokens` (and `max_completion_tokens`, `n_predict`) and its stop sequences. An
  agent that limits its responses to fewer tokens than the notes need had its notes cut off, and
  Small Hours took that for a window too small for them: it asked again in smaller forms and could
  end up clearing without new notes. These fields are now left out of the request for the notes.
- **The default model server is `127.0.0.1:8080`**, where llama.cpp's server listens unless told
  otherwise (it was `127.0.0.1:8099`). Set `SMALL_HOURS_UPSTREAM` if you relied on the old default.
- **Settings are checked at startup.** A value Small Hours cannot read (a port out of range, a limit
  that is not a number, a negative cap, `https://` or a path in `SMALL_HOURS_UPSTREAM`) stops it
  with one line per setting that says what the value must be, instead of a traceback or a silent
  fallback. `http://` before the model server's address and a slash after it are now accepted. An
  empty value leaves a setting at its default; before, an empty `SMALL_HOURS_ADDR` made Small Hours
  listen on every address. `--help` lists every setting with its default.
- **One Small Hours per state folder.** The state folder is locked while Small Hours runs. A second
  one with the same record, or the same `SMALL_HOURS_STATE`, exits at startup instead of
  overwriting the first one's session files.
- **The port is Small Hours' own on Windows.** Small Hours no longer sets `SO_REUSEADDR` on
  Windows, where it let a second program that sets it too listen on the same port and receive some
  of the agent's requests; it holds the port exclusively instead. A second Small Hours on a port in
  use exits with a message that names `SMALL_HOURS_PORT`. A restart can still take the port at once.
- **Broken connections.** When the model server breaks off a response that is already on its way to
  the agent, a stream now ends with an error event and another response ends where it broke off;
  before, the head of a 502 response was written into the middle of the response. A response shorter
  than the length the model server announced now counts as broken. When the agent hangs up, the
  record says `agent gone` instead of `broken`, and Small Hours stops reading the model server's
  response. A connection that stays silent for five minutes while its request is read is closed.
- **Unexpected requests and responses no longer drop the connection.** A chat request whose
  `stream_options` or `chat_template_kwargs` is not an object, or one of whose messages is not an
  object, is forwarded unchanged, with a `not managed` line in the record; a chunked request body
  that cannot be read gets a 400; parts of a response of an unexpected shape are skipped where Small
  Hours reads them. A fault of Small Hours' own gives the agent a 500 with a message, a line in the
  record (`error`) and a traceback on the console.
- **At most 256 sessions are kept**, in memory and in the state folder; the one used longest ago goes
  first. Before, a long-running Small Hours kept every session it had seen.
- **The record's time includes the date and the offset from UTC** (ISO 8601, such as
  `2026-12-08T18:57:13-05:00`); it was the time of day alone. The record has three new events,
  `agent gone`, `error` and `not managed`, and the `start` event names `timeout`. Tools that read the
  record may need to follow.
- `small-hours-try` says at once when Small Hours does not start, with what Small Hours printed.
- The tests no longer read the user's `SMALL_HOURS_*` settings, and leave no temporary folders behind
  when every check passes.
- USING-SMALL-HOURS.md is rewritten in the README's terms and gives the settings for the agents'
  timeouts. The README says how Small Hours behaves under Windows Subsystem for Linux 1. The head of
  `small_hours.py` is now a summary.
- The texts the model reads are unchanged.

## 0.3.0 (2026-12-08)

- **Installable as a package,** with pipx or uv, which provides two commands: `small-hours`, the
  proxy, and `small-hours-try`, the self-test. Small Hours still depends on nothing but Python 3.9
  or later, and its files can still be copied and run with Python.
- **`try_server.py` is now `small_hours_try.py`,** so that an installed copy does not put a module
  with a general name into the environment. What the self-test does is unchanged.
- The README's links are full addresses at this version's tag, so that they also work where the
  README is shown on its own, as on the package index.
- What the proxy does, and the texts the model receives, are unchanged.

## 0.2.0 (2026-12-08)

- **Sessions survive a restart.** Small Hours now also keeps what it knows of each session (its
  position in the agent's history, the notes, the token counts) in a file of the session's own,
  written after every request and every clear and read back at startup. Restarting Small Hours in
  the middle of a job no longer loses the position and the notes: the agent's next request goes on
  as if nothing had happened. The folder is set by `SMALL_HOURS_STATE`; by default it is
  `small-hours-sessions` beside the record, and `off` keeps no state. The files hold the session's
  first message and the notes verbatim, are readable by their owner only (on Linux and macOS), and
  are deleted at startup after 30 days without use.
- **Keep-alive while the notes are written.** An agent that streams no longer waits in silence while
  Small Hours asks the model for its notes, which can take minutes. Every `SMALL_HOURS_KEEPALIVE`
  seconds (10 by default) it receives a comment line of the event stream, which stream readers skip,
  so a client with a short read timeout does not give up. After such a line, an error reaches the
  agent as an `error` event in the stream instead of an HTTP status. `0` turns this off.
- **No extra usage chunk.** When an agent streams without asking for token usage, Small Hours still
  asks the model server for it in order to read it. The final chunk that carries only the usage (an
  empty `choices` list) is now removed before it reaches the agent, so a client that reads
  `choices[0]` of every chunk no longer fails on it.
- The texts the model receives are unchanged.

## 0.1.0 (2026-12-08)

First release.

- A proxy between a coding agent and an OpenAI-compatible model server (Chat Completions API) that
  keeps one agent job going past the model's context window. At a set token limit it has the model
  write its notes through a required call of a `notes` tool, then forwards the task, the notes and
  the next step in place of the earlier history. The agent keeps its own full history.
- Finds the limit before a request is forwarded, from the request's size, and makes room when a
  request does not fit the window.
- Caps long tool results (`SMALL_HOURS_RESULT_CHARS`, 12,000 characters by default).
- Forwards requests other than chat completions only where `SMALL_HOURS_PASS` lists them; by default
  the model list and llama.cpp's `/props` and `/health`.
- Keeps a record in JSON Lines of every request, request for notes and clear.
- `try_server.py`: a self-test that reports whether a model server and a model work with Small Hours.
- Python 3.9 or later, standard library only.
