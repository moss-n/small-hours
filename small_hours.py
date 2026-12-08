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
"""Small Hours: hours-long agent jobs on a small local model.

A proxy between an agent tool and a model server that keeps one agent job going past the model's
window.

The agent tool (Pi, OpenCode, anything that speaks the chat-completions protocol) is pointed at
this server and takes it for the model server. Every request goes on to the real one and the
answer comes back as it is. The proxy reads how many tokens each answer reports, and before a
request goes on it reckons from the request's size how many tokens it holds. When that reckoning
comes to the limit, or the count of the last answer passed it, the proxy first asks the model for
its notes itself, before the request goes on (one tool on offer, a call of it required, thinking
off), keeps them, and from then on sends, in the place of everything up to that point, one
message: the task as the session's first message gave it, the notes, and the next action they
name. The tool sees none of it. It goes on sending its whole history, and the proxy finds in
every request the place up to which it has replaced it.

It also cuts what a tool hands back, in a form that needs to know nothing of the tool. It keeps
no notes file (the notes live in its memory and in its record), no list of what was read, and no
guard against a session that goes round.

What code holds to here, every time:
  - a request counts as a full memory before it goes on where what it holds, reckoned in tokens
    from its size in bytes at the rate that the model server's count gave for the last request of
    the same conversation, comes to the limit (pictures are left out of the size: a picture costs
    a count of tokens of its own, whatever its bytes); so does every request after an answer whose
    count passed the limit. A reckoning is no count: where it comes out low, the count of the
    answer finds the full memory, and the next request asks for the notes. A conversation's first
    request is not reckoned: no count has come for it yet;
  - at a full memory the tool's request does not go on before the model has been asked for its
    notes (the request for them is the proxy's own, with the notes tool as the only tool and a
    call of it required), up to SMALL_HOURS_TRIES times. Whether the answer IS that call is the
    model server's part: llama.cpp's server holds the model to it; Ollama, as tried in version
    0.40, passes the request on and holds the model to nothing. Where the model does not hand its
    notes over, the tool's request goes on uncleared, the record says so, and the next request asks
    again;
  - a request for the notes that does not fit into the window (the model server turns it down for
    want of room, or cuts the answer off where the window ends) is not a try: it goes again
    smaller, at most twice. First with every result of a tool cut to 2,000 characters; then with
    the session's first message, a line that says how many messages are left out, and the model's
    last three answers with what came after each, their results cut to 600 characters. Where even
    that does not fit, the memory is cleared without fresh notes: the message in the place of the
    history holds the task and the notes of an earlier clear, if there are any, and says that the
    newest work is in the files alone. The record says so;
  - a request of the tool's that the model server turns down for want of room does not go back to
    the tool while a clear can still help (there is more than one message to stand for): the notes
    are asked for in the smaller forms above, the memory is cleared, with fresh notes or without
    them, and the request goes on again in its cleared form; what comes then goes to the tool as it
    comes. Any other refusal goes to the tool as the model server sent it;
  - no result of a tool goes on to the model longer than SMALL_HOURS_RESULT_CHARS characters: a
    longer one is cut, the same way at every request (so the model server reads nothing anew for
    it), to its beginning and its end, with a line in between that says how much was left out and
    a last line that says how to ask for the part that is needed. The tool keeps the whole result
    in its own history; the request for the notes carries the cut one too;
  - what is sent on after a clear is the tool's system text, one message of the proxy's, and
    the tool's own messages from the place of the clear on, in their order and unchanged but for
    that cut;
  - where the tool has only changed the content of messages that were replaced (it empties old
    results or drops old thinking, as OpenCode does to a long history), the place stays and
    nothing is sent again; where the history itself is another from some message on (the tool
    took messages back, or put others in their place), the place moves back to where the two part
    (never into the middle of a call and its result); the record says which;
  - a conversation that a clear cannot help (its first request fills the memory by itself, or it
    is as full as the limit right after a clear) is left alone from then on, and the record says so;
  - sessions are told apart by the text of their first message from the user, by a header that
    names the session where the tool sends one (SMALL_HOURS_SESSION_HEADER), and, among sessions
    that began with the same words, by the history each sent last: a request goes to the
    conversation whose history it goes on from, and one that goes on from none is a session of its
    own, while the others keep their notes and their place;
  - a request other than a chat completion goes on to the model server only where SMALL_HOURS_PASS
    lists its method and its path, the path compared whole and without its query (by default the
    model list, and llama.cpp's /props and /health, each with GET); any other is answered with 404
    and a message that names the setting, and the record says so;
  - the record goes where SMALL_HOURS_LOG says, by default into a folder of the user's own outside
    any project, and a record file the proxy makes is readable by its owner only (where the system
    has such rights).
What stays the model's: what it writes into the notes.

Standard library only. It listens on loopback unless told otherwise, and talks to one address.

    python3 small_hours.py               (--version: the version; --help: the settings in short)

Settings, from the environment:
  SMALL_HOURS_UPSTREAM (127.0.0.1:8099)
      host:port of the model server, plain HTTP
  SMALL_HOURS_LIMIT
      tokens (prompt + answer, as the model server reports them; for a request that has not gone
      on yet, as reckoned from its size) from which the memory counts as full: about three quarters
      of the window the model server really has. Not set: the proxy asks the model server for its
      window once, at the start (llama.cpp's server says it at /props), and takes three quarters
      of it; where the server does not say, the proxy does not start. There is no built-in number:
      a limit above the real window means that the memory is never cleared, and nothing says so.
  SMALL_HOURS_ADDR (127.0.0.1), SMALL_HOURS_PORT (8098)
      where the proxy listens
  SMALL_HOURS_PASS (GET /v1/models, GET /models, GET /props, GET /health)
      the requests other than chat completions that go on to the model server, untouched: entries
      split by commas, each a path with GET or POST before it (GET where none is given); * alone
      for every GET and POST request; empty for none
  SMALL_HOURS_LOG
      the record: a line of JSON per request, request for notes, clear. It holds the model's notes
      word for word, and with them whatever the model took from what it read. Not set:
      small-hours.jsonl in the folder small-hours of $XDG_STATE_HOME (~/.local/state), on Windows
      of %LOCALAPPDATA%
  SMALL_HOURS_SESSION_HEADER (X-Small-Hours-Session)
      the header that names a session, where the tool can be set to send one: requests with
      different values never share a memory, whatever their first message (empty: no header is read)
  SMALL_HOURS_TRIES (3)
      how often the model may answer the request for its notes without them before the proxy goes
      on uncleared (a request that does not fit is no try: see above)
  SMALL_HOURS_RESULT_CHARS (12000)
      the most characters of one result of a tool that go on to the model (0: no cap). 12,000
      characters are about 3,500 tokens
  SMALL_HOURS_TIMEOUT (1800)
      seconds to wait for the model server
  SMALL_HOURS_ALWAYS (0)
      1: a clear at every request, whatever the count (for tests of the place only)
"""
import argparse
import hashlib
import http.client
import http.server
import json
import os
import re
import socketserver
import sys
import threading
import time

__version__ = "0.1.0"

ADDR = os.environ.get("SMALL_HOURS_ADDR", "127.0.0.1")
PORT = int(os.environ.get("SMALL_HOURS_PORT", "8098"))
UP_HOST, _, _up_port = os.environ.get("SMALL_HOURS_UPSTREAM", "127.0.0.1:8099").rpartition(":")
UP_PORT = int(_up_port)
_limit = os.environ.get("SMALL_HOURS_LIMIT", "").strip()
LIMIT = int(_limit) if _limit else None    # None: taken from the model server's window at the start (server_window)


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


LOG_GIVEN = bool(os.environ.get("SMALL_HOURS_LOG"))
LOG = os.environ.get("SMALL_HOURS_LOG") or default_record()
SESSION_HEADER = os.environ.get("SMALL_HOURS_SESSION_HEADER", "X-Small-Hours-Session").strip()
TRIES = max(1, int(os.environ.get("SMALL_HOURS_TRIES", "3")))
TIMEOUT = int(os.environ.get("SMALL_HOURS_TIMEOUT", "1800"))
ALWAYS = os.environ.get("SMALL_HOURS_ALWAYS", "0") == "1"
RESULT_CHARS = max(0, int(os.environ.get("SMALL_HOURS_RESULT_CHARS", "12000")))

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


try:
    PASS, PASS_ERROR = pass_list(os.environ.get("SMALL_HOURS_PASS", DEFAULT_PASS)), None
except ValueError as e:
    PASS, PASS_ERROR = frozenset(), str(e)


def passes(method, path):
    """Whether a request other than a chat completion goes on to the model server."""
    return PASS is None or (method, path_only(path)) in PASS


MAX_BODY = 256 * 1024 * 1024            # a tool's whole history comes with every request
KEEP_SAME = 16                          # the most conversations kept that began with the same first message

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
# context length"); and HTTP 413.
ROOM = re.compile(r"exceed_context_size|exceeds the available context size|context size has been exceeded|"
                  r"context_length_exceeded|maximum context length", re.I)
KEPT_MOST = 1024 * 1024                 # the most of a refusal that is kept back (an error, not an answer)

log_lock = threading.Lock()
table_lock = threading.Lock()
table = {}          # the conversations, by a name of their first message (and of the session's header)
made = {}           # how many conversations were made under each such name: the second is <name>-2, and so on
clock = [0]         # counts the requests, so that the one used longest ago can go


def log(obj):
    """One line of the record. A record file the proxy makes is readable by its owner only (mode
    0600, where the system has such rights): it holds the model's notes word for word."""
    line = (json.dumps({"t": time.strftime("%H:%M:%S"), **obj}) + "\n").encode("utf-8")
    with log_lock:
        fd = os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        try:
            while line:
                line = line[os.write(fd, line):]
        finally:
            os.close(fd)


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

    def __init__(self, key, task):
        self.key = key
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

    def forget(self):
        self.ids, self.bones, self.handoff, self.notes, self.next, self.noted, self.full = [], [], None, "", "", 0, False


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
            best = Conversation(key if made[key] == 1 else "%s-%d" % (key, made[key]), task)
            same.append(best)
        clock[0] += 1
        best.seen, best.used = now, clock[0]
        if len(same) > KEEP_SAME:
            same.remove(min(same, key=lambda c: c.used))      # never this one: it was used last
        return best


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
    return "\n".join(lines)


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
    return "\n".join(lines)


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
        self.done = False
        self.bytes = 0
        self.status = None
        self.kept = None            # a refusal kept back whole, not handed to the tool (Handler.call)
        self.kept_type = None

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
        if not isinstance(obj, dict):
            return
        if isinstance(obj.get("usage"), dict):
            self.usage = obj["usage"]
        for choice in obj.get("choices") or []:
            part = choice.get("delta") or choice.get("message") or {}
            for call in part.get("tool_calls") or []:
                slot = self.calls.setdefault(call.get("index", 0), {"name": "", "arguments": ""})
                fn = call.get("function") or {}
                if isinstance(fn.get("name"), str) and fn["name"]:
                    slot["name"] = fn["name"]
                if isinstance(fn.get("arguments"), str):
                    slot["arguments"] += fn["arguments"]
            if choice.get("finish_reason"):
                self.finish = choice["finish_reason"]

    def tokens(self):
        u = self.usage or {}
        if isinstance(u.get("prompt_tokens"), int):
            return u["prompt_tokens"] + int(u.get("completion_tokens") or 0)
        return None

    def prompt(self):
        """What the request alone took, without the answer to it; None where no count came."""
        u = self.usage or {}
        return u["prompt_tokens"] if isinstance(u.get("prompt_tokens"), int) else None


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


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "small-hours/" + __version__

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def read_body(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            data = b""
            while True:
                size = int(self.rfile.readline(64).split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline(1024).strip():
                        pass
                    return data
                if size < 0 or len(data) + size > MAX_BODY:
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

    def call(self, data, stream, relay, hold=False):
        """Sends one request to the model server and reads the answer; with relay, hands it to the tool as
        it comes. A refusal (any status but 200) is kept back whole in answer.kept instead where the
        answer is not relayed, or where hold says so: then the caller decides what becomes of it."""
        answer = Answer()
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
            if relay:
                self.send_response(resp.status)
                self.send_header("Content-Type", resp.getheader("Content-Type") or "application/json")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                if relay:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                answer.feed(chunk, stream)
            answer.end(stream)
            return answer
        finally:
            conn.close()

    def send_kept(self, answer):
        """Hands the tool a refusal that was kept back, as the model server sent it."""
        self.send_response(answer.status)
        self.send_header("Content-Type", answer.kept_type or "application/json")
        self.send_header("Content-Length", str(len(answer.kept)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(answer.kept)
        self.close_connection = True

    def pass_on(self, method, raw):
        """A request that is no chat request, where SMALL_HOURS_PASS lets it through; and a request to
        the chat path that is not a chat request (the model server says what is wrong with it): to the
        model server and back, untouched."""
        conn = http.client.HTTPConnection(UP_HOST, UP_PORT, timeout=TIMEOUT)
        try:
            headers = {k: v for k, v in self.headers.items() if k.lower() in ("content-type", "accept", "authorization")}
            if raw is not None:
                headers["Content-Length"] = str(len(raw))
            conn.request(method, self.path, body=raw, headers=headers)
            resp = conn.getresponse()
            body = resp.read()
            self.send_response(resp.status)
            self.send_header("Content-Type", resp.getheader("Content-Type") or "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True
        except (OSError, http.client.HTTPException) as e:
            self.send_json(502, {"error": {"message": "Small Hours: the model server did not answer (%s)" % type(e).__name__}})
        finally:
            conn.close()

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
        if passes("GET", self.path):
            self.pass_on("GET", None)
        else:
            self.not_passed_on("GET")

    def do_POST(self):
        try:
            raw = self.read_body()
        except Refuse as e:
            self.send_json(e.code, {"error": {"message": "Small Hours: " + e.message}})
            return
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
        if not isinstance(req, dict) or not isinstance(req.get("messages"), list):
            self.pass_on("POST", raw)           # not the proxy's to judge: the model server says what is wrong with it
            return
        system, rest = split(req["messages"])
        conv = conversation_for(rest, (self.headers.get(SESSION_HEADER) or "").strip() if SESSION_HEADER else "")
        if conv is None:
            self.pass_on("POST", raw)
            return
        with conv.lock:
            try:
                self.serve(conv, req, raw, system, rest)
            except (OSError, http.client.HTTPException) as e:
                log({"event": "broken", "conv": conv.key, "why": type(e).__name__})
                try:
                    self.send_json(502, {"error": {"message": "Small Hours: the model server did not answer (%s)" % type(e).__name__}})
                except OSError:
                    pass

    def ask_notes(self, conv, req, system, view, level=0):
        """Asks the model for its notes: the conversation as it stands (notes_view), one more message, the
        notes tool alone, a call of it required, thinking off. A request that does not fit into the window
        (the model server turns it down for want of room, or cuts the answer off where the window ends) is
        no try: it goes again in the next smaller form, while there is one. With a level, the forms below
        it are known not to fit, and it starts with the first form that is smaller than they are.
        ((notes, next) or None, and whether it was the window that stood in the way at the end)."""
        body = dict(req)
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
            body["messages"] = system + shown + [{"role": "user", "content": NOTES_ASK}] + strays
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
        entry = {"event": "clear", "conv": conv.key, "clear": conv.clears, "replaced": len(rest), "tokens_before": conv.tokens,
                 "handoff_chars": len(conv.handoff["content"]), "fresh_notes": bool(got)}
        entry.update({"notes": conv.notes} if got else {"why": why, "notes_from_clear": conv.noted or None})
        log(entry)
        return [conv.handoff]

    def serve(self, conv, req, raw, system, rest):
        t0 = time.time()
        conv.requests += 1
        record = {"event": "request", "conv": conv.key, "n": conv.requests, "messages": len(rest), "bytes_in": len(raw)}
        whole, how = place(conv, rest)
        record["place"] = how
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
            if not conv.ids and not add_usage and not cuts:
                return raw                      # nothing replaced and nothing cut: the tool's own bytes go on as they came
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
        if conv.full or (not conv.alone and guess is not None and guess >= LIMIT):
            record["full_by"] = "count" if conv.full else "estimate"
            got, room = self.ask_notes(conv, req, system, whole)
            if got or room:
                view = self.clear(conv, rest, got, "the request for the notes does not fit into the window, not even in its smallest form")
                data = body(view)
            record["cleared"] = bool(got or room)
        # A refusal is kept back while a clear can still help: where there is more than one message to stand for.
        answer = self.call(data, stream, relay=True, hold=not conv.alone and len(view) > 1)
        if answer.kept is not None:
            room = no_room(answer.status, answer.kept)
            record["refused"] = {"status": answer.status, "room": room, "bytes_sent": len(data), "error": error_text(answer.kept)}
            if not room:
                self.send_kept(answer)
            else:
                # It does not fit into the window: one step took the history past it, or no notes came at a full
                # memory. The request for the notes starts one form smaller (this request did not fit as it was).
                got, room = self.ask_notes(conv, req, system, whole, 1)
                view = self.clear(conv, rest, got, "the tool's request does not fit into the window, and " + (
                    "the request for the notes does not fit, not even in its smallest form" if room else "the model did not hand over its notes"))
                record["cleared"] = True
                data = body(view)
                answer = self.call(data, stream, relay=True)
        tokens = answer.tokens()
        if tokens is not None:
            conv.tokens = tokens
        elif answer.status == 200:
            conv.tokens = (len(data) + answer.bytes) // 4       # no count came with the answer: a rough one
            record["counted"] = "roughly, from the size"
        if answer.status == 200:
            if answer.prompt() is not None:
                # the rate at which the next request of this conversation is reckoned (reckon)
                conv.rate_bytes, conv.rate_tokens = len(data) - picture_bytes(system + view), answer.prompt()
                record["prompt"] = answer.prompt()
            first = conv.base is None
            if first:
                conv.base = conv.tokens
            # what this request took by itself: a long answer to a small request is no sign of a full memory
            held = answer.prompt() if answer.prompt() is not None else conv.tokens
            if not conv.alone and not ALWAYS and held >= LIMIT and (first or record.get("cleared")):
                # The tool's own text and the task go on at every clear. Where they alone fill the memory, or
                # where a request is as large as the limit right after a clear, a clear frees too little and
                # the next one would follow at once, each at the price of a request for notes. Such a
                # conversation is left alone from here on: it goes on as it would without the proxy.
                conv.alone = True
                log({"event": "left alone", "conv": conv.key, "tokens": held, "limit": LIMIT,
                     "why": "the session's first request fills the memory by itself" if first
                            else "right after a clear the memory was as full as the limit again"})
            if not conv.alone and (ALWAYS or conv.tokens >= LIMIT):
                conv.full = True
        record.update({"replaced": len(conv.ids), "sent_messages": len(view), "bytes_sent": len(data), "status": answer.status,
                       "tokens": conv.tokens, "full": conv.full, "clears": conv.clears, "secs": round(time.time() - t0, 2)})
        log(record)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def server_window():
    """The window the model server reports, in tokens, or None where it does not say. Asked once, at
    the start, and only where SMALL_HOURS_LIMIT is not set. llama.cpp's server says it at /props."""
    try:
        conn = http.client.HTTPConnection(UP_HOST, UP_PORT, timeout=10)
        conn.request("GET", "/props")
        resp = conn.getresponse()
        body = resp.read(1024 * 1024)
        conn.close()
        if resp.status != 200:
            return None
        window = (json.loads(body.decode("utf-8")).get("default_generation_settings") or {}).get("n_ctx")
        return window if isinstance(window, int) and not isinstance(window, bool) and window > 0 else None
    except Exception:       # no answer, another server, another shape: it did not say
        return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Small Hours %s: a proxy between an agent tool and an OpenAI-compatible model server that keeps one "
                    "agent job going past the model's context window." % __version__,
        epilog="Settings are environment variables: SMALL_HOURS_UPSTREAM (the model server, host:port), SMALL_HOURS_LIMIT, "
               "SMALL_HOURS_ADDR, SMALL_HOURS_PORT, SMALL_HOURS_PASS, SMALL_HOURS_LOG, SMALL_HOURS_SESSION_HEADER, "
               "SMALL_HOURS_TRIES, SMALL_HOURS_RESULT_CHARS, SMALL_HOURS_TIMEOUT, SMALL_HOURS_ALWAYS. The head of this file "
               "and the README say what each does.")
    parser.add_argument("--version", action="version", version="small-hours " + __version__)
    parser.parse_args()
    if PASS_ERROR is not None:
        print("Small Hours: SMALL_HOURS_PASS has an entry it cannot read: %r. Each entry is a path that begins with /, with GET or" % PASS_ERROR, file=sys.stderr)
        print("POST before it (GET where none is given), and entries are split by commas; * alone lets every GET and POST request through.", file=sys.stderr)
        sys.exit(2)
    limit_from = "SMALL_HOURS_LIMIT"
    if LIMIT is None:
        window = server_window()
        if window is None:
            print("Small Hours: SMALL_HOURS_LIMIT is not set, and the model server at %s:%d did not say how large its window is." % (UP_HOST, UP_PORT), file=sys.stderr)
            print("Set SMALL_HOURS_LIMIT to the count of tokens from which the window counts as full: about three quarters of the", file=sys.stderr)
            print("window your model server really has. A limit above the real window means that the memory is never cleared.", file=sys.stderr)
            sys.exit(2)
        LIMIT = window * 3 // 4
        limit_from = "three quarters of the window of %d tokens that the model server reports" % window
    try:
        if not LOG_GIVEN:
            os.makedirs(os.path.dirname(LOG), mode=0o700, exist_ok=True)     # the folder is the user's alone
        log({"event": "start", "version": __version__, "addr": ADDR, "port": PORT, "upstream": "%s:%d" % (UP_HOST, UP_PORT), "limit": LIMIT,
             "limit_from": limit_from, "tries": TRIES, "always": ALWAYS, "result_chars": RESULT_CHARS, "session_header": SESSION_HEADER,
             "pass": pass_shown(PASS)})
    except OSError as e:
        print("Small Hours: the record cannot be written at %s (%s). Set SMALL_HOURS_LOG to a file it can write." % (LOG, e.strerror or e), file=sys.stderr)
        sys.exit(2)
    print("Small Hours %s on %s:%d, model server %s:%d, full from %d tokens (%s), a tool's result cut to %d characters, "
          "passed on besides chat completions: %s, record %s"
          % (__version__, ADDR, PORT, UP_HOST, UP_PORT, LIMIT, limit_from, RESULT_CHARS, pass_shown(PASS), LOG), flush=True)
    try:
        Server((ADDR, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
