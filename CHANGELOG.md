# Changelog

Notable changes to Small Hours, newest first. Versions follow [Semantic Versioning](https://semver.org/);
before 1.0.0, a minor version may change a setting or a behaviour.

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
