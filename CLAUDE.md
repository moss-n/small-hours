# Small Hours: notes for coding agents

Small Hours is a single-file proxy (`small_hours.py`) between a coding agent and an
OpenAI-compatible model server. README.md says what it does, USING-SMALL-HOURS.md how it is set up.

## Rules for every change

- **Everything in this repository is public.** Code, comments, documentation, tests, commit
  messages and tags are read by strangers. Write them for a user of the program: what it does, what
  changed and why it matters to them. Never mention a particular machine, network, deployment or
  run, or anyone's private details.
- **Standard library only, Python 3.9 or later.** No third-party imports in `small_hours.py`,
  `try_server.py` or the tests.
- **Behaviour and documentation move together.** The head of `small_hours.py`, README.md and
  USING-SMALL-HOURS.md describe what the code does. A change of behaviour updates all three, and
  CHANGELOG.md under the next version's heading.
- **The texts the model reads are part of the method:** `NOTES_TOOL`, `NOTES_ASK`, `NOTES_FIRST`, the
  message that takes the history's place, and the markers of a cut result. Change them only on
  purpose, and say so in the changelog.
- **Tests:** `python3 -I tests/test_small_hours.py` needs no model and no network beyond loopback.
  Every change keeps it passing. A new behaviour gets a check, and the check is shown to fail
  against a copy where that behaviour is broken.
- **Version:** `__version__` in `small_hours.py` and the newest heading of CHANGELOG.md agree; a test
  holds them to it.

## Commit messages

A summary line in the imperative mood, at most 72 characters; a blank line; then what changed and
why, written for a user of the program. No working notes, logs or measurements of particular runs.
