#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
#
# MIT License
#
# Copyright (c) 2026 moss-n
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""Small Hours: hours-long coding-agent jobs on models with small context windows.

A proxy between a coding agent and an OpenAI-compatible model server (Chat Completions API). The
agent is pointed at Small Hours as if it were the model server. Every request is forwarded and every
response comes back as the model server sent it, with one exception: where the agent streams without
asking for the token count, Small Hours asks for it, reads it, and removes the chunk that carries
only the count.

When a session's context reaches the limit (by the token count of the previous response, or by an
estimate of the next request from its size), Small Hours first asks the model for notes, in a
request of its own: the conversation so far, an instruction, and a `notes` tool whose call is
required, with thinking off. From then on it forwards one message in place of the history up to
that point: the task (the session's first message, verbatim), the notes and the next step. The
agent is not told: it keeps its full history and sends all of it with every request, and Small Hours
finds its position in each one.

It also caps long tool results, makes room when a request does not fit the context window, keeps a
waiting agent's stream open, keeps each session's state in a file so that a restart loses nothing,
forwards only chat completions and the requests SMALL_HOURS_PASS lists, and writes a record of
every decision. A person (or a program) can follow a session as it goes (small-hours watch) and send
it a message (small-hours tell): the message goes into the session's next request, stays there, and
is handed over at every clear, word for word. README.md says what it does and how to set it up;
USING-SMALL-HOURS.md covers each behaviour, each setting and how to read the record. What the model
writes into its notes is the model's; everything else here is code.

Standard library only, Python 3.9 or later. It listens on loopback unless told otherwise, and talks
to one address.

    small-hours                  installed as a package (pipx install small-hours)
    python3 small_hours.py       or this file alone, without installing

Each setting is an environment variable and an option of the command line, which wins. OPTIONS below,
which --help prints, lists each with its default. Each clear, each refusal of the model server, each
change of the limit and each warning is also a line on the console, without the notes.
"""
import argparse
import codecs
import datetime
import hashlib
import http.client
import http.server
import json
import math
import os
import re
import shutil
import socket
import socketserver
import sys
import textwrap
import threading
import time
import traceback

try:
    import fcntl            # the lock on the state folder (lock_state), on Linux and macOS
except ImportError:
    fcntl = None
    import msvcrt           # the same on Windows

__version__ = "0.6.0"

# ---- the settings ---------------------------------------------------------------------------------
# Read from the environment when the file is loaded, and again in main() where the command line gives
# any: an option on the command line wins over the environment. A value that cannot be read leaves its
# setting at the default and puts a line in SETTING_ERRORS: main() prints every such line and does not
# start.
SETTING_ERRORS = []
GIVEN = {}          # the settings the command line gives, by the name of the setting (main)

# Each setting as an option of the command line: (option, setting, what it takes, what it is [default]).
OPTIONS = (
    ("--upstream", "SMALL_HOURS_UPSTREAM", "HOST:PORT", "the model server, host:port, plain HTTP [127.0.0.1:8080]"),
    ("--limit", "SMALL_HOURS_LIMIT", "TOKENS", "tokens at which a session's context counts as full [three quarters of the "
                                               "context window the model server reports; with llama.cpp's router, of "
                                               "each model's, once it is loaded]"),
    ("--addr", "SMALL_HOURS_ADDR", "ADDRESS", "the address Small Hours listens on [127.0.0.1]"),
    ("--port", "SMALL_HOURS_PORT", "PORT", "the port it listens on [8098]"),
    ("--pass", "SMALL_HOURS_PASS", "LIST", "requests other than chat completions that are forwarded unchanged; * for every "
                                           "GET and POST, empty for none [GET /v1/models, GET /models, GET /props, GET /health]"),
    ("--log", "SMALL_HOURS_LOG", "FILE", "the record [small-hours/small-hours.jsonl under $XDG_STATE_HOME or ~/.local/state; "
                                         "on Windows under %LOCALAPPDATA%]"),
    ("--state", "SMALL_HOURS_STATE", "FOLDER", "the folder that holds each session's state; off for none "
                                               "[small-hours-sessions, beside the record]"),
    ("--live", "SMALL_HOURS_LIVE", "FOLDER", "the folder that holds each session's view and inbox (small-hours watch, "
                                             "small-hours tell); off for none [small-hours-live, beside the record]"),
    ("--session-header", "SMALL_HOURS_SESSION_HEADER", "NAME", "the request header that names a session; empty for none "
                                                               "[X-Small-Hours-Session]"),
    ("--tries", "SMALL_HOURS_TRIES", "N", "attempts to obtain the notes [3]"),
    ("--result-chars", "SMALL_HOURS_RESULT_CHARS", "N", "the most characters of one tool result that are forwarded; 0 for "
                                                        "no cap [12000]"),
    ("--keepalive", "SMALL_HOURS_KEEPALIVE", "SECONDS", "seconds between keep-alive lines to an agent whose streamed response "
                                                        "waits for the notes; 0 for none [10]"),
    ("--timeout", "SMALL_HOURS_TIMEOUT", "SECONDS", "seconds to wait for the model server [1800]"),
    ("--always", "SMALL_HOURS_ALWAYS", "N", "1: a clear at every request, for tests only [0]"),
)
OPTION_OF = {name: option for option, name, _, _ in OPTIONS}


def given_as(name):
    """How the setting NAME was given, as its messages name it: its option where the command line gave it."""
    return OPTION_OF[name] if name in GIVEN else name


def raw_setting(name, default):
    """The text of the setting NAME as it was given: on the command line, else in the environment, else DEFAULT."""
    return GIVEN[name] if name in GIVEN else os.environ.get(name, default)


def setting(name, default, read=None):
    """The setting NAME: its DEFAULT where it is not set or empty; otherwise its value, made by READ
    where one is given (READ raises ValueError with what the value must be)."""
    text = raw_setting(name, "").strip()
    if not text:
        return default
    if read is None:
        return text
    try:
        return read(text)
    except ValueError as e:
        SETTING_ERRORS.append("%s is %r: %s." % (given_as(name), text, e))
        return default


def whole(least, most=None):
    """A reader of a whole number from LEAST (up to MOST)."""
    def read(text):
        try:
            n = int(text)
        except ValueError:
            n = None
        if n is None or n < least or (most is not None and n > most):
            raise ValueError("it must be a whole number " + ("from %d to %d" % (least, most) if most is not None
                                                             else "of %d or more" % least))
        return n
    return read


def seconds(zero_allowed):
    """A reader of a number of seconds: more than 0, or 0 as well where ZERO_ALLOWED."""
    def read(text):
        try:
            n = float(text)
        except ValueError:
            n = None
        if n is None or not math.isfinite(n) or n < 0 or (n == 0 and not zero_allowed):
            raise ValueError("it must be a number of seconds, " + ("0 or more" if zero_allowed else "more than 0"))
        return n
    return read


def flag(text):
    """A reader of 0 or 1."""
    if text not in ("0", "1"):
        raise ValueError("it must be 0 or 1")
    return text == "1"


def upstream(text):
    """(host, port) of the model server, from SMALL_HOURS_UPSTREAM: host:port. Small Hours talks plain
    HTTP to it, so http:// before the address and a slash after it are taken off, and https:// is
    refused. The agent's own path (such as /v1/chat/completions) is forwarded as it came, so a path in
    the setting is refused too."""
    if text.lower().startswith("https://"):
        raise ValueError("Small Hours talks plain HTTP to the model server; give the server as host:port, "
                         "for example 127.0.0.1:8080")
    rest = text[len("http://"):] if text.lower().startswith("http://") else text
    if rest.endswith("/"):
        rest = rest[:-1]
    host, colon, port = rest.rpartition(":")
    if (not colon or not host or not port.isdigit() or not 0 < int(port) < 65536 or "/" in rest
            or any(c.isspace() for c in rest)):
        raise ValueError("give the model server as host:port, for example 127.0.0.1:8080; the agent's own path "
                         "(such as /v1/chat/completions) is forwarded as it came")
    return host, int(port)


def default_record():
    """Where the record goes when SMALL_HOURS_LOG is not set: a folder of the user's own, outside any project
    (in a project the agent could read it, and one `git add -A` would publish it)."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    else:
        base = os.environ.get("XDG_STATE_HOME") or ""
        if not os.path.isabs(base):
            base = os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "small-hours", "small-hours.jsonl")


DEFAULT_UPSTREAM = "127.0.0.1:8080"     # where llama.cpp's llama-server listens unless it is told otherwise


def default_state():
    """Where each session's state is kept when SMALL_HOURS_STATE is not set: a folder beside the record."""
    return os.path.join(os.path.dirname(os.path.abspath(LOG)), "small-hours-sessions")


STATE_FORMAT = 1                        # the shape of a state file; a file of another shape is not read
STATE_DAYS = 30                         # a session not used for this many days is deleted at the start


def default_live():
    """Where each session's view and inbox are kept when SMALL_HOURS_LIVE is not set: a folder beside the record."""
    return os.path.join(os.path.dirname(os.path.abspath(LOG)), "small-hours-live")


# The requests other than chat completions that go on to the model server. Nothing else of a model
# server's API is reached through the proxy: Ollama's, for one, downloads, uploads and deletes models
# on request.
DEFAULT_PASS = "GET /v1/models, GET /models, GET /props, GET /health"


def path_only(path):
    """A request's path as the proxy compares it: without its query, and without a slash at its end."""
    return path.split("?", 1)[0].rstrip("/") or "/"


def pass_list(text):
    """The requests that SMALL_HOURS_PASS lets through, as a set of (method, path): entries split by
    commas, each a path with GET or POST before it (GET where none is given). None for "*" alone:
    every GET and POST request. ValueError for an entry that is none of these."""
    if text.strip() == "*":
        return None
    out = set()
    for entry in text.split(","):
        words = entry.split()
        if not words:
            continue
        method, path = ("GET", words[0]) if len(words) == 1 else (words[0].upper(), words[1]) if len(words) == 2 else (None, "")
        if method not in ("GET", "POST") or not path.startswith("/"):
            raise ValueError(entry.strip())
        out.add((method, path_only(path)))
    return frozenset(out)


def pass_shown(passes):
    """The list as the start line, the record and a refusal show it."""
    if passes is None:
        return "every GET and POST request"
    return ", ".join("%s %s" % pair for pair in sorted(passes, key=lambda p: (p[1], p[0]))) or "none"


def read_settings():
    """Reads every setting into the globals below: from the command line where main() put it there
    (GIVEN), else from the environment. Run when the file is loaded, and by main() once more where the
    command line gives any."""
    global ADDR, PORT, UP_HOST, UP_PORT, LIMIT, LIMIT_GIVEN, LOG, LOG_GIVEN, SESSION_HEADER, TRIES, TIMEOUT
    global ALWAYS, RESULT_CHARS, KEEPALIVE, STATE, LIVE, PASS
    del SETTING_ERRORS[:]
    ADDR = setting("SMALL_HOURS_ADDR", "127.0.0.1")
    PORT = setting("SMALL_HOURS_PORT", 8098, whole(1, 65535))
    UP_HOST, UP_PORT = setting("SMALL_HOURS_UPSTREAM", upstream(DEFAULT_UPSTREAM), upstream)
    LIMIT = setting("SMALL_HOURS_LIMIT", None, whole(1))    # None: three quarters of the model server's window (main)
    LIMIT_GIVEN = LIMIT is not None
    log_at = setting("SMALL_HOURS_LOG", "")
    LOG_GIVEN = bool(log_at)
    LOG = log_at or default_record()
    SESSION_HEADER = raw_setting("SMALL_HOURS_SESSION_HEADER", "X-Small-Hours-Session").strip()     # empty: none is read
    TRIES = setting("SMALL_HOURS_TRIES", 3, whole(1))
    TIMEOUT = setting("SMALL_HOURS_TIMEOUT", 1800.0, seconds(False))
    ALWAYS = setting("SMALL_HOURS_ALWAYS", False, flag)
    RESULT_CHARS = setting("SMALL_HOURS_RESULT_CHARS", 12000, whole(0))
    KEEPALIVE = setting("SMALL_HOURS_KEEPALIVE", 10.0, seconds(True))
    state_at = setting("SMALL_HOURS_STATE", "")
    STATE = None if state_at.lower() == "off" else (state_at or default_state())    # None: no state is kept
    live_at = setting("SMALL_HOURS_LIVE", "")
    LIVE = None if live_at.lower() == "off" else (live_at or default_live())    # None: no view is written, no message taken
    try:
        PASS = pass_list(raw_setting("SMALL_HOURS_PASS", DEFAULT_PASS))
    except ValueError as e:
        PASS = frozenset()
        SETTING_ERRORS.append("%s has an entry it cannot read: %r. Each entry is a path that begins with /, with GET or POST "
                              "before it (GET where none is given), and entries are split by commas; * alone lets every GET "
                              "and POST request through." % (given_as("SMALL_HOURS_PASS"), str(e)))


read_settings()

# What --help prints after the options.
SETTINGS_HELP = """\
Each option can be set in the environment instead, by the name that begins its text; an option
given on the command line wins over the environment. Defaults are in brackets. README.md and
USING-SMALL-HOURS.md describe each setting."""


def passes(method, path):
    """Whether a request other than a chat completion goes on to the model server."""
    return PASS is None or (method, path_only(path)) in PASS


MAX_BODY = 256 * 1024 * 1024            # a tool's whole history comes with every request
KEEP_SAME = 16                          # the most conversations kept that began with the same first message
KEEP_MOST = 256                         # the most conversations kept in all; the one used longest ago goes first
READ_TIMEOUT = 300                      # seconds an agent's connection may stay silent while its request is read
GROWN_BYTES = 2000                      # a request this much larger than the one before must count more tokens (serve)

# What of the agent's request stays out of the request for the notes: its limits on the length of an
# answer and its stop sequences are made for its own answers. The notes may need more room than they
# allow, and an answer cut off by them would be taken for one cut off where the window ends.
NOT_FOR_NOTES = ("max_tokens", "max_completion_tokens", "n_predict", "stop")

# The notes tool, word for word as the method was measured with it. Its name and parameters are
# what a gateway that lets through only the tools it knows would know it by.
NOTES_TOOL = {"type": "function", "function": {
    "name": "notes",
    "description": "Hand over your notes ahead of a clear of your memory. The notes file is written from this call, and it is all you keep: after the clear you go on from the task and these notes alone.",
    "parameters": {
        "type": "object",
        "properties": {
            "notes": {"type": "string", "description": "The whole of your notes, as the text of the notes file: what is done and how you checked it, what you changed, what is left in the order to do it, what you found, the commands you need, what did not work."},
            "next": {"type": "string", "description": "One line: the one thing you do first after the clear. Which file, and what to write or change in it; or the one command to run. If nothing is left to do: nothing is left."},
        },
        "required": ["notes", "next"],
        "additionalProperties": False,
    },
}}

# What the notes are to hold.
NOTES_HOLD = ('what is done and how you checked it; what you changed, file by file, and whether each change is checked yet; '
              'what is left, in the order to do it; under a heading "Found", what you took from the files you read, each '
              'with its file and lines, so that you need not read them again (keep what you saw apart from what you only '
              'suppose); if you are still looking for something, where you have looked already and where to look next; '
              'the commands you need, and for output you will need again the narrow command that brings it back; and what '
              'did not work, so that it is not tried again.')

# The request for the notes, for a session whose task is its first message, word for word as the
# method was measured with it.
NOTES_ASK = ('Your memory is full. After your next action it will be CLEARED: everything you know that is not in a file '
             'will be gone, and you will go on from the task and your notes alone. The task as it was given when this '
             'session began (its first message) is handed to you again after the clear, word for word, so do not copy it '
             'into the notes. Whatever you were asked for after that first message is NOT handed over: it belongs in the '
             'notes. So do this one thing now, and nothing else in this action, straight from what you have in mind, '
             'without working it out first: call the notes tool, once. In its field "notes", your notes anew, at most 70 '
             'lines: ' + NOTES_HOLD + ' In its field "next", one line that says the one thing to do next: which file, and '
             'what to write or change in it. If nothing is left to do, that field is "nothing is left". The notes are '
             'kept for you from that call and handed back to you after the clear, with the field "next" as what you do '
             'first.')

STOP = "say in two or three lines what you made and how it was checked, and stop"

# What a model is told that answered the request for its notes with a call of another tool: the
# call is not run (the proxy runs nothing), and the request stands.
NOTES_FIRST = ("Not run. Your memory is full, and until your notes are written no other call of a tool is run. Call the "
               "notes tool now, once: your notes in its field \"notes\", the one next action in its field \"next\".")

# A request for the notes that does not fit into the window goes again smaller (notes_view): at the
# first step down every result of a tool is cut to NOTES_CUT_CHARS characters; at the second only the
# session's first message, a line in the place of what is left out (GAP), and the model's last
# NEWEST_TURNS answers with what came after each are sent, their results cut to NEWEST_CHARS.
NOTES_CUT_CHARS = 2000
NEWEST_TURNS = 3
NEWEST_CHARS = 600
SMALLEST = 2
GAP = ("[%d earlier messages of this session are left out here, so that this request fits into the window. What was "
       "done in them is in the files.]")

# How a model server says that a request does not fit into its window: llama.cpp's server (400,
# exceed_context_size_error), servers in the manner of OpenAI's API (context_length_exceeded, "maximum
# context length", as vLLM says it too), LM Studio ("loaded with context length of only N tokens");
# and HTTP 413.
ROOM = re.compile(r"exceed_context_size|exceeds the available context size|context size has been exceeded|"
                  r"context_length_exceeded|maximum context length|context length of only", re.I)
KEPT_MOST = 1024 * 1024                 # the most of a refusal that is kept back (an error, not an answer)

log_lock = threading.Lock()
table_lock = threading.Lock()
table = {}          # the conversations, by a name of their first message (and of the session's header)
made = {}           # how many conversations were made under each such name: the second is <name>-2, and so on
clock = [0]         # counts the requests, so that the one used longest ago can go


def log(obj):
    """One line of the record, with the time (ISO 8601: the date, the time to the second and the offset
    from UTC). A record file the proxy makes is readable by its owner only (mode 0600, where the system
    has such rights): it holds the model's notes word for word."""
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    line = (json.dumps({"t": now, **obj}) + "\n").encode("utf-8")
    with log_lock:
        fd = os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        try:
            while line:
                line = line[os.write(fd, line):]
        finally:
            os.close(fd)


say_lock = threading.Lock()


def say(text):
    """One line on the console (standard output), with the time: for each clear, each refusal of the
    model server, each change of the limit and each warning, beside the record's line. Never the
    notes: they may quote anything the model read, and the record, readable by its owner only, holds
    them. Where there is no console to write to, the record has it all the same. A line can carry what
    others sent (a model's name, a server's error): it is printed in ASCII, without control characters."""
    text = "".join(c if c.isprintable() else "?" for c in text).encode("ascii", "replace").decode("ascii")
    with say_lock:
        try:
            print("%s Small Hours: %s" % (time.strftime("%H:%M:%S"), text), flush=True)
        except (OSError, ValueError):
            pass


def text_of(message):
    """The text of one message, whether its content is a string or a list of parts."""
    content = (message or {}).get("content")
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content or [] if isinstance(p, dict) and isinstance(p.get("text"), str))


def ident(obj):
    """A short name for a message (or any JSON value) that changes when anything in it does."""
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest()[:16]


def bone(message):
    """A name for a message of the model's or of a tool that stays the same when only its content
    changes: who said it, and the calls it makes or answers. An agent tool that empties its old
    results or drops old thinking changes contents; one that takes messages back, or tidies its
    history into something else, changes this. What the user said is named by its content too: a
    tool does not prune that, and where it has changed, somebody meant it. So is an answer of the
    model's that calls no tool (its thinking, which a tool may drop, is not part of it): named by
    nothing, any two such answers looked alike, and two sessions that began with the same words
    could be taken for one."""
    if not isinstance(message, dict):
        return ident(message)
    role = message.get("role")
    if role == "tool":
        return "tool:%s" % message.get("tool_call_id")
    if role == "assistant":
        calls = message.get("tool_calls")
        ids = [str(c.get("id")) for c in (calls if isinstance(calls, list) else []) if isinstance(c, dict)]
        return "assistant:" + ",".join(ids) if ids else "assistant=" + ident(text_of(message).strip())
    return "%s:%s" % (role, ident(message.get("content")))


def split(messages):
    """(the system messages a request begins with, everything after them)."""
    i = 0
    while i < len(messages) and isinstance(messages[i], dict) and messages[i].get("role") in ("system", "developer"):
        i += 1
    return messages[:i], messages[i:]

# The last line of a result that was cut: what happened to it, and how to ask for what is missing.
CAP_END = ("[The memory proxy cut this result: it was %d characters long, and what you have here is its beginning and its "
           "end. Do not print the whole again. Ask for the part you need: a narrower command (grep for what you look for, "
           "or sed -n 'A,Bp' FILE), or a read of only those lines.]")


def cap_text(text, most):
    """A long result cut to a piece: its beginning (six tenths of `most`) and its end (three tenths),
    each ended at a line where there is one, a line between them that says what was left out, and a
    last line that says how to ask for it. The same text gives the same piece every time. None where
    nothing has to go."""
    if most <= 0 or len(text) <= most:
        return None
    head, tail = text[:most * 6 // 10], text[len(text) - most * 3 // 10:]
    whole_lines = True
    cut = head.rfind("\n")
    if cut >= len(head) // 2:
        head = head[:cut + 1]
    else:
        whole_lines = False
    cut = tail.find("\n")
    if 0 <= cut < len(tail) // 2:
        tail = tail[cut + 1:]
    else:
        whole_lines = False
    left = len(text) - len(head) - len(tail)
    where = ""
    if whole_lines:
        first = head.count("\n") + 1
        lines = text.count("\n", len(head), len(text) - len(tail))
        if lines > 0:
            where = ": lines %d to %d of this result" % (first, first + lines - 1)
    piece = "%s%s[... %d characters left out here by the memory proxy%s ...]\n%s%s%s" % (
        head, "" if head.endswith("\n") else "\n", left, where, tail, "" if tail.endswith("\n") else "\n", CAP_END % len(text))
    return piece if len(piece) < len(text) else None


def capped(messages, most):
    """(the messages with every result of a tool cut to `most` characters, a line for each cut).
    Only messages of the role "tool" are touched, and of those only their text; a message that needs
    no cut is the very one that came, and where none needs one so is the list."""
    if most <= 0:
        return messages, []
    out, cuts = None, []
    for i, m in enumerate(messages):
        if not isinstance(m, dict) or m.get("role") != "tool":
            continue
        content, new, was, now = m.get("content"), None, 0, 0
        if isinstance(content, str):
            piece = cap_text(content, most)
            if piece is not None:
                new, was, now = piece, len(content), len(piece)
        elif isinstance(content, list):
            parts = []
            for p in content:
                piece = cap_text(p["text"], most) if isinstance(p, dict) and isinstance(p.get("text"), str) else None
                if piece is not None:
                    was, now = was + len(p["text"]), now + len(piece)
                    p = {**p, "text": piece}
                parts.append(p)
            if was:
                new = parts
        if new is None:
            continue
        if out is None:
            out = list(messages)
        out[i] = {**m, "content": new}
        cuts.append({"call": str(m.get("tool_call_id")), "chars": was, "kept": now})
    return (messages if out is None else out), cuts


def picture_bytes(messages):
    """How many bytes of these messages are pictures: the parts of a message whose type names an image.
    A picture costs the model a count of tokens of its own, whatever its size in bytes, so the
    reckoning of a request's tokens (reckon) leaves them out of its size."""
    n = 0
    for m in messages:
        content = m.get("content") if isinstance(m, dict) else None
        if isinstance(content, list):
            for p in content:
                if isinstance(p, dict) and "image" in str(p.get("type") or ""):
                    n += len(json.dumps(p, separators=(",", ":")))
    return n


def reckon(conv, size):
    """How many tokens a request of `size` bytes (its pictures left out) holds, reckoned at the rate of
    the last request of this conversation that the model server gave a count for: that count, times
    this size over that one's. None where no count has come yet, as at a session's first request. It
    is close where the new part of the history is text of the kind that came before, and it comes out
    low where that packs more tokens into a byte."""
    if conv.rate_bytes <= 0 or conv.rate_tokens <= 0:
        return None
    return size * conv.rate_tokens // conv.rate_bytes


class Conversation:
    """What the proxy knows of one session of a tool: found again by the text of its first message
    and by the history it sent last (conversation_for)."""

    def __init__(self, key, task, table_key=None):
        self.key = key
        self.table_key = table_key or key   # the name of its first message (and header) it is listed under in the table
        self.task = task            # the text of the session's first message, word for word
        self.seen = []              # the history of the last request that came to it, by bone
        self.used = 0               # when that was (clock)
        self.lock = threading.Lock()
        self.ids = []               # a name for each message of the tool's history that the handoff stands for
        self.bones = []             # the same messages by who said each and its calls alone (bone)
        self.handoff = None         # the one message sent in their place
        self.notes = ""
        self.next = ""
        self.noted = 0              # the clear at which the notes were written (a clear can come without fresh ones)
        self.tokens = 0             # what the last answer reported, prompt and answer together
        self.rate_bytes = 0         # the size of the last request that a count came for, its pictures left out,
        self.rate_tokens = 0        # and what that request alone took: the rate at which the next is reckoned
        self.base = None            # what the session's first request took: the tool's own text and the task
        self.alone = False          # left alone from here on: a clear frees too little (see serve)
        self.full = False
        self.clears = 0
        self.requests = 0
        self.capped = set()         # the results of tools that the record names as cut already
        self.gone = False           # taken out of the table (drop): its state is no longer written
        self.dropping = False       # the record has said that the model server's count stopped growing (serve)
        self.told = []              # the messages sent in (small-hours tell): id, time, text, the file it came in
        self.placed = []            # where those since the last clear stand in the agent's history (told_into)
        self.watched = 0            # how many messages of the agent's history the view has shown
        self.live_failed = False    # its folder in SMALL_HOURS_LIVE could not be made (the record said so once)

    def forget(self):
        self.ids, self.bones, self.handoff, self.notes, self.next, self.noted, self.full = [], [], None, "", "", 0, False
        self.told, self.placed = [], []     # a session that begins again begins without them too
        self.watched = 0                    # and its view shows it begin again, with its task


def common(a, b):
    """How many names two lists have in common, counted from their beginning."""
    n = 0
    while n < len(a) and n < len(b) and a[n] == b[n]:
        n += 1
    return n


def conversation_for(rest, tag=""):
    """The conversation a request belongs to, or None where it holds no message of the user's.

    Sessions are told apart by the text of their first message from the user, by the tag (the
    value of the header SMALL_HOURS_SESSION_HEADER names, where the tool sends one), and, among those that
    began with the same words, by the history each sent last, named by bone (so that a tool that
    empties old results or drops old thinking is still the same session). A request belongs to the
    conversation whose last history it holds whole and goes on from, the longest of them; failing
    that, to the one with which it shares the most messages beyond the first (a tool that took
    messages back); failing that, it is a session of its own. The others keep their notes and
    their place. (Were a session its first message alone, two sessions that began with the same
    words would share one memory, and the newer one would wipe the older one's.)"""
    first = next((m for m in rest if isinstance(m, dict) and m.get("role") == "user"), None)
    if first is None:
        return None
    task = text_of(first).strip()
    key = ident([tag, task]) if tag else ident(task)
    now = [bone(m) for m in rest]
    with table_lock:
        same = table.setdefault(key, [])
        best, rank = None, None
        for conv in same:
            p = common(conv.seen, now)
            whole = p == len(conv.seen)
            if (whole or p > 1) and (rank is None or (whole, p) > rank):
                best, rank = conv, (whole, p)
        if best is None:
            made[key] = made.get(key, 0) + 1
            best = Conversation(key if made[key] == 1 else "%s-%d" % (key, made[key]), task, key)
            same.append(best)
        clock[0] += 1
        best.seen, best.used = now, clock[0]
        if len(same) > KEEP_SAME:
            drop(min(same, key=lambda c: c.used))           # never this one: it was used last
        if sum(len(s) for s in table.values()) > KEEP_MOST:
            drop(min((c for s in table.values() for c in s), key=lambda c: c.used))
        return best


def drop(conv):
    """Takes a conversation out of the table, and deletes its state file: the table keeps KEEP_SAME of the
    conversations that began with the same first message and KEEP_MOST in all, and this one was used
    longest ago. Its session, should it come again, starts afresh. (The caller holds table_lock, or
    nothing else runs yet.)"""
    same = table.get(conv.table_key, [])
    if conv in same:
        same.remove(conv)
    if not same:
        table.pop(conv.table_key, None)
        made.pop(conv.table_key, None)      # none is left under its name, and no file of one either
    conv.gone = True
    drop_state(conv)
    if LIVE is not None:
        shutil.rmtree(os.path.join(LIVE, conv.key), ignore_errors=True)    # its view and inbox go with it


# ---- each session's state, in a file of its own ---------------------------------------------------
# What the proxy knows of a session (its place in the tool's history, the notes, the counts) lives in
# its memory, and a restart would lose it: the tool's next request would come with its whole history and
# no place to find in it. So it is also written to a file per session in SMALL_HOURS_STATE, after every
# request and every clear, and read back at the start. The files hold the session's first message and
# the notes word for word, as the record holds the notes.
STATE_FIELDS = ("task", "seen", "used", "ids", "bones", "handoff", "notes", "next", "noted", "tokens", "rate_bytes",
                "rate_tokens", "base", "alone", "full", "clears", "requests")
# The messages sent in and the view's place: written as well, and read where they are there (a file
# written before they were has none, and its session goes on without them).
LIVE_FIELDS = ("told", "placed", "watched")
STATE_NAME = re.compile(r"[0-9a-f]{16}(?:-[0-9]+)?")


def state_path(key):
    return os.path.join(STATE, key + ".json")


def save(conv):
    """Writes a conversation's state to its file, whole, in the place of the one before: the new file is
    written under another name and then takes the old one's, so that a file is never found half written.
    A file the proxy makes is readable by its owner only (where the system has such rights)."""
    if STATE is None or conv.gone:
        return
    obj = {"format": STATE_FORMAT, "version": __version__, "key": conv.key, "table_key": conv.table_key,
           "made": made.get(conv.table_key, 1), "capped": sorted(conv.capped)}
    obj.update((name, getattr(conv, name)) for name in STATE_FIELDS + LIVE_FIELDS)
    data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    path = state_path(conv.key)
    part = "%s.%d.part" % (path, os.getpid())
    try:
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        try:
            while data:
                data = data[os.write(fd, data):]
        finally:
            os.close(fd)
        os.replace(part, path)
    except OSError as e:
        log({"event": "state not saved", "conv": conv.key, "why": e.strerror or type(e).__name__})


def drop_state(conv):
    """Deletes a conversation's file: the table no longer keeps it."""
    if STATE is None:
        return
    try:
        os.remove(state_path(conv.key))
    except OSError:
        pass


def state_from(obj, name):
    """(a conversation out of the contents of a state file, how many conversations had been made under
    its first message), or ValueError where they are not a state file of this shape."""
    def all_text(field):
        return isinstance(obj.get(field), list) and all(isinstance(x, str) for x in obj[field])

    def number(field):
        return isinstance(obj.get(field), int) and not isinstance(obj.get(field), bool) and obj[field] >= 0

    if not isinstance(obj, dict) or obj.get("format") != STATE_FORMAT:
        raise ValueError("not a state file of the shape this version writes")
    handoff = obj.get("handoff")
    if not (all(f in obj for f in STATE_FIELDS + ("key", "table_key", "made", "capped"))
            and isinstance(obj.get("key"), str) and STATE_NAME.fullmatch(obj["key"]) and name == obj["key"] + ".json"
            and (handoff is None or (isinstance(handoff, dict) and handoff.get("role") == "user" and isinstance(handoff.get("content"), str)))
            and isinstance(obj.get("table_key"), str) and re.fullmatch(r"[0-9a-f]{16}", obj["table_key"])
            and all(isinstance(obj.get(f), str) for f in ("task", "notes", "next"))
            and all(all_text(f) for f in ("seen", "ids", "bones", "capped"))
            and all(number(f) for f in ("used", "noted", "tokens", "rate_bytes", "rate_tokens", "clears", "requests", "made"))
            and (obj.get("base") is None or number("base"))
            and isinstance(obj.get("alone"), bool) and isinstance(obj.get("full"), bool)):
        raise ValueError("a field is missing or of the wrong kind")
    told, placed, watched = obj.get("told", []), obj.get("placed", []), obj.get("watched", 0)
    ids = [m.get("id") for m in told if isinstance(m, dict)]
    if not (isinstance(told, list) and all(isinstance(m, dict) and isinstance(m.get("id"), int) and isinstance(m.get("t"), str)
                                           and isinstance(m.get("text"), str) and isinstance(m.get("file", ""), str) for m in told)
            and isinstance(placed, list) and all(isinstance(p, dict) and p.get("id") in ids and isinstance(p.get("at"), int)
                                                 and not isinstance(p.get("at"), bool) and p["at"] >= 0
                                                 and isinstance(p.get("after"), str) for p in placed)
            and isinstance(watched, int) and not isinstance(watched, bool) and watched >= 0):
        raise ValueError("a field is missing or of the wrong kind")
    conv = Conversation(obj["key"], obj["task"], obj["table_key"])
    for field in STATE_FIELDS:
        setattr(conv, field, obj[field])
    conv.capped = set(obj["capped"])
    conv.told, conv.placed, conv.watched = told, placed, watched
    return conv, obj["made"]


def load_state():
    """Reads the sessions kept in SMALL_HOURS_STATE back into the table, at the start. A file that has
    not been used for STATE_DAYS days is deleted, and so is a piece of one whose writing never ended (the
    proxy was stopped while it wrote); a file that cannot be read is left where it is, and the record names
    it. Of the sessions that began with the same first message, the KEEP_SAME used last are kept, and of
    all, the KEEP_MOST used last, as while it runs. (sessions restored, files deleted)."""
    restored, deleted, now = 0, 0, time.time()
    for name in sorted(os.listdir(STATE)):
        path = os.path.join(STATE, name)
        try:
            if not os.path.isfile(path):
                continue
            age = now - os.path.getmtime(path)
            if name.endswith(".part"):
                if age > 3600:
                    os.remove(path)
                    deleted += 1
                continue
            if not name.endswith(".json"):
                continue
            if age > STATE_DAYS * 86400:
                os.remove(path)
                deleted += 1
                continue
            with open(path, "rb") as f:
                conv, made_before = state_from(json.loads(f.read().decode("utf-8")), name)
        except (OSError, ValueError) as e:
            log({"event": "state unreadable", "file": name, "why": str(e)[:200]})
            continue
        table.setdefault(conv.table_key, []).append(conv)
        made[conv.table_key] = max(made.get(conv.table_key, 0), made_before)
        clock[0] = max(clock[0], conv.used)
        restored += 1
    for same in list(table.values()):
        for conv in sorted(same, key=lambda c: c.used)[:-KEEP_SAME]:
            drop(conv)
            restored -= 1
            deleted += 1
    everyone = sorted((c for same in table.values() for c in same), key=lambda c: c.used)
    for conv in everyone[:max(0, len(everyone) - KEEP_MOST)]:
        drop(conv)
        restored -= 1
        deleted += 1
    return restored, deleted


def lock_state(wait=3.0):
    """Holds the state folder for this process alone: a second Small Hours that kept its sessions there
    would write over this one's files and read them as its own. The lock goes when the process ends,
    however it ends; as the system may take a moment to free it, a lock that is held is tried again for
    WAIT seconds (a restart right after a stop). OSError where another process holds it all that time
    (or the folder cannot be locked)."""
    fd = os.open(os.path.join(STATE, "lock"), os.O_RDWR | os.O_CREAT, 0o600)
    until = time.time() + wait
    while True:
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return fd   # kept open while the process lives: closing it would end the lock
        except OSError:
            if time.time() >= until:
                os.close(fd)
                raise
            time.sleep(0.2)


# ---- following a session, and messages sent in ----------------------------------------------------
# Each session has a folder of its own in SMALL_HOURS_LIVE, named by its key as its state file is:
#   view.txt  the session as it goes, for a person to read along (small-hours watch): what the tools
#             handed back, and what the model writes (its thinking, its text, its calls of tools) as the
#             model server streams it. A long result is shown in part; the agent has it whole.
#   inbox/    a message put here (small-hours tell: a file NAME.txt) goes into the session's next
#             request, after what the tools handed back, as a message of the user's. The agent is not
#             asked and not told. From then on the message stands at that place in every request, as if
#             the agent had sent it; at a clear it is handed over with the task and the notes, word for
#             word (the newest TOLD_MOST characters of such messages), and at every clear after that.
# Of the folder only the inbox is read; the view is for people.
TOLD_HEAD = "[A message from the user, sent while you were working:]"
TOLD_KEPT = (" The messages from the user that are marked as sent while you were working are handed back to you after "
             "the clear as well, word for word: you need not copy them into your notes, and your next action must not go "
             "against them.")
TELL_MOST = 4000            # the most characters of one message; a longer one is cut there (the record says so)
TOLD_MOST = 8000            # the most characters of such messages that a clear hands over, the newest first
VIEW_RESULT = 2000          # the most characters of one result of a tool that the view shows
LIVE_COMMANDS = ("sessions", "watch", "tell")


def live_folder(conv):
    """The session's folder in SMALL_HOURS_LIVE, made where it is not there; None where there is none
    (SMALL_HOURS_LIVE is off, or the folder cannot be made: the record says so once). Its folders are
    the user's alone: the view holds what the tools read."""
    if LIVE is None:
        return None
    folder = os.path.join(LIVE, conv.key)
    try:
        for path in (LIVE, folder, os.path.join(folder, "inbox")):
            if not os.path.isdir(path):
                os.makedirs(path, mode=0o700, exist_ok=True)
        return folder
    except OSError as e:
        if not conv.live_failed:
            conv.live_failed = True
            log({"event": "live not kept", "conv": conv.key, "folder": folder, "why": e.strerror or type(e).__name__})
        return None


def take_messages(conv, folder):
    """The messages in the session's inbox that it has not had yet, oldest first: [(file name, text)]. A
    file whose name ends in .txt is a message; one that is being written has another name until it is
    whole (small-hours tell)."""
    inbox = os.path.join(folder, "inbox")
    try:
        names = sorted(n for n in os.listdir(inbox) if n.endswith(".txt"))
    except OSError:
        return []
    had = {m.get("file") for m in conv.told}       # taken already, where its file could not be removed then
    out = []
    for name in names:
        if name in had:
            continue
        try:
            with open(os.path.join(inbox, name), "rb") as f:
                text = f.read(TELL_MOST * 4 + 4096).decode("utf-8", "replace")
        except OSError:
            continue
        out.append((name, text))
    return out


def tell_now(conv, rest, text, name=""):
    """A message sent in goes into the conversation: from this request on it stands after the last message
    of `rest`, the agent's history as this request brought it. A message longer than TELL_MOST characters is
    cut there. (the message as it is kept: its id, its time, its text, its file)"""
    text = text.strip()
    m = {"id": conv.told[-1]["id"] + 1 if conv.told else 1,
         "t": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "text": text[:TELL_MOST], "file": name}
    if len(text) > TELL_MOST:
        m["was"] = len(text)
    conv.told.append(m)
    conv.placed.append({"id": m["id"], "at": len(rest), "after": bone(rest[-1]) if rest else ""})
    return m


def told_message(m):
    """A message sent in, as the model reads it."""
    return {"role": "user", "content": TOLD_HEAD + "\n\n" + m["text"]}


def told_into(conv, rest, whole):
    """(`whole`, what place() made of the agent's history, with each message sent in since the last clear at
    its place: after the message of the agent's that was its last when the message came; how many). A
    message whose place the agent took back (its history no longer holds what the message came after)
    moves to the end of the history, and the record says so."""
    texts = {m["id"]: m for m in conv.told}
    conv.placed = [p for p in conv.placed if p["id"] in texts]
    if not conv.placed:
        return whole, 0
    cut = len(conv.ids)
    for p in conv.placed:
        at = p["at"]
        if not (cut <= at <= len(rest) and (at == 0 or bone(rest[at - 1]) == p["after"])):
            p["at"], p["after"] = len(rest), bone(rest[-1]) if rest else ""
            log({"event": "told moved", "conv": conv.key, "id": p["id"], "to": len(rest)})
    out = list(whole)
    for p in sorted(conv.placed, key=lambda p: (p["at"], p["id"]), reverse=True):
        out.insert((1 if cut else 0) + p["at"] - cut, told_message(texts[p["id"]]))
    return out, len(conv.placed)


def told_kept(conv):
    """(the messages sent in that a clear hands over: the newest, up to TOLD_MOST characters, oldest first;
    how many older ones are left out)."""
    kept, size = [], 0
    for m in reversed(conv.told):
        if kept and size + len(m["text"]) > TOLD_MOST:
            break
        kept.insert(0, m)
        size += len(m["text"])
    return kept, len(conv.told) - len(kept)


def told_lines(conv):
    """The messages sent in, as a clear hands them over (handoff_text, handoff_without_notes): at the end of
    its message, after what to do now, word for word, oldest first, each with its time. Nothing where none
    came. (At the end, because a model that has just been cleared reads what to do now and does it; a line
    between the notes and that is passed over.)"""
    kept, left = told_kept(conv)
    if not kept:
        return []
    lines = ["", "MESSAGES FROM THE USER, sent while you worked, word for word and oldest first. They count over the "
                 "next action above: where one asks for something else, do what it asks; where two of them differ, the "
                 "later one counts:"]
    if left:
        lines.append("[%d older message%s left out here, for room]" % (left, "" if left == 1 else "s"))
    return lines + ["[sent at %s] %s" % (m["t"][11:16], m["text"]) for m in kept]


# Control characters but the tab and the line end, and the marks that turn the direction of text: in a
# terminal they move the cursor, rewrite or hide lines, change its title, or show words in another order
# than they stand in. What a tool returned or the model wrote is never shown with them.
UNSAFE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f‎‏‪-‮⁦-⁩]")


def harmless(text):
    """Text for a terminal: an escape shown as ␛, every other control character (but the tab and the line
    end) and every mark that turns the direction of text as ·, a line end of two characters as one."""
    return UNSAFE.sub(lambda m: "␛" if m.group() == "\x1b" else "·", text.replace("\r\n", "\n"))


def shortened(text, most, lines=30):
    """A long text for the view: its beginning and its end, and a line for what is left out between them; at
    most `lines` lines (of a longer one the first two thirds and the last third of that many), and at most
    `most` characters."""
    rows = text.split("\n")
    if len(rows) > lines:
        head, tail = rows[:lines * 2 // 3], rows[len(rows) - lines // 3:]
        text = "\n".join(head + ["[... %d lines left out of the view ...]" % (len(rows) - len(head) - len(tail))] + tail)
    if len(text) <= most:
        return text
    head, tail = text[:most * 2 // 3], text[len(text) - most // 3:]
    return "%s\n[... %d characters left out of the view ...]\n%s" % (head, len(text) - len(head) - len(tail), tail)


class View:
    """A session's view.txt, open while one request of the session is served (SMALL_HOURS_LIVE). Written as
    the request goes, every piece made harmless for a terminal first; never read back. Where it cannot be
    written, nothing is (the session goes on)."""

    def __init__(self, folder):
        self.fd, self.kind, self.last = None, None, "\n"
        try:
            self.fd = os.open(os.path.join(folder, "view.txt"), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        except OSError:
            pass

    def write(self, text):
        text = harmless(text)
        if self.fd is None or not text:
            return
        data = text.encode("utf-8", "replace")
        try:
            while data:
                data = data[os.write(self.fd, data):]
        except OSError:
            self.close()
            return
        self.last = text[-1]

    def line(self, text):
        """A line (or lines) of its own."""
        self.kind = None
        self.write(("" if self.last == "\n" else "\n") + text + "\n")

    def request(self, conv, rest):
        """The head of a request: the session's task where the view shows the session for the first time; then
        what the agent's history holds that came since the request before (what the tools handed back, what the
        user wrote). The model's answers were shown as they came."""
        start = min(conv.watched, len(rest))
        if conv.watched == 0:
            self.line("\n=== Small Hours, session %s ===\n[task]\n%s" % (conv.key, shortened(conv.task, 4 * VIEW_RESULT)))
            start = 1
        self.line("\n--- request %d, %s ---" % (conv.requests, time.strftime("%H:%M:%S")))
        names = {}
        for m in rest:
            calls = m.get("tool_calls") if m.get("role") == "assistant" else None
            for c in calls if isinstance(calls, list) else []:
                fn = c.get("function") if isinstance(c, dict) and isinstance(c.get("function"), dict) else {}
                if isinstance(c, dict):
                    names[str(c.get("id"))] = fn.get("name") if isinstance(fn.get("name"), str) else "a tool"
        for m in rest[start:]:
            text = text_of(m)
            if m.get("role") == "tool":
                self.line("[result of %s, %d characters]\n%s" % (names.get(str(m.get("tool_call_id")), "a tool"), len(text),
                                                                  shortened(text, VIEW_RESULT)))
            elif m.get("role") == "user":
                self.line("[user]\n" + shortened(text, VIEW_RESULT))
        conv.watched = len(rest)

    def told(self, m):
        self.line("[message sent in at %s, put into this request]\n%s" % (m["t"][11:19], m["text"]))

    def part(self, part):
        """One piece of the model's answer, as the model server sent it: thinking, text, calls of tools."""
        thinking = next((part[k] for k in ("reasoning_content", "reasoning") if isinstance(part.get(k), str) and part[k]), "")
        if thinking:
            self.piece("thinking", "[thinking]", thinking)
        if isinstance(part.get("content"), str) and part["content"]:
            self.piece("text", "[text]", part["content"])
        calls = part.get("tool_calls")
        for i, call in enumerate(calls if isinstance(calls, list) else []):
            if not isinstance(call, dict):
                continue
            fn = call.get("function") if isinstance(call.get("function"), dict) else {}
            name = fn.get("name") if isinstance(fn.get("name"), str) and fn.get("name") else "a tool"
            index = call.get("index", i)
            self.piece(("call", index if isinstance(index, int) else i), "[call %s]" % name,
                       fn.get("arguments") if isinstance(fn.get("arguments"), str) else "")

    def piece(self, kind, head, text):
        if self.kind != kind:
            self.line(head)
            self.kind = kind
        self.write(text)

    def close(self):
        if self.fd is not None:
            if self.last != "\n":
                try:
                    os.write(self.fd, b"\n")
                except OSError:
                    pass
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


def clean_live():
    """Deletes the folders in SMALL_HOURS_LIVE of the sessions not used for STATE_DAYS days (by their view), at
    the start, as their state files go. (how many)"""
    n, now = 0, time.time()
    for name in sorted(os.listdir(LIVE)):
        folder = os.path.join(LIVE, name)
        if not (STATE_NAME.fullmatch(name) and os.path.isdir(folder)):
            continue
        view = os.path.join(folder, "view.txt")
        try:
            when = os.path.getmtime(view if os.path.exists(view) else folder)
        except OSError:
            continue
        if now - when > STATE_DAYS * 86400:
            shutil.rmtree(folder, ignore_errors=True)
            n += 1
    return n


def place(conv, rest):
    """(what to send in the place of the tool's history, a word on how the place was found).

    The tool sends its whole history with every request. conv.ids names the messages at its
    beginning that the handoff stands for. Unchanged: the handoff, then what came after them."""
    cut = len(conv.ids)
    if cut == 0:
        return rest, "nothing replaced yet"
    n = 0
    while n < cut and n < len(rest) and ident(rest[n]) == conv.ids[n]:
        n += 1
    if n == cut:
        return [conv.handoff] + rest[cut:], "found"
    # The history no longer begins with what was replaced, byte for byte. A tool does two things to
    # a long history (OpenCode does both):
    # - It changes the content of messages it sent before: it empties old results, it drops old
    #   thinking. They are still the same messages at the same places: who said each, and the calls
    #   it makes or answers, are as they were (bone). The handoff stands for them as they were when
    #   the notes were written, so the place stays where it is and nothing is sent again.
    # - It takes its last messages back, or puts others in their place. Then the place moves back
    #   to where the two part, and never into the middle of a call and its results. What lies
    #   between there and the old place is sent again as it is now; the notes hold it too, which
    #   costs room and loses nothing.
    b = n
    if len(conv.bones) == cut:
        while b < cut and b < len(rest) and bone(rest[b]) == conv.bones[b]:
            b += 1
    if b == cut:
        changed = sum(1 for i in range(n, cut) if ident(rest[i]) != conv.ids[i])
        conv.ids = [ident(m) for m in rest[:cut]]
        return [conv.handoff] + rest[cut:], "found (%d of the %d messages replaced had changed their content)" % (changed, cut)
    n = b
    why = "the history is shorter than what was replaced" if len(rest) < cut else "another message stands where a replaced one stood"
    while 0 < n < len(rest) and isinstance(rest[n], dict) and rest[n].get("role") == "tool":
        n -= 1
    if n <= 1:
        # nothing in common beyond the first message: the tool threw this session's history away.
        # (Another session that began with the same words gets a conversation of its own in
        # conversation_for.) It starts afresh.
        conv.forget()
        return rest, "began again (%s, from message %d of %d on)" % (why, n + 1, cut)
    conv.ids = [ident(m) for m in rest[:n]]
    conv.bones = conv.bones[:n]
    return [conv.handoff] + rest[n:], "moved back to message %d of %d (%s)" % (n, cut, why)


def handoff_text(conv):
    """The one message that stands for everything before a clear."""
    head = ("Your memory was full, so everything before this message has been CLEARED on purpose (clear number %d of "
            "this session). Nothing is lost: the state of the work is in the files, the task follows here as it was "
            "given when this session began, word for word, and your own notes follow below it." % conv.clears)
    lines = [head, "",
             "THE TASK, as it was given when this session began (its first message, word for word):", conv.task, "",
             "YOUR NOTES (you wrote them just before the clear; they are in no file, they are kept for you and handed "
             "back like this every time):", conv.notes, ""]
    if re.match(r"\W*nothing\s+is\s+left", conv.next, re.I):
        lines.append("WHAT TO DO NOW: your notes say that nothing is left to do. If that is so, start nothing new and do "
                     "not check everything once more: %s. Only if your notes are wrong about it, and something is still "
                     "left, do that one thing." % STOP)
    else:
        lines += [
            "WHAT TO DO NOW: " + (conv.next or "your notes name no next action. Decide the one next thing from them "
                                  "(which file, what to write or change in it) and do it. If you find that nothing is "
                                  "left to do, %s." % STOP),
            "- Do that now, from these notes.",
            "- Read when the action needs something your notes do not hold. Then read only that piece.",
            "- If you look for something and do not find it, keep in mind where you looked and where to look next: you "
            "are asked for your notes again before the next clear, and what is not in them then is gone.",
            "- A file you wrote and a check that fails are progress.",
            "- When everything the task asks for is done, do not look for more to do: %s." % STOP,
        ]
    return "\n".join(lines + told_lines(conv))


def handoff_without_notes(conv):
    """The one message that stands for everything before a clear for which no fresh notes came (the
    request for them did not fit into the window even in its smallest form, or the tool's request did
    not fit and the model did not hand them over): the task, the notes of an earlier clear where
    there are some, and the word that the newest work is in the files alone."""
    since = "your notes were written (at clear number %d)" % conv.noted if conv.notes else "this session began"
    head = ("Your memory was full, so everything before this message has been CLEARED on purpose (clear number %d of "
            "this session). This time no notes could be taken from you before the clear, so what you did since %s is "
            "in the files alone." % (conv.clears, since))
    lines = [head, "",
             "THE TASK, as it was given when this session began (its first message, word for word):", conv.task, ""]
    if conv.notes:
        lines += ["YOUR NOTES from clear number %d (they say where the work stood then; what you did after that is not "
                  "in them):" % conv.noted, conv.notes, ""]
    lines += [
        "WHAT TO DO NOW: find out from the files where the work stands: what you changed (where the work is in a git "
        "repository, git status and git diff say it), and the check the task names, if it names one. Read only the "
        "pieces you need, then go on with the task from there.",
        "- If you look for something and do not find it, keep in mind where you looked and where to look next: you "
        "are asked for your notes again before the next clear, and what is not in them then is gone.",
        "- A file you wrote and a check that fails are progress.",
        "- When everything the task asks for is done, do not look for more to do: %s." % STOP,
    ]
    return "\n".join(lines + told_lines(conv))


def notes_view(view, level):
    """What a request for the notes carries of the conversation. Level 0: the conversation as it goes
    to the model (every result of a tool cut to SMALL_HOURS_RESULT_CHARS). Level 1: every result cut to
    NOTES_CUT_CHARS. Level 2: the first message (the task, or the message that stands for a clear), a
    line that says how many messages are left out, and the model's last NEWEST_TURNS answers with
    everything after each (so that no call is parted from its results), their results cut to
    NEWEST_CHARS."""
    if level == 0:
        return capped(view, RESULT_CHARS)[0]
    if level == 1:
        return capped(view, min(RESULT_CHARS, NOTES_CUT_CHARS) if RESULT_CHARS else NOTES_CUT_CHARS)[0]
    starts = [i for i, m in enumerate(view) if i > 0 and isinstance(m, dict) and m.get("role") == "assistant"]
    start = starts[-NEWEST_TURNS] if len(starts) >= NEWEST_TURNS else (starts[0] if starts else len(view))
    newest = capped(view[start:], NEWEST_CHARS)[0]
    if start <= 1:
        return view[:1] + newest
    return view[:1] + [{"role": "user", "content": GAP % (start - 1)}] + newest


def smaller_form(view, level, too_large):
    """The next form of the request for the notes after `level` that is not the same as `too_large` (a form
    that did not fit: one that cuts nothing more is no smaller), as (level, messages); None where there is none."""
    while level < SMALLEST:
        level += 1
        form = notes_view(view, level)
        if form != too_large:
            return level, form
    return None


def no_room(status, body):
    """Whether a model server turned a request down because it does not fit into the window."""
    if status == 200:
        return False
    return status == 413 or bool(ROOM.search((body or b"").decode("utf-8", "replace")))


def error_text(body):
    """A refusal in a few words: the model server's error message where its answer holds one."""
    text = (body or b"").decode("utf-8", "replace")
    try:
        obj = json.loads(text)
        err = obj.get("error") if isinstance(obj, dict) else None
        message = err.get("message") if isinstance(err, dict) else err
        if isinstance(message, str):
            text = message
    except ValueError:
        pass
    return " ".join(text.split())[:200]


class Answer:
    """Reads a model server's answer as it passes: the token count, and a tool call if there is one."""

    def __init__(self):
        self.buf = b""
        self.usage = None
        self.calls = {}
        self.finish = None
        self.view = None            # the session's view, which gets every piece of the answer as it comes (View)
        self.done = False
        self.bytes = 0
        self.status = None
        self.kept = None            # a refusal kept back whole, not handed to the tool (Handler.call)
        self.kept_type = None
        self.dropped = 0            # pieces with the count alone kept from the tool (UsageFilter)
        self.error = None           # a refusal that went to the tool as the last event of a stream, in a few words

    def feed(self, chunk, stream):
        self.bytes += len(chunk)
        self.buf += chunk
        if not stream:
            return
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            line = line.strip()
            if not line.startswith(b"data:"):
                continue
            payload = line[5:].strip()
            if payload == b"[DONE]":
                self.done = True
                continue
            try:
                self.take(json.loads(payload))
            except ValueError:
                pass

    def end(self, stream):
        if not stream:
            try:
                self.take(json.loads(self.buf))
            except ValueError:
                pass
        self.buf = b""

    def take(self, obj):
        """Reads one piece of an answer. A part of an odd shape (a choice, a call or a function that is no
        object, an index that is no number) is passed over: the answer goes to the tool as it came all
        the same."""
        if not isinstance(obj, dict):
            return
        if isinstance(obj.get("usage"), dict):
            self.usage = obj["usage"]
        choices = obj.get("choices")
        for choice in choices if isinstance(choices, list) else []:
            if not isinstance(choice, dict):
                continue
            part = choice.get("delta") or choice.get("message")
            if self.view is not None and isinstance(part, dict):
                self.view.part(part)
            calls = part.get("tool_calls") if isinstance(part, dict) else None
            for call in calls if isinstance(calls, list) else []:
                if not isinstance(call, dict):
                    continue
                index = call.get("index", 0)
                if isinstance(index, bool) or not isinstance(index, int):
                    try:
                        index = int(index)
                    except (TypeError, ValueError):
                        index = 0
                slot = self.calls.setdefault(index, {"name": "", "arguments": ""})
                fn = call.get("function")
                fn = fn if isinstance(fn, dict) else {}
                if isinstance(fn.get("name"), str) and fn["name"]:
                    slot["name"] = fn["name"]
                if isinstance(fn.get("arguments"), str):
                    slot["arguments"] += fn["arguments"]
            if choice.get("finish_reason"):
                self.finish = choice["finish_reason"]

    @staticmethod
    def count(value):
        """A count of tokens as the model server gave it, or None where it gave none that is a number."""
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    def tokens(self):
        """What the request and its answer took together; None where no count came."""
        u = self.usage or {}
        prompt = self.count(u.get("prompt_tokens"))
        return None if prompt is None else prompt + (self.count(u.get("completion_tokens")) or 0)

    def prompt(self):
        """What the request alone took, without the answer to it; None where no count came."""
        return self.count((self.usage or {}).get("prompt_tokens"))


class UsageFilter:
    """A streamed answer on its way to a tool that did not ask for the token count: the proxy asked for it
    (stream_options.include_usage) to read it. The piece that carries the count and no answer (no choices,
    or an empty list of them) is taken out, with the empty line that ends it; nothing else is. A tool need
    not expect a piece without an answer that it did not ask for, and one that reads the first answer of
    every piece fails on it. Everything else goes on byte for byte, a whole line at a time."""

    def __init__(self):
        self.buf = b""
        self.skip_end = False       # the empty line that ends a piece that was taken out goes too
        self.dropped = 0

    def feed(self, chunk):
        """What of these bytes goes on to the tool now: every whole line that came, but the piece taken out."""
        self.buf += chunk
        if b"\n" not in self.buf:
            return b""
        lines = self.buf.split(b"\n")
        self.buf = lines.pop()
        return b"".join(self.line(l + b"\n") for l in lines)

    def end(self):
        """What is left at the end of the answer: a last line without its line end."""
        rest, self.buf = self.buf, b""
        return self.line(rest) if rest else b""

    def line(self, line):
        text = line.strip()
        if self.skip_end:
            self.skip_end = False
            if not text:
                return b""
        if text.startswith(b"data:") and b'"usage"' in text and self.count_only(text[5:].strip()):
            self.dropped += 1
            self.skip_end = True
            return b""
        return line

    @staticmethod
    def count_only(payload):
        try:
            obj = json.loads(payload)
        except ValueError:
            return False
        return isinstance(obj, dict) and isinstance(obj.get("usage"), dict) and not obj.get("choices")


def notes_from(answer):
    """(notes, next) out of an answer to the request for the notes, or None where it holds no call that will do."""
    for _, call in sorted(answer.calls.items()):
        if call["name"] != "notes":
            continue
        try:
            args = json.loads(call["arguments"])
        except ValueError:
            continue
        if isinstance(args, dict) and isinstance(args.get("notes"), str) and args["notes"].strip() and isinstance(args.get("next"), str):
            return args["notes"].strip(), " ".join(args["next"].split())
    return None


class Refuse(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code, self.message = code, message


class AgentGone(Exception):
    """The agent's connection broke while its answer was written to it: the agent hung up (it gave up, or
    it was stopped) before the answer was whole. Not a fault of the model server's."""


def shape_problem(req):
    """What makes a chat request one that the proxy cannot manage, in a few words; None where it can.
    Such a request goes on to the model server as it came, and the server says what is wrong with it."""
    if not isinstance(req, dict):
        return "the body is no JSON object"
    if not isinstance(req.get("messages"), list):
        return "its messages are no list"
    if not all(isinstance(m, dict) for m in req["messages"]):
        return "a message is no object"
    for name in ("stream_options", "chat_template_kwargs"):
        if req.get(name) is not None and not isinstance(req[name], dict):
            return "its %s is no object" % name
    return None


# What keeps a waiting tool's streamed answer alive: a comment, in an event stream's terms, which a
# reader of the stream passes over.
KEEPALIVE_LINE = b": small-hours: the answer follows\n\n"


class KeepAlive(threading.Thread):
    """While a tool that asked for a streamed answer waits for it (the notes are written first, then its
    request goes on): every SMALL_HOURS_KEEPALIVE seconds a line that a reader of an event stream passes
    over, so that a tool with a short time limit does not give up. The head of the answer (200, an event
    stream) goes with the first such line, and that one comes only once the tool has waited that long."""

    def __init__(self, handler):
        threading.Thread.__init__(self, daemon=True)
        self.handler = handler
        self.done = threading.Event()
        self.lines = 0

    def run(self):
        h = self.handler
        while not self.done.wait(KEEPALIVE):
            try:
                if not h.head_sent:
                    h.send_response(200)
                    h.send_header("Content-Type", "text/event-stream")
                    h.send_header("Cache-Control", "no-cache")
                    h.send_header("Connection", "close")
                    h.end_headers()
                    h.close_connection = True
                    h.head_sent = True
                h.wfile.write(KEEPALIVE_LINE)
                h.wfile.flush()
                self.lines += 1
            except (OSError, ValueError):
                return              # the tool is gone; its request is still served, and the notes are kept

    def stop(self):
        """Ends the lines; when this returns, none is being written."""
        self.done.set()
        self.join()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "small-hours/" + __version__
    timeout = READ_TIMEOUT  # a connection that stays silent this long while its request is read is closed
    keepalive = None        # this request's keep-alive lines, once they were started (KeepAlive)
    head_sent = False       # the head of a streamed answer went to the tool before the model server's answer came
    relayed = None          # the type of the model server's answer, once its head went to the tool (call)
    watching = None         # the session's view while this request is served (View), where it has one

    def log_message(self, fmt, *args):
        pass

    def read_done(self):
        """The request is read: from here on the connection has no time limit, as READ_TIMEOUT is for
        reading a request alone. (A socket with a time limit waits for room before every write, and on
        Windows Subsystem for Linux 1 that wait can fail to end, holding the answer for the whole limit.)"""
        self.connection.settimeout(None)

    def send_error(self, code, message=None, explain=None):
        """http.server's own answers: to a request it cannot read, or with a method this server does not have."""
        self.read_done()
        http.server.BaseHTTPRequestHandler.send_error(self, code, message, explain)

    def to_agent(self, data):
        """Writes a piece of an answer to the agent. AgentGone where its connection broke."""
        try:
            self.wfile.write(data)
            self.wfile.flush()
        except OSError as e:
            raise AgentGone(type(e).__name__)

    def head_to_agent(self, status, kind, length=None):
        """Writes the head of an answer to the agent. AgentGone where its connection broke."""
        try:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            if length is None:
                self.send_header("Cache-Control", "no-cache")
            else:
                self.send_header("Content-Length", str(length))
            self.send_header("Connection", "close")
            self.end_headers()
        except OSError as e:
            raise AgentGone(type(e).__name__)
        self.close_connection = True

    def wait_aloud(self, stream):
        """Starts the keep-alive lines, where the tool asked for a streamed answer and they are not switched off."""
        if stream and KEEPALIVE > 0 and self.keepalive is None:
            self.keepalive = KeepAlive(self)
            self.keepalive.start()

    def quiet(self):
        """Ends the keep-alive lines, before anything else is written to the tool."""
        if self.keepalive is not None:
            self.keepalive.stop()

    def send_event_error(self, status, body):
        """A refusal, where the head of a streamed answer went to the tool already: as the stream's last
        event, an error in the form that OpenAI's API and llama.cpp's server use in the middle of a stream
        (the model server's own error where its answer holds one, with the status as its code)."""
        err = None
        try:
            obj = json.loads((body or b"").decode("utf-8", "replace"))
            err = obj.get("error") if isinstance(obj, dict) else None
        except ValueError:
            pass
        err = dict(err) if isinstance(err, dict) else {"message": error_text(body) or "HTTP %d" % status}
        err.setdefault("code", status)
        try:
            self.wfile.write(b"data: " + json.dumps({"error": err}).encode() + b"\n\n")
            self.wfile.flush()
        except OSError:
            pass
        self.close_connection = True

    def send_json(self, code, obj):
        """An answer of the proxy's own (a refusal, or an error), as JSON; as the stream's last event where
        the head of a streamed answer went to the tool already. Where the head of the model server's answer
        went to the tool, and maybe part of the answer, nothing can be put in front of it: a stream ends with
        the error as its last event, and another answer ends where it broke off. Where the agent hung up,
        nothing."""
        self.quiet()
        if self.head_sent or (self.relayed is not None and "text/event-stream" in self.relayed):
            self.send_event_error(code, json.dumps(obj).encode())
            return
        if self.relayed is not None:
            self.close_connection = True
            return
        body = json.dumps(obj).encode()
        try:
            self.head_to_agent(code, "application/json", len(body))
            self.to_agent(body)
        except AgentGone:
            self.close_connection = True

    def read_body(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            data = b""
            while True:
                try:
                    size = int(self.rfile.readline(64).split(b";")[0].strip() or b"0", 16)
                except ValueError:
                    size = -1
                if size < 0:
                    raise Refuse(400, "the request's chunked body cannot be read")
                if size == 0:
                    while self.rfile.readline(1024).strip():
                        pass
                    return data
                if len(data) + size > MAX_BODY:
                    raise Refuse(413, "request too large")
                data += self.rfile.read(size)
                self.rfile.readline(8)
        length = self.headers.get("Content-Length") or "0"
        if not length.isdigit() or int(length) > MAX_BODY:
            raise Refuse(413, "request too large, or without a length")
        return self.rfile.read(int(length))

    def headers_on(self, data, stream):
        out = {"Content-Type": "application/json", "Content-Length": str(len(data)),
               "Accept": "text/event-stream" if stream else "application/json"}
        if self.headers.get("Authorization"):
            out["Authorization"] = self.headers["Authorization"]      # the tool's own key for its model server
        return out

    def call(self, data, stream, relay, hold=False, drop_usage=False):
        """Sends one request to the model server and reads the answer; with relay, hands it to the tool as
        it comes. A refusal (any status but 200) is kept back whole in answer.kept instead where the
        answer is not relayed, or where hold says so: then the caller decides what becomes of it. With
        drop_usage, the piece of a streamed answer that carries the count alone does not reach the tool
        (UsageFilter). Where the head of the answer went to the tool already (KeepAlive), the model
        server's answer follows it, and a refusal goes as the stream's last event."""
        answer = Answer()
        answer.view = self.watching if relay else None      # an answer the agent gets is shown as it comes
        conn = http.client.HTTPConnection(UP_HOST, UP_PORT, timeout=TIMEOUT)
        try:
            conn.request("POST", self.path, body=data, headers=self.headers_on(data, stream))
            resp = conn.getresponse()
            answer.status = resp.status
            if resp.status != 200 and (hold or not relay):
                answer.kept = resp.read(KEPT_MOST)
                answer.kept_type = resp.getheader("Content-Type") or "application/json"
                answer.bytes = len(answer.kept)
                return answer
            usage = UsageFilter() if relay and drop_usage and stream and resp.status == 200 else None
            if relay:
                self.quiet()
                if not self.head_sent:
                    self.relayed = resp.getheader("Content-Type") or "application/json"
                    self.head_to_agent(resp.status, self.relayed)
                elif resp.status != 200:
                    body = resp.read(KEPT_MOST)
                    answer.bytes, answer.error = len(body), error_text(body)
                    self.send_event_error(resp.status, body)
                    return answer
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                if relay:
                    out = usage.feed(chunk) if usage else chunk
                    if out:
                        self.to_agent(out)
                answer.feed(chunk, stream)
            if usage:
                out = usage.end()
                if out:
                    self.to_agent(out)
                answer.dropped = usage.dropped
            if resp.length:
                # the answer ended before the length the model server named for it: it broke off
                raise http.client.IncompleteRead(b"", resp.length)
            answer.end(stream)
            return answer
        finally:
            conn.close()

    def send_kept(self, answer):
        """Hands the tool a refusal that was kept back, as the model server sent it; as the stream's last
        event where the head of a streamed answer went to the tool already."""
        self.quiet()
        if self.head_sent:
            answer.error = error_text(answer.kept)
            self.send_event_error(answer.status, answer.kept)
            return
        self.head_to_agent(answer.status, answer.kept_type or "application/json", len(answer.kept))
        self.to_agent(answer.kept)

    def pass_on(self, method, raw):
        """A request that is no chat request, where SMALL_HOURS_PASS lets it through; and a request to
        the chat path that the proxy does not manage (shape_problem; the model server says what is wrong
        with it): to the model server and back, untouched."""
        conn = http.client.HTTPConnection(UP_HOST, UP_PORT, timeout=TIMEOUT)
        try:
            headers = {k: v for k, v in self.headers.items() if k.lower() in ("content-type", "accept", "authorization")}
            if raw is not None:
                headers["Content-Length"] = str(len(raw))
            conn.request(method, self.path, body=raw, headers=headers)
            resp = conn.getresponse()
            status, kind, body = resp.status, resp.getheader("Content-Type") or "application/json", resp.read()
        except (OSError, http.client.HTTPException) as e:
            self.send_json(502, {"error": {"message": "Small Hours: the model server did not answer (%s)" % type(e).__name__}})
            return
        finally:
            conn.close()
        try:
            self.head_to_agent(status, kind, len(body))
            self.to_agent(body)
        except AgentGone:
            self.close_connection = True        # the agent hung up: nothing is left to do for it

    def not_passed_on(self, method):
        """A request that SMALL_HOURS_PASS does not let through: 404, as for a path the model server does
        not have, with a message that names the setting. The record keeps the method and the path
        (without the query)."""
        path = self.path.split("?", 1)[0][:200]
        log({"event": "not passed on", "method": method, "path": path})
        self.send_json(404, {"error": {
            "message": "Small Hours: %s %s is not passed on to the model server. Besides chat completions, only the requests "
                       "that SMALL_HOURS_PASS lists go on (now: %s)." % (method, path, pass_shown(PASS)),
            "type": "not_passed_on", "code": 404}})

    def do_GET(self):
        self.read_done()
        if passes("GET", self.path):
            self.pass_on("GET", None)
        else:
            self.not_passed_on("GET")

    def do_POST(self):
        self.keepalive, self.head_sent, self.relayed, self.watching = None, False, None, None
        try:
            raw = self.read_body()
        except Refuse as e:
            self.read_done()
            self.send_json(e.code, {"error": {"message": "Small Hours: " + e.message}})
            return
        self.read_done()
        if self.path.split("?", 1)[0].rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
            if passes("POST", self.path):
                self.pass_on("POST", raw)
            else:
                self.not_passed_on("POST")
            return
        try:
            req = json.loads(raw)
        except ValueError:
            req = None
        odd = shape_problem(req)
        if odd:
            log({"event": "not managed", "why": odd})
            self.pass_on("POST", raw)           # not the proxy's to judge: the model server says what is wrong with it
            return
        system, rest = split(req["messages"])
        conv = conversation_for(rest, (self.headers.get(SESSION_HEADER) or "").strip() if SESSION_HEADER else "")
        if conv is None:
            log({"event": "not managed", "why": "it holds no message of the user's"})
            self.pass_on("POST", raw)
            return
        with conv.lock:
            try:
                self.serve(conv, req, raw, system, rest)
            except AgentGone as e:
                log({"event": "agent gone", "conv": conv.key, "n": conv.requests, "why": str(e)})
            except (OSError, http.client.HTTPException) as e:
                log({"event": "broken", "conv": conv.key, "n": conv.requests, "why": type(e).__name__})
                self.send_json(502, {"error": {"message": "Small Hours: the model server did not answer (%s)" % type(e).__name__}})
            except Exception as e:
                # a fault of the proxy's own: the record names it, the traceback goes to the console, and
                # the agent gets an error in the place of a dropped connection
                log({"event": "error", "conv": conv.key, "n": conv.requests, "why": "%s: %s" % (type(e).__name__, " ".join(str(e).split())[:300])})
                traceback.print_exc()
                self.send_json(500, {"error": {"message": "Small Hours: an error of its own (%s); its record has a line "
                                                          "on it" % type(e).__name__}})
            finally:
                self.quiet()
                if self.watching is not None:
                    self.watching.close()
                save(conv)

    def ask_notes(self, conv, req, system, view, level=0):
        """Asks the model for its notes: the conversation as it stands (notes_view), one more message, the
        notes tool alone, a call of it required, thinking off. A request that does not fit into the window
        (the model server turns it down for want of room, or cuts the answer off where the window ends) is
        no try: it goes again in the next smaller form, while there is one. With a level, the forms below
        it are known not to fit, and it starts with the first form that is smaller than they are.
        ((notes, next) or None, and whether it was the window that stood in the way at the end). The agent's
        own limits on an answer's length and its stop sequences stay out of it (NOT_FOR_NOTES): the notes
        may take the room the window has."""
        body = {k: v for k, v in req.items() if k not in NOT_FOR_NOTES}
        body["tools"] = [NOTES_TOOL]
        body["tool_choice"] = "required"
        body["chat_template_kwargs"] = {**(body.get("chat_template_kwargs") or {}), "enable_thinking": False}
        body["stream"] = True
        body["stream_options"] = {**(body.get("stream_options") or {}), "include_usage": True}
        if level:
            found = smaller_form(view, level - 1, notes_view(view, level - 1))
            if found is None:
                return None, True
            level, shown = found
        else:
            shown = notes_view(view, 0)
        strays = []         # calls of other tools, each with the line that it was not run
        attempt = tries = 0
        while True:
            attempt += 1
            t0 = time.time()
            body["messages"] = system + shown + [{"role": "user", "content": NOTES_ASK + (TOLD_KEPT if conv.told else "")}] + strays
            data = json.dumps(body, separators=(",", ":")).encode()
            answer = self.call(data, True, relay=False)
            got = notes_from(answer) if answer.status == 200 else None
            room = not got and (answer.finish == "length" if answer.status == 200 else no_room(answer.status, answer.kept))
            if not got and not room and answer.status == 200 and answer.calls:
                # it called something else. That call and a line that says it was not run go into the next
                # try, so that the model sees what became of it (they never reach the tool)
                calls = [{"id": "call_notes_first_%d_%d" % (attempt, i), "type": "function",
                          "function": {"name": c["name"] or "unknown", "arguments": c["arguments"] or "{}"}}
                         for i, (_, c) in enumerate(sorted(answer.calls.items()))]
                strays = strays + [{"role": "assistant", "content": None, "tool_calls": calls}] + [
                    {"role": "tool", "tool_call_id": c["id"], "content": NOTES_FIRST} for c in calls]
            log({"event": "notes", "conv": conv.key, "try": attempt, "status": answer.status, "ok": bool(got),
                 "bytes_sent": len(data), "tokens": answer.tokens(), "secs": round(time.time() - t0, 2),
                 **({"cut": level} if level else {}), **({"room": True} if room else {}),
                 **({"error": error_text(answer.kept)} if answer.kept is not None else {}),
                 **({"notes_chars": len(got[0]), "next": got[1][:400]} if got else
                    {"called": sorted(c["name"] for c in answer.calls.values()), "finish": answer.finish})})
            if got:
                return got, False
            if room:
                found = smaller_form(view, level, shown)
                if found is None:
                    return None, True
                level, shown = found
                continue
            tries += 1
            if tries >= TRIES:
                return None, False

    def clear(self, conv, rest, got, why=None):
        """Clears the memory: from here on one message stands for all of `rest`, the tool's history as this
        request brought it. With notes (got), the message that hands them over; without, one that holds
        the task and the notes of an earlier clear, if any, and says that the newest work is in the files
        alone. (what goes to the model in the place of the history)."""
        if got:
            conv.notes, conv.next = got
        conv.ids = [ident(m) for m in rest]
        conv.bones = [bone(m) for m in rest]
        conv.clears += 1
        if got:
            conv.noted = conv.clears
        conv.handoff = {"role": "user", "content": handoff_text(conv) if got else handoff_without_notes(conv)}
        conv.full = False
        conv.placed = []        # the messages sent in are in the handoff now, word for word (told_lines)
        entry = {"event": "clear", "conv": conv.key, "clear": conv.clears, "replaced": len(rest), "tokens_before": conv.tokens,
                 "handoff_chars": len(conv.handoff["content"]), "fresh_notes": bool(got)}
        entry.update({"notes": conv.notes} if got else {"why": why, "notes_from_clear": conv.noted or None})
        kept, left = told_kept(conv)
        if kept:
            entry.update({"told_handed_over": len(kept), **({"told_left_out": left} if left else {})})
        log(entry)
        if got:
            say("session %s: clear %d: %d messages (%d tokens at the last count) replaced by the task and the model's notes"
                % (conv.key, conv.clears, len(rest), conv.tokens))
        else:
            say("session %s: clear %d without fresh notes (%s): %d messages (%d tokens at the last count) replaced by the task%s"
                % (conv.key, conv.clears, why, len(rest), conv.tokens, " and the notes of clear %d" % conv.noted if conv.noted else ""))
        if self.watching is not None:
            self.watching.line("\n--- clear %d: from here on the task, %s stand for the %d messages before ---" % (
                conv.clears, "the notes and the next step" if got else "no fresh notes (%s)" % why, len(rest)) + (
                "\n[notes]\n%s\n[next]\n%s" % (conv.notes, conv.next) if got else ""))
        save(conv)              # the notes are kept at once, whatever becomes of the tool's request
        return [conv.handoff]

    def take_told(self, conv, rest, folder, record):
        """The messages put into the session's inbox since its last request go into the conversation (tell_now),
        and the record holds each word for word. Their files are removed once the session's state holds them,
        so that a message is neither lost nor put in twice."""
        got = take_messages(conv, folder)
        if not got:
            return
        new = []
        for name, text in got:
            if not text.strip():
                log({"event": "told empty", "conv": conv.key, "file": name})
                new.append((name, None))
                continue
            m = tell_now(conv, rest, text, name)
            log({"event": "told", "conv": conv.key, "n": conv.requests, "id": m["id"], "chars": len(m["text"]),
                 **({"cut_from": m["was"]} if "was" in m else {}), "text": m["text"]})
            if self.watching is not None:
                self.watching.told(m)
            new.append((name, m))
        record["told_new"] = sum(1 for _, m in new if m is not None)
        save(conv)
        for name, _ in new:
            try:
                os.remove(os.path.join(folder, "inbox", name))
            except OSError as e:
                log({"event": "told not removed", "conv": conv.key, "file": name, "why": e.strerror or type(e).__name__})

    def serve(self, conv, req, raw, system, rest):
        t0 = time.time()
        conv.requests += 1
        model = req.get("model") if isinstance(req.get("model"), str) else ""
        limit = limit_for(model)
        record = {"event": "request", "conv": conv.key, "n": conv.requests, "messages": len(rest), "bytes_in": len(raw)}
        whole, how = place(conv, rest)
        record["place"] = how
        folder = live_folder(conv)
        if folder is not None:
            self.watching = View(folder)
            self.watching.request(conv, rest)
            self.take_told(conv, rest, folder, record)
        whole, placed = told_into(conv, rest, whole)
        if placed:
            record["told_in"] = placed
        # What a tool handed back, cut to SMALL_HOURS_RESULT_CHARS each. The cut is made anew from the tool's own
        # message at every request and comes out the same, so what the model server has read stays as it
        # was. It is made before the notes are asked for: that request carries the cut results too.
        view, cuts = capped(whole, RESULT_CHARS)
        if cuts:
            record["capped"] = len(cuts)
            for c in cuts:
                name = "%s:%d" % (c["call"], c["chars"])
                if name not in conv.capped:
                    conv.capped.add(name)
                    log({"event": "cap", "conv": conv.key, **c})
        stream = bool(req.get("stream"))
        add_usage = stream and not (req.get("stream_options") or {}).get("include_usage")
        if add_usage:
            record["usage_asked_for"] = True

        def body(view):
            if not conv.ids and not add_usage and not cuts and not placed:
                return raw                      # nothing replaced, cut or put in: the tool's own bytes go on as they came
            out = dict(req)
            out["messages"] = system + view
            if add_usage:
                out["stream_options"] = {**(req.get("stream_options") or {}), "include_usage": True}
            return json.dumps(out, separators=(",", ":")).encode()

        data = body(view)
        # What this request holds, reckoned before it goes on. Where that comes to the limit, the memory is
        # full now, and the notes are asked for before the request goes on, while the window still has room
        # for them: the count of its answer would show it only at the next request, after one more step,
        # and one step can bring in more than all the room between the limit and the window.
        guess = reckon(conv, len(data) - picture_bytes(system + view))
        if guess is not None:
            record["estimate"] = guess
        if conv.full or (not conv.alone and guess is not None and limit is not None and guess >= limit):
            record["full_by"] = "count" if conv.full else "estimate"
            if self.watching is not None:
                self.watching.line("--- the memory is full (%s tokens by the %s): the notes are asked for ---" % (
                    conv.tokens if conv.full else guess, "last count" if conv.full else "estimate of this request"))
            self.wait_aloud(stream)
            got, room = self.ask_notes(conv, req, system, whole)
            if got or room:
                view = self.clear(conv, rest, got, "the request for the notes does not fit into the window, not even in its smallest form")
                data = body(view)
                record.pop("told_in", None)     # what was sent in is in the handoff now
            else:
                say("session %s: the model did not hand over its notes in %d tries; the request goes on as it came, and the "
                    "notes are asked for again at the next request" % (conv.key, TRIES))
            record["cleared"] = bool(got or room)
        # A refusal is kept back while a clear can still help: where there is more than one message to stand for.
        answer = self.call(data, stream, relay=True, hold=not conv.alone and len(view) > 1, drop_usage=add_usage)
        if answer.kept is not None:
            room = no_room(answer.status, answer.kept)
            record["refused"] = {"status": answer.status, "room": room, "bytes_sent": len(data), "error": error_text(answer.kept)}
            say("session %s: the model server refused a request (HTTP %d%s): %s" % (
                conv.key, answer.status, ", it does not fit into the window: a clear follows" if room else "", error_text(answer.kept)))
            if self.watching is not None:
                self.watching.line("[the model server turned the request down (HTTP %d%s): %s]" % (
                    answer.status, ", it does not fit into the window" if room else "", error_text(answer.kept)))
            if not room:
                self.send_kept(answer)
            else:
                # It does not fit into the window: one step took the history past it, or no notes came at a full
                # memory. The request for the notes starts one form smaller (this request did not fit as it was).
                self.wait_aloud(stream)
                got, room = self.ask_notes(conv, req, system, whole, 1)
                view = self.clear(conv, rest, got, "the tool's request does not fit into the window, and " + (
                    "the request for the notes does not fit, not even in its smallest form" if room else "the model did not hand over its notes"))
                record["cleared"] = True
                record.pop("told_in", None)
                data = body(view)
                answer = self.call(data, stream, relay=True, drop_usage=add_usage)
        if answer.dropped:
            record["usage_dropped"] = answer.dropped
        if self.keepalive is not None and self.keepalive.lines:
            record["keepalive"] = self.keepalive.lines
        if answer.error is not None:
            record["error_in_stream"] = answer.error
            if self.watching is not None:
                self.watching.line("[the answer ended with an error of the model server's: %s]" % answer.error)
        tokens = answer.tokens()
        if tokens is not None:
            conv.tokens = tokens
        elif answer.status == 200:
            conv.tokens = (len(data) + answer.bytes) // 4       # no count came with the answer: a rough one
            record["counted"] = "roughly, from the size"
        if answer.status == 200:
            # the window the model server reports for this model, once it has answered for it (check_window)
            check_window(model, self.headers.get("Authorization"))
            limit = limit_for(model)
            if answer.prompt() is not None:
                sent = len(data) - picture_bytes(system + view)
                if (not record.get("cleared") and not conv.dropping and conv.rate_tokens > 0
                        and sent - conv.rate_bytes >= GROWN_BYTES and answer.prompt() <= conv.rate_tokens):
                    # The request grew, and the model server counted no more than for the one before: the sign of a
                    # server that drops the oldest messages to fit its window (Ollama does so without an error,
                    # and its count is that of what it kept). Then the limit is never reached, and the model no
                    # longer reads the task. Said once for each session; nothing is changed.
                    conv.dropping = True
                    log({"event": "count stopped", "conv": conv.key, "bytes_before": conv.rate_bytes, "bytes": sent,
                         "prompt_before": conv.rate_tokens, "prompt": answer.prompt(), "limit": limit})
                    say("session %s: the request grew by %d bytes, and the model server counted %d tokens, no more than the %d "
                        "of the request before. It may be dropping the oldest messages to fit its context window (Ollama does "
                        "so without an error), the task first. Set the limit (SMALL_HOURS_LIMIT, --limit; %s) to about "
                        "three quarters of the window it really has." % (conv.key, sent - conv.rate_bytes, answer.prompt(),
                                                                        conv.rate_tokens, "now %d" % limit if limit is not None else "not set"))
                # the rate at which the next request of this conversation is reckoned (reckon)
                conv.rate_bytes, conv.rate_tokens = sent, answer.prompt()
                record["prompt"] = answer.prompt()
            first = conv.base is None
            if first:
                conv.base = conv.tokens
            # what this request took by itself: a long answer to a small request is no sign of a full memory
            held = answer.prompt() if answer.prompt() is not None else conv.tokens
            if not conv.alone and not ALWAYS and limit is not None and held >= limit and (first or record.get("cleared")):
                # The tool's own text and the task go on at every clear. Where they alone fill the memory, or
                # where a request is as large as the limit right after a clear, a clear frees too little and
                # the next one would follow at once, each at the price of a request for notes. Such a
                # conversation is left alone from here on: it goes on as it would without the proxy.
                conv.alone = True
                why = ("the session's first request fills the memory by itself" if first
                       else "right after a clear the memory was as full as the limit again")
                log({"event": "left alone", "conv": conv.key, "tokens": held, "limit": limit, "why": why})
                say("session %s: left alone from here on (%s: %d tokens, the limit is %d); its requests go on as they come"
                    % (conv.key, why, held, limit))
            if not conv.alone and (ALWAYS or (limit is not None and conv.tokens >= limit)):
                conv.full = True
        record.update({"replaced": len(conv.ids), "sent_messages": len(view), "bytes_sent": len(data), "status": answer.status,
                       "tokens": conv.tokens, "full": conv.full, "clears": conv.clears, "secs": round(time.time() - t0, 2)})
        log(record)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    """One thread for each connection. A restart can take the port again at once: on Linux and macOS by
    SO_REUSEADDR. On Windows that option would let a second program that sets it too take the same port
    beside this one, and the agent's requests would go to either; there the port is this process's alone
    (SO_EXCLUSIVEADDRUSE), and a restart takes it at once all the same."""
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if os.name == "nt" and exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        http.server.HTTPServer.server_bind(self)


# ---- the context window the model server reports --------------------------------------------------------
# Where model servers report the window they run a model with (not the largest it could take), in the
# order they are asked: llama.cpp's server at /props (one model to a server); Ollama at /api/ps and LM
# Studio at /api/v1/models, each only for a model that is loaded; vLLM at /v1/models. llama.cpp's server
# in router mode (several models, each started when a request names it) answers /props for itself, with
# "role": "router" and no window, and lists at /v1/models the window of each model that is loaded
# (meta.n_ctx); context_length and meta.n_ctx_train there are the most a model was trained for, which
# is not its window, and are never taken.
WINDOW_PATHS = ("/props", "/api/ps", "/api/v1/models", "/v1/models")
ROUTER = False                  # the model server is llama.cpp's server in router mode (server_window saw its /props)
MODELS_CHECKED = 64             # the most models whose window is asked (check_window); the others keep the limit
window_lock = threading.Lock()
model_limits = {}               # the limit for sessions that use each model, once its window was asked (check_window)
no_window = set()               # models with no limit at all, whose window the server did not report: asked again (check_window)


def upstream_json(path, auth=None):
    """The model server's answer to GET PATH, as JSON; None where it is no 200, or no JSON. OSError where
    the model server does not answer at all. One of Small Hours' own requests (with the request for the
    notes): it names itself as the User-Agent, which no request of the agent's carries on, and it carries
    the agent's key for the model server (AUTH, its Authorization header) where there is one."""
    conn = http.client.HTTPConnection(UP_HOST, UP_PORT, timeout=10)
    headers = {"User-Agent": "small-hours/" + __version__, "Accept": "application/json"}
    if auth:
        headers["Authorization"] = auth
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        status, body = resp.status, resp.read(4 * 1024 * 1024)
    except http.client.HTTPException:
        return None
    finally:
        conn.close()
    if status != 200:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        return None


def listed(obj, key):
    """The objects listed under KEY of a JSON object; none where there is no such list."""
    value = obj.get(key) if isinstance(obj, dict) else None
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def windows_in(path, body):
    """The windows that a model server's answer to GET PATH reports, as a list of (names, window): the
    names of the model the window is for, or None for whichever model the server has."""
    count, found = Answer.count, []
    if path == "/props":
        settings = body.get("default_generation_settings") if isinstance(body, dict) else None
        window = count(settings.get("n_ctx")) if isinstance(settings, dict) else None
        if window:
            found.append((None, window))
    elif path == "/api/ps":
        for m in listed(body, "models"):
            if count(m.get("context_length")):
                found.append(({n for n in (m.get("name"), m.get("model")) if isinstance(n, str)}, m["context_length"]))
    elif path == "/api/v1/models":
        for m in listed(body, "models"):
            for instance in listed(m, "loaded_instances"):
                config = instance.get("config")
                window = count(config.get("context_length")) if isinstance(config, dict) else None
                if window:
                    found.append(({n for n in (instance.get("id"), m.get("key")) if isinstance(n, str)}, window))
    else:
        for m in listed(body, "data"):
            aliases = m.get("aliases") if isinstance(m.get("aliases"), list) else []
            names = {n for n in [m.get("id")] + aliases if isinstance(n, str)}
            meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
            if count(m.get("max_model_len")):
                found.append((names, m["max_model_len"]))
            elif count(meta.get("n_ctx")):
                # llama.cpp's server in router mode, for a model that is loaded: the window it runs with
                found.append((names, meta["n_ctx"]))
    return found


def same_model(a, b):
    """Whether two names name the same model: the same name, or one with Ollama's tag :latest and one without."""
    def plain(name):
        return name[:-len(":latest")] if name.endswith(":latest") else name
    return plain(a) == plain(b)


def server_window(model="", auth=None):
    """The context window, in tokens, that the model server reports for MODEL (the "model" of the agent's
    requests; empty: any model it has), asked at each path of WINDOW_PATHS in turn until one reports a
    window: (window, the path) or (None, why not). For a model by name, only a window reported for that
    name or for whichever model the server has counts; without a name, the smallest one reported. AUTH:
    the agent's key for the model server, where it sends one. Where /props says that the server is
    llama.cpp's in router mode, ROUTER is set, and of the other paths only /v1/models is asked."""
    global ROUTER
    router = False
    for path in WINDOW_PATHS:
        if router and path != "/v1/models":
            continue
        try:
            body = upstream_json(path, auth)
        except OSError as e:
            return None, "it does not answer: %s" % (e.strerror or type(e).__name__)
        if path == "/props" and isinstance(body, dict) and body.get("role") == "router":
            router = ROUTER = True
        found = windows_in(path, body)
        if found and model:
            found = [(names, window) for names, window in found if names is None or any(same_model(model, n) for n in names)]
            if not found:
                return None, "it reports none for %s at %s" % (model, path)
        if found:
            return min(window for names, window in found), path
    if router:
        return None, "it is llama.cpp's server in router mode, and /v1/models reports no window (only a loaded model's)"
    return None, "asked at %s" % ", ".join(WINDOW_PATHS)


def limit_for(model):
    """The limit for sessions whose requests name MODEL: as check_window set it, else SMALL_HOURS_LIMIT's.
    None where neither is known yet: in front of llama.cpp's router with no SMALL_HOURS_LIMIT, until the
    model has answered once (main). Then nothing is cleared by the count; a request that does not fit into
    the window is turned down by the server, and that brings a clear all the same (Handler.serve)."""
    return model_limits.get(model, LIMIT)


def check_window(model, auth=None):
    """Once for each model the agent's requests name, after the model server's first answer to one of
    them (Ollama and LM Studio report the window of a model only while it is loaded): the window the
    model server reports for that model, and from it the limit for the sessions that use it. Where
    SMALL_HOURS_LIMIT is not set, that limit is three quarters of the window. Where it is set, it
    stays, unless it is not below the window: then it is lowered to three quarters of it. A limit at or
    above the window is never reached where a server drops the oldest messages to make a request fit
    (Ollama does so without an error), and the memory would never be cleared. Each check is a line of
    the record, and a limit that changes a line on the console too. Where there is no limit at all for
    the model (llama.cpp's router, SMALL_HOURS_LIMIT not set) and the server reports no window for it,
    it is asked again after the model's next answer; the record and the console say so once. AUTH: the
    agent's key for the model server, where it sends one (upstream_json)."""
    with window_lock:
        if model in model_limits or (model not in no_window and len(model_limits) + len(no_window) >= MODELS_CHECKED):
            return
        window, at = server_window(model, auth)
        limit = LIMIT
        if window is not None and (not LIMIT_GIVEN or LIMIT >= window):
            limit = max(1, window * 3 // 4)
        if limit is None:
            if model in no_window:
                return
            no_window.add(model)
        else:
            no_window.discard(model)
            model_limits[model] = limit
    entry = {"event": "window", "model": model[:200], "window": window, "limit": limit}
    entry.update({"at": at} if window is not None else {"why": at})
    if limit is None:
        say("the model server reports no window for %s (%s): its sessions' memory is cleared only where the model server "
            "turns a request down for want of room. Set SMALL_HOURS_LIMIT (--limit) to about three quarters of the window "
            "the model runs with." % (model or "the model", at))
    elif LIMIT is None:
        say("the limit for %s is %d tokens: three quarters of the window of %d tokens that the model server reports at %s"
            % (model or "the model", limit, window, at))
    elif limit != LIMIT:
        entry["was"] = LIMIT
        say("the limit for %s is %d tokens: three quarters of the window of %d tokens that the model server reports at %s "
            "(it was %s%s)" % (model or "the model", limit, window, at, LIMIT, ", not below that window" if LIMIT_GIVEN else ""))
    log(entry)


class HelpFormat(argparse.RawDescriptionHelpFormatter):
    """--help as argparse lays it out, except that a line is never broken at a hyphen: a name such as
    X-Small-Hours-Session or small-hours.jsonl stays whole."""

    def _split_lines(self, text, width):
        return textwrap.wrap(" ".join(text.split()), width, break_on_hyphens=False)


# ---- small-hours sessions, small-hours watch, small-hours tell -------------------------------------------
def ago(seconds):
    """A span of time in a few words: 40 s, 12 min, 3 h 5 min, 2 days."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "%d s" % seconds
    if seconds < 3600:
        return "%d min" % (seconds // 60)
    if seconds < 86400:
        return "%d h %d min" % (seconds // 3600, seconds % 3600 // 60)
    return "%d days" % (seconds // 86400)


def live_sessions(live):
    """The sessions that have a folder in `live`, the one used last first: [(key, when its view was last
    written, how many messages wait in its inbox, its task's first line)]."""
    out = []
    try:
        names = os.listdir(live)
    except OSError:
        return out
    for name in names:
        folder = os.path.join(live, name)
        if not (STATE_NAME.fullmatch(name) and os.path.isdir(folder)):
            continue
        view = os.path.join(folder, "view.txt")
        try:
            when = os.path.getmtime(view if os.path.exists(view) else folder)
        except OSError:
            continue
        try:
            waiting = sum(1 for n in os.listdir(os.path.join(folder, "inbox")) if n.endswith(".txt"))
        except OSError:
            waiting = 0
        task = ""
        try:
            with open(view, "rb") as f:
                head = f.read(16384).decode("utf-8", "replace").split("\n")
            if "[task]" in head:
                task = next((l.strip() for l in head[head.index("[task]") + 1:] if l.strip()), "")
        except OSError:
            pass
        out.append((name, when, waiting, task))
    return sorted(out, key=lambda s: s[1], reverse=True)


def tell_file(live, key, text):
    """Puts a message into the inbox of the session `key`: written under another name, then given its own,
    so that Small Hours never reads half of it. Run as root, the file is given to the user the inbox belongs
    to, so that a Small Hours that runs as another user can read and remove it. (the file's name)"""
    inbox = os.path.join(live, key, "inbox")
    name = "%.6f-%d-%s.txt" % (time.time(), os.getpid(), os.urandom(3).hex())     # the names sort by time
    part = os.path.join(inbox, name[:-len(".txt")] + ".part")
    data = text.encode("utf-8")
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        while data:
            data = data[os.write(fd, data):]
    finally:
        os.close(fd)
    if getattr(os, "geteuid", lambda: None)() == 0:
        st = os.stat(inbox)
        os.chown(part, st.st_uid, st.st_gid)
    os.replace(part, os.path.join(inbox, name))
    return name


def emit(text):
    """Text of a view to the console, made harmless once more (a view is written so; this holds for one that
    was changed by someone else too), in UTF-8."""
    data = harmless(text).encode("utf-8", "replace")
    out = getattr(sys.stdout, "buffer", None)
    if out is not None:
        out.write(data)
        out.flush()
    else:
        sys.stdout.write(data.decode("utf-8", "replace"))
        sys.stdout.flush()


def live_main(argv):
    """small-hours sessions, small-hours watch, small-hours tell. (the exit code)"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")       # a task's words in any script, on any console
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(
        prog="small-hours", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Follow a session of Small Hours as it goes, and send it a message. Each works on the folder\n"
                    "SMALL_HOURS_LIVE (where it is not set: small-hours-live beside the record SMALL_HOURS_LOG),\n"
                    "as the environment gives them: give it the same variables as the Small Hours that serves the\n"
                    "session. Where that one was given --live or --log, give the folder with --live.")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    listing = commands.add_parser("sessions", help="the sessions that have a view, the one used last first")
    watching = commands.add_parser("watch", help="a session's view, as it grows (Ctrl-C ends it)",
                                   description="Prints the end of a session's view, then what is written to it, as it "
                                               "comes. Ctrl-C ends it; the session goes on.")
    telling = commands.add_parser("tell", help="a message into a session's inbox",
                                  description="Puts a message into a session's inbox. It goes into the session's next "
                                              "request, after what the tools hand back, as a message of the user's; it "
                                              "stays there, and every clear hands it over, word for word.")
    for p in (listing, watching, telling):
        p.add_argument("--live", help="the folder of the sessions' views and inboxes [SMALL_HOURS_LIVE]")
    for p in (watching, telling):
        p.add_argument("-s", "--session", help="the session's key, or its beginning [the session used last]")
    watching.add_argument("--chars", type=int, default=4000, help="how much of the view's end to print first; 0 for all of it [4000]")
    watching.add_argument("--no-follow", action="store_true", help="print the end of the view and end")
    telling.add_argument("message", nargs="+", help="the message (its words); - alone reads it from the standard input")
    args = parser.parse_args(argv)
    live = args.live or LIVE
    if live is None:
        print("Small Hours: SMALL_HOURS_LIVE is off, so no session has a view or an inbox.", file=sys.stderr)
        return 2
    found = live_sessions(live)
    if args.command == "sessions":
        if not found:
            print("No session has a view in %s yet." % live)
            return 0
        print("%-18s %-12s %-8s %s" % ("SESSION", "LAST USED", "WAITING", "TASK"))
        for key, when, waiting, task in found:
            print("%-18s %-12s %-8d %s" % (key, ago(time.time() - when) + " ago", waiting, harmless(task[:90])))
        return 0
    if args.session:
        hits = [s for s in found if s[0] == args.session] or [s for s in found if s[0].startswith(args.session)]
        if len(hits) != 1:
            print("Small Hours: %s in %s." % ("no session is named %r" % args.session if not hits else
                                              "%r names more than one session" % args.session, live), file=sys.stderr)
            return 1
        key, when, waiting, task = hits[0]
    elif found:
        key, when, waiting, task = found[0]
    else:
        print("Small Hours: no session has a view in %s yet. A session gets one with its first request." % live, file=sys.stderr)
        return 1
    if args.command == "tell":
        text = sys.stdin.read() if args.message == ["-"] else " ".join(args.message)
        if not text.strip():
            print("Small Hours: the message is empty.", file=sys.stderr)
            return 2
        if len(text.strip()) > TELL_MOST:
            print("Small Hours: the message has %d characters, and %d go in at most. Put a longer text into a file and "
                  "name the file in the message." % (len(text.strip()), TELL_MOST), file=sys.stderr)
            return 2
        try:
            tell_file(live, key, text.strip())
        except OSError as e:
            print("Small Hours: the message cannot be put into the inbox of session %s in %s (%s)." % (key, live, e.strerror or e),
                  file=sys.stderr)
            return 1
        print("The message is in the inbox of session %s (its task begins: %s)." % (key, harmless(task[:80]) or "?"))
        print("It goes into the session's next request, after what the tools hand back; small-hours watch shows it there.")
        if time.time() - when > 600:
            print("The session's last request came %s ago: a session that has ended takes in no more messages." % ago(time.time() - when))
        return 0
    path = os.path.join(live, key, "view.txt")
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    start = max(0, size - args.chars) if args.chars > 0 else 0
    pos = start
    text = codecs.getincrementaldecoder("utf-8")(errors="replace")     # a character may come in two reads
    if size:
        with open(path, "rb") as f:
            f.seek(start)
            data = f.read(size - start)
        pos = start + len(data)
        if start:
            data = data[data.find(b"\n") + 1:]          # from the start of a line
        emit(text.decode(data))
    if args.no_follow:
        return 0
    try:
        while True:
            time.sleep(0.5)
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            if size < pos:
                pos = 0             # the view was made anew
                text.reset()
            if size > pos:
                with open(path, "rb") as f:
                    f.seek(pos)
                    data = f.read(size - pos)
                pos += len(data)
                emit(text.decode(data))
    except KeyboardInterrupt:
        return 0


def main():
    """The command small-hours, and python3 small_hours.py: reads the settings, checks them, and serves
    until it is stopped; or, with sessions, watch or tell first, does that (live_main)."""
    global LIMIT                # where it is not set, it is taken from the model server's window here
    if len(sys.argv) > 1 and sys.argv[1] in LIVE_COMMANDS:
        sys.exit(live_main(sys.argv[1:]))
    parser = argparse.ArgumentParser(
        formatter_class=HelpFormat,
        description="Small Hours %s: a proxy between an agent tool and an OpenAI-compatible model server\n"
                    "that keeps one agent job going past the model's context window.\n"
                    "To follow a session and send it a message: small-hours sessions, small-hours watch,\n"
                    "small-hours tell MESSAGE (each answers --help)." % __version__,
        epilog=SETTINGS_HELP)
    parser.add_argument("--version", action="version", version="small-hours " + __version__)
    for option, name, takes, what in OPTIONS:
        parser.add_argument(option, dest=name, metavar=takes, help="%s: %s" % (name, what.replace("%", "%%")))
    args = parser.parse_args()
    GIVEN.update({name: getattr(args, name) for _, name, _, _ in OPTIONS if getattr(args, name) is not None})
    if GIVEN:
        read_settings()
    if SETTING_ERRORS:
        for line in SETTING_ERRORS:
            print("Small Hours: " + line, file=sys.stderr)
        sys.exit(2)
    limit_from, window, window_at = given_as("SMALL_HOURS_LIMIT"), None, None
    if LIMIT is None:
        window, window_at = server_window()
        if window is not None:
            LIMIT = window * 3 // 4
            limit_from = "three quarters of the window of %d tokens that the model server reports at %s" % (window, window_at)
        elif ROUTER:
            # llama.cpp's router with no model loaded: it starts a model when a request names one, and reports
            # that model's window from then on. So each model's limit is taken once it has answered
            # (check_window), and until then nothing is cleared by the count (limit_for).
            limit_from = ("three quarters of each model's window, which llama.cpp's router reports once the model is loaded: "
                          "asked after the model's first answer")
        else:
            print("Small Hours: SMALL_HOURS_LIMIT is not set, and the model server at %s:%d did not report its context window (%s)."
                  % (UP_HOST, UP_PORT, window_at), file=sys.stderr)
            print("Ollama and LM Studio report it only for a model that is loaded: load the model first, or set SMALL_HOURS_LIMIT", file=sys.stderr)
            print("(--limit) to the count of tokens from which the window counts as full: about three quarters of the window your", file=sys.stderr)
            print("model server really has. Where the server does not report its window, a limit above it means that the memory", file=sys.stderr)
            print("is never cleared.", file=sys.stderr)
            sys.exit(2)
    try:
        if not LOG_GIVEN:
            os.makedirs(os.path.dirname(LOG), mode=0o700, exist_ok=True)     # the folder is the user's alone
        # that the record can be written, before anything else is made (the state's folder lies beside it)
        os.close(os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600))
    except OSError as e:
        print("Small Hours: the record cannot be written at %s (%s). Set SMALL_HOURS_LOG (--log) to a file it can write." % (LOG, e.strerror or e), file=sys.stderr)
        sys.exit(2)
    if STATE is not None:
        try:
            os.makedirs(STATE, mode=0o700, exist_ok=True)         # the folder is the user's alone
            probe = os.path.join(STATE, "probe.%d.part" % os.getpid())
            os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
            os.remove(probe)
        except OSError as e:
            print("Small Hours: the sessions' state cannot be kept in %s (%s). Set SMALL_HOURS_STATE (--state) to a folder it can write, "
                  "or to off." % (STATE, e.strerror or e), file=sys.stderr)
            sys.exit(2)
        try:
            lock_state()            # held until the process ends
        except OSError:
            print("Small Hours: another Small Hours keeps its sessions in %s. Give each one its own SMALL_HOURS_LOG (--log; its "
                  "sessions are kept beside its record), or its own SMALL_HOURS_STATE (--state)." % STATE, file=sys.stderr)
            sys.exit(2)
    if LIVE is not None:
        try:
            os.makedirs(LIVE, mode=0o700, exist_ok=True)          # the folder is the user's alone
            probe = os.path.join(LIVE, "probe.%d.part" % os.getpid())
            os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
            os.remove(probe)
        except OSError as e:
            print("Small Hours: the sessions' views and inboxes cannot be kept in %s (%s). Set SMALL_HOURS_LIVE (--live) to a "
                  "folder it can write, or to off." % (LIVE, e.strerror or e), file=sys.stderr)
            sys.exit(2)
    try:
        server = Server((ADDR, PORT), Handler)
    except OSError as e:
        print("Small Hours: it cannot listen on %s:%d (%s). Another program may have the port: set SMALL_HOURS_PORT (--port) to a free one."
              % (ADDR, PORT, e.strerror or e), file=sys.stderr)
        sys.exit(2)
    try:
        log({"event": "start", "version": __version__, "addr": ADDR, "port": PORT, "upstream": "%s:%d" % (UP_HOST, UP_PORT), "limit": LIMIT,
             "limit_from": limit_from, "tries": TRIES, "always": ALWAYS, "result_chars": RESULT_CHARS, "session_header": SESSION_HEADER,
             "pass": pass_shown(PASS), "state": STATE or "off", "live": LIVE or "off", "keepalive": KEEPALIVE, "timeout": TIMEOUT,
             **({"window": window, "window_at": window_at} if window is not None else {})})
    except OSError as e:
        print("Small Hours: the record cannot be written at %s (%s). Set SMALL_HOURS_LOG (--log) to a file it can write." % (LOG, e.strerror or e), file=sys.stderr)
        sys.exit(2)
    kept = "sessions not kept (SMALL_HOURS_STATE is off)"
    if STATE is not None:
        try:
            restored, deleted = load_state()
        except OSError as e:
            print("Small Hours: the sessions' state cannot be read from %s (%s). Set SMALL_HOURS_STATE (--state) to a folder it can read "
                  "and write, or to off." % (STATE, e.strerror or e), file=sys.stderr)
            sys.exit(2)
        log({"event": "state", "folder": STATE, "restored": restored, "deleted": deleted})
        kept = "sessions kept in %s (%d restored)" % (STATE, restored)
    shown = "no views and no inboxes (SMALL_HOURS_LIVE is off)"
    if LIVE is not None:
        log({"event": "live", "folder": LIVE, "deleted": clean_live()})
        shown = "views and inboxes in %s" % LIVE
    print("Small Hours %s on %s:%d, model server %s:%d, full from %s (%s), a tool's result cut to %d characters, "
          "passed on besides chat completions: %s, record %s, %s, %s"
          % (__version__, ADDR, PORT, UP_HOST, UP_PORT, "%d tokens" % LIMIT if LIMIT is not None else "a limit for each model",
             limit_from, RESULT_CHARS, pass_shown(PASS), LOG, kept, shown), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
