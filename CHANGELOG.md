# Changelog

Notable changes to Small Hours, newest first. Versions follow [Semantic Versioning](https://semver.org/);
before 1.0.0, a minor version may change a setting or a behaviour.

## 0.3.0 (2026-12-08)

- **Installable as a package.** `pipx install small-hours` (or `uv tool install small-hours`)
  provides two commands: `small-hours`, the proxy, and `small-hours-try`, the self-test. Small
  Hours still depends on nothing but Python 3.9 or later, and its files can still be copied and run
  with Python.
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

First public release.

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
