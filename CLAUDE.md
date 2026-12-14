# Small Hours: notes for coding agents

Small Hours is a single-file proxy (`small_hours.py`) between a coding agent and an
OpenAI-compatible model server. README.md says what it does, USING-SMALL-HOURS.md how it is set up.

## Rules for every change

- **Everything in this repository is public.** Code, comments, documentation, tests, commit
  messages and tags are read by strangers. Write them for a user of the program: what it does, what
  changed and why it matters to them. Never mention a particular machine, network, deployment or
  run, or anyone's private details. The one exception is the configuration Small Hours was tested
  in (the README's "When to use it" and "Tested configuration", and USING-SMALL-HOURS.md, section
  6): plain lines on the hardware, versions and settings, the kind of job, and what the runs showed;
  no tables of runs.
- **Standard library only, Python 3.9 or later.** No third-party imports in `small_hours.py`,
  `small_hours_try.py` or the tests.
- **Behaviour and documentation move together.** README.md and USING-SMALL-HOURS.md describe what
  the code does; the head of `small_hours.py` summarizes it, and `OPTIONS` (what `--help` prints)
  lists every setting with its option and its default. A change of behaviour updates each of these
  that it touches, and CHANGELOG.md under the next version's heading. A test holds the settings the
  code reads, and their options, to `--help` and to both pages.
- **The texts the model reads are part of the method:** `NOTES_TOOL`, `NOTES_ASK`, `NOTES_FIRST`, the
  message that takes the history's place, the markers of a cut result, and those of a message sent
  in (`TOLD_HEAD`, `TOLD_KEPT`, `told_lines`). Change them only on purpose, and say so in the
  changelog.
- **Tests:** `python3 -I tests/test_small_hours.py` needs no model and no network beyond loopback.
  Every change keeps it passing. A new behaviour gets a check, and the check is shown to fail
  against a copy where that behaviour is broken.
- **A release** raises `__version__` in `small_hours.py`, gives CHANGELOG.md a heading for it and
  moves the README's links and its install line to the new tag (`v` and the version): the tests
  hold them to each other, and `pyproject.toml` reads the version from the file. Then a signed tag
  of that name; the package built from the tagged commit, on Linux or macOS (on Windows, setuptools
  writes the package's metadata with CRLF line endings); and a release of the tag on GitHub with
  the wheel and the source package attached, as the install line fetches the wheel from there.
  Small Hours is released on GitHub only, not on PyPI: no page installs it by name.
- **Version:** `__version__` in `small_hours.py` and the newest heading of CHANGELOG.md agree; a test
  holds them to it.

## Commit messages

A summary line in the imperative mood, at most 72 characters; a blank line; then what changed and
why, written for a user of the program. No working notes, logs or measurements of particular runs.
