# SPDX-License-Identifier: MIT
# Copyright (c) 2026 moss-n
# The licence is in the file LICENSE, one folder up.
"""Small Hours (small_hours.py, one folder up): what its code holds to. No model, no network
beyond this machine's loopback, and nothing needed but this folder and the one above it.

    python -I tests/test_small_hours.py

First the place in a tool's history, as a function. Then the whole server against a stand-in model
server (canned-model.py, beside this file), with a made-up tool that sends its whole history with
every request, as Pi and OpenCode do. Exit code 0 when every check comes out as expected.
"""
import ast
import http.client
import http.server
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROXY_DIR = os.path.dirname(HERE)
STAND_IN = os.path.join(HERE, "canned-model.py")
sys.path.insert(0, PROXY_DIR)
os.environ.pop("SMALL_HOURS_PASS", None)        # the module's own list is the default one
os.environ.pop("SMALL_HOURS_STATE", None)       # each proxy keeps its state beside its own record, in a folder of its test
os.environ.pop("SMALL_HOURS_KEEPALIVE", None)
os.environ["SMALL_HOURS_LOG"] = os.path.join(tempfile.mkdtemp(prefix="small-hours-unit-"), "record.jsonl")
import small_hours as mp

FAILED = []


def check(name, ok, detail=""):
    print("%s  %s%s" % ("ok   " if ok else "FAIL ", name, "" if ok else "   " + str(detail)[:300]))
    if not ok:
        FAILED.append(name)


def user(text):
    return {"role": "user", "content": text}


def step(n, output="out"):
    """One action of a tool: the model's call, and what came back for it."""
    return [{"role": "assistant", "content": None, "tool_calls": [{"id": "c%d" % n, "type": "function", "function": {"name": "bash", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c%d" % n, "content": "%s %d" % (output, n)}]


def history(steps):
    out = [user("the task")]
    for n in range(1, steps + 1):
        out += step(n)
    return out


def cleared(rest):
    """A conversation whose memory was cleared at the end of this history."""
    conv = mp.Conversation("k", "the task")
    conv.ids = [mp.ident(m) for m in rest]
    conv.bones = [mp.bone(m) for m in rest]
    conv.notes, conv.next, conv.clears = "notes", "go on", 1
    conv.handoff = user(mp.handoff_text(conv))
    return conv


# ---- the place in the tool's history ------------------------------------------------------------
h3 = history(3)
conv = mp.Conversation("k", "the task")
view, how = mp.place(conv, h3)
check("nothing replaced: the tool's history goes on as it came", view is h3 and how.startswith("nothing replaced"), how)

conv = cleared(h3)
view, how = mp.place(conv, h3)
check("the same request again (a retry): the handoff alone", how == "found" and view == [conv.handoff], how)
h5 = history(5)
view, how = mp.place(conv, h5)
check("the history came again unchanged and longer: the handoff, then what came after the place",
      how == "found" and view == [conv.handoff] + h5[len(h3):] and view[1]["role"] == "assistant", how)

conv = cleared(h5)
emptied = history(5)
emptied[2]["content"] = "[emptied by the tool]"       # the result of step 1: right after the session's first message
emptied[4]["content"] = "[emptied by the tool]"       # the result of step 2
view, how = mp.place(conv, emptied + step(6))
check("the tool emptied old results (only the content of replaced messages changed, as OpenCode does it): the place stays, nothing is sent again, the notes are kept",
      how == "found (2 of the 11 messages replaced had changed their content)" and view == [conv.handoff] + step(6) and len(conv.ids) == 11
      and conv.notes == "notes", how)
view, how = mp.place(conv, emptied + step(6) + step(7))
check("... and from then on it is found without a word", how == "found" and view == [conv.handoff] + step(6) + step(7), how)

thinking = history(5)
for m in thinking:
    if m["role"] == "assistant":
        m["reasoning_content"] = "a thought"
conv = cleared(thinking)
view, how = mp.place(conv, history(5) + step(6))        # the same history, its old thinking dropped
check("the tool dropped the thinking of its old messages: the place stays too",
      how == "found (5 of the 11 messages replaced had changed their content)" and view == [conv.handoff] + step(6), how)

conv = cleared(h5)
changed = history(5)
changed[3]["tool_calls"][0]["id"] = "x2"                # step 2 is another call now: the history itself is another from there on
changed[4]["tool_call_id"] = "x2"
view, how = mp.place(conv, changed + step(6))
check("another message stands where a replaced one stood: the place moves back to there, and not into the middle of a call and its result",
      how.startswith("moved back to message 3 of 11 (another message stands") and view[0] is conv.handoff and view[1] == changed[3]
      and len(conv.ids) == 3 and len(conv.bones) == 3, how)
view, how = mp.place(conv, changed + step(6) + step(7))
check("... and it is found there from then on", how == "found" and view == [conv.handoff] + (changed + step(6) + step(7))[3:], how)

conv = cleared(h5)
both = history(5)
both[2]["content"] = "[emptied by the tool]"
view, how = mp.place(conv, both[:9])                    # an old result emptied AND the last action taken back
check("an old result emptied and the last messages taken back at once: the place moves back to the end of what is left, not to the emptied result",
      how.startswith("moved back to message 9 of 11 (the history is shorter") and view == [conv.handoff] and len(conv.ids) == 9, how)
view, how = mp.place(conv, both[:9] + step(5) + step(6))
check("... and it is found there from then on", how == "found" and view == [conv.handoff] + step(5) + step(6), how)

asked = history(2) + [user("one more thing")] + step(3) + step(4)
conv = cleared(asked)
other = history(2) + [user("something else")] + step(3) + step(4)
view, how = mp.place(conv, other + step(5))
check("what the user said before the place had changed (no pruning of a tool's): the place moves back to that message",
      how.startswith("moved back to message 5 of 10 (another message stands") and view == [conv.handoff] + (other + step(5))[5:] and len(conv.ids) == 5, how)

conv = cleared(h5)
conv.bones = []                                         # a conversation without them is judged byte for byte, as before
view, how = mp.place(conv, emptied + step(6))
check("without the second list of names the place moves back at any change, as it did before", how.startswith("moved back to message 3 of 11") or how.startswith("began again"), how)

conv = cleared(h5)
view, how = mp.place(conv, h5[:9])                    # the tool took its last action back
check("the tool took its last messages back: the place moves back to the end of what is left",
      how.startswith("moved back to message 9 of 11 (the history is shorter") and view == [conv.handoff], how)

conv = cleared(h5)
view, how = mp.place(conv, [user("the task")])
check("a session whose tool threw its history away (nothing in common beyond the first message) starts afresh, without its old notes",
      how.startswith("began again") and view == [user("the task")] and conv.handoff is None and conv.notes == "" and not conv.ids, how)

conv = cleared(h5)
other = [user("the task")] + step(1, "something else")
other[1]["tool_calls"][0]["id"] = "x1"
other[2]["tool_call_id"] = "x1"
view, how = mp.place(conv, other + step(2) + step(3) + step(4) + step(5) + step(6))
check("a history that differs right after its first message starts afresh too", how.startswith("began again") and conv.handoff is None, how)

# ---- telling sessions apart --------------------------------------------------------------------------
# Before, a session was its first message alone: two sessions that began with the same words shared
# one memory, so that one got the other's notes, and the newer one wiped the older one's.
def clear_now(conv, rest, notes):
    """What serve() does to a conversation at a clear."""
    conv.notes, conv.next = notes, "edit config.py"
    conv.ids, conv.bones = [mp.ident(m) for m in rest], [mp.bone(m) for m in rest]
    conv.clears += 1
    conv.handoff = user(mp.handoff_text(conv))


def fresh():
    """An empty table, as at the proxy's start."""
    mp.table.clear()
    mp.made.clear()


def says(text):
    return {"role": "assistant", "content": text}


check("an answer that calls no tool is named by its text: two different ones are not taken for the same",
      mp.bone(says("Hello! How can I help?")) != mp.bone(says("Hi there!")) and mp.bone(says("Hi there!")) == mp.bone(says("Hi there!"))
      and mp.bone(dict(says("Hi there!"), reasoning_content="a thought")) == mp.bone(says("Hi there!")))

fresh()
chat_a = [user("hi"), says("Hello! How can I help?"), user("Here is my config with the key sk-SECRET-A, fix the bug in it"), says("Done: ...")]
conv_a = mp.conversation_for(chat_a)
clear_now(conv_a, chat_a, "A's notes: the key is sk-SECRET-A; the bug was on line 4")
conv_b = mp.conversation_for([user("hi")])
check("a second session that begins with the same first message gets a conversation of its own, and the first one keeps its notes and its place",
      conv_b is not conv_a and conv_a.notes.startswith("A's notes") and len(conv_a.ids) == 4 and conv_b.key == conv_a.key + "-2", (conv_b is conv_a, conv_b.key))
chat_b = [user("hi"), says("Hi there!"), user("what is 2+2?")]
conv = mp.conversation_for(chat_b)
view, how = mp.place(conv, chat_b)
check("... its later requests stay in its own conversation, and the first one's notes never go out with them",
      conv is conv_b and how.startswith("nothing replaced") and not any("sk-SECRET-A" in mp.text_of(m) for m in view), (conv.key, how))
again_a = chat_a + [user("and now the tests")]
conv = mp.conversation_for(again_a)
view, how = mp.place(conv, again_a)
check("... and the first session's next request finds its own conversation and its place, with its notes",
      conv is conv_a and how == "found" and view[0] is conv_a.handoff and view[1:] == [user("and now the tests")], (conv.key, how))

fresh()
same_words = [user("hi"), says("Hello! How can I help?"), user("Here is my config")]
conv_a = mp.conversation_for(same_words)
clear_now(conv_a, same_words, "A's notes")
conv_b = mp.conversation_for([user("hi")])
conv = mp.conversation_for([user("hi"), says("Hello! How can I help?"), user("what is 2+2?")])
check("even where the second session's first answer is word for word the first one's, its request goes to its own conversation",
      conv is conv_b and conv_a.notes == "A's notes", conv.key)

fresh()
old = history(5)
conv_old = mp.conversation_for(old)
clear_now(conv_old, old, "notes of the OLD session")
new = [user("the task")] + step(1, "new output")
new[1]["tool_calls"][0]["id"], new[2]["tool_call_id"] = "x1", "x1"
conv_new = mp.conversation_for(new)
view, how = mp.place(conv_new, new)
check("a job started again with the same first message (calls numbered anew, as llama.cpp, Ollama and vLLM do) starts afresh, and the old session keeps its notes",
      conv_new is not conv_old and how.startswith("nothing replaced") and conv_old.notes == "notes of the OLD session"
      and not any("OLD session" in mp.text_of(m) for m in view), how)
conv = mp.conversation_for(history(5) + step(6))
check("... and the old session's next request still finds its own conversation", conv is conv_old and mp.place(conv, history(5) + step(6))[1] == "found")

fresh()
conv_a = mp.conversation_for(history(5), "job-a")
clear_now(conv_a, history(5), "A's notes")
conv_b = mp.conversation_for(history(5) + step(6), "job-b")
check("with a session header, sessions with other values never share a conversation, even with the same history",
      conv_b is not conv_a and conv_b.notes == "" and mp.conversation_for(history(5) + step(6), "job-a") is conv_a)

fresh()
conv_a = mp.conversation_for(history(3))
conv = mp.conversation_for(history(3) + step(4))
emptied3 = history(3) + step(4) + step(5)
emptied3[2]["content"] = "[emptied by the tool]"
emptied3[3]["reasoning_content"] = "dropped later"
check("one session's requests stay in one conversation while its history grows, and while the tool empties old results or drops thinking",
      conv is conv_a and mp.conversation_for(emptied3) is conv_a and len(mp.table[mp.ident("the task")]) == 1)
check("a tool that takes its last messages back stays in its conversation too", mp.conversation_for(history(3)) is conv_a)

fresh()
convs = [mp.conversation_for([user("hi"), says("answer %d" % i)]) for i in range(mp.KEEP_SAME + 5)]
check("the conversations that began with the same words are kept up to a number (%d), the one used longest ago going first" % mp.KEEP_SAME,
      len(mp.table[mp.ident("hi")]) == mp.KEEP_SAME and convs[0] not in mp.table[mp.ident("hi")] and convs[-1] in mp.table[mp.ident("hi")],
      len(mp.table[mp.ident("hi")]))
fresh()

# ---- the texts ----------------------------------------------------------------------------------
conv = cleared(h3)
text = conv.handoff["content"]
check("the handoff holds the task word for word, the notes and the next action",
      "THE TASK, as it was given when this session began" in text and "\nthe task\n" in text and "\nnotes\n" in text and "WHAT TO DO NOW: go on" in text)
conv.next = "Nothing is left."
check("notes that say nothing is left: the handoff says stop, and gives no list of rules for going on",
      "your notes say that nothing is left to do" in mp.handoff_text(conv) and "- Do that now" not in mp.handoff_text(conv))
check("the request for the notes carries the words the stand-in looks for", "it will be CLEARED" in mp.NOTES_ASK and "call the notes tool, once" in mp.NOTES_ASK)
with io.open(STAND_IN, encoding="utf-8") as f:
    stand_in_text = f.read()
check("... and so does what comes back for a call that is not run while the notes wait",
      'REFUSED_MARK = "until your notes are written no other call of a tool is run"' in stand_in_text
      and "until your notes are written no other call of a tool is run" in mp.NOTES_FIRST)
with io.open(os.path.join(PROXY_DIR, "LICENSE"), encoding="utf-8") as f:
    licence_lines = f.read().rstrip("\n").split("\n")
with io.open(os.path.join(PROXY_DIR, "small_hours.py"), encoding="utf-8") as f:
    head_lines = f.read().split('"""', 1)[0].split("\n")
check("the proxy's file carries its licence: an SPDX line, and the text of the file LICENSE line for line",
      head_lines[1:3] == ["# SPDX-License-Identifier: MIT", "#"]
      and head_lines[3:3 + len(licence_lines)] == [("# " + line) if line.strip() else "#" for line in licence_lines], head_lines[:6])

# ---- reading an answer ---------------------------------------------------------------------------
a = mp.Answer()
for piece in (b'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"c","function":{"name":"notes","arguments":"{\\"notes\\": \\"don',
              b'e: a\\", \\"next\\""}}]}}]}\n\ndata: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":": \\"b  c\\"}"}}]}}]}\n\n',
              b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}]}\n\ndata: {"choices":[],"usage":{"prompt_tokens":100,"completion_tokens":7}}\n\ndata: [DONE]\n\n'):
    a.feed(piece, True)
a.end(True)
check("a streamed answer in pieces: the call is put together and the count is read", mp.notes_from(a) == ("done: a", "b c") and a.tokens() == 107 and a.done, (a.calls, a.usage))
b = mp.Answer()
b.feed(json.dumps({"choices": [{"message": {"role": "assistant", "content": "I will go on."}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}}).encode(), False)
b.end(False)
check("an answer without a call of the notes tool gives no notes", mp.notes_from(b) is None and b.tokens() == 6)
c = mp.Answer()
c.take({"choices": [{"message": {"tool_calls": [{"function": {"name": "notes", "arguments": "{\"notes\": \"  \", \"next\": \"x\"}"}}]}}]})
check("empty notes are no notes", mp.notes_from(c) is None)

# ---- the piece with the count alone, kept from a tool that did not ask for it ----------------------------
answer_piece = b'data: {"choices":[{"index":0,"delta":{"content":"Hi"},"finish_reason":null}],"usage":null}\n\n'
end_piece = b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":9,"completion_tokens":1}}\n\n'
count_piece = b'data: {"choices":[],"usage":{"prompt_tokens":9,"completion_tokens":1}}\n\n'
stream_in = answer_piece + end_piece + count_piece + b"data: [DONE]\n\n"
for name, ends in (("\\n", stream_in), ("\\r\\n", stream_in.replace(b"\n", b"\r\n"))):
    f = mp.UsageFilter()
    out = b"".join(f.feed(ends[i:i + 7]) for i in range(0, len(ends), 7)) + f.end()
    wanted = (answer_piece + end_piece + b"data: [DONE]\n\n") if name == "\\n" else (answer_piece + end_piece + b"data: [DONE]\n\n").replace(b"\n", b"\r\n")
    check("the filter, in pieces of 7 bytes, lines ending in %s: the piece with the count and no answer goes, with its empty line; a piece that holds an answer stays, whatever its count; the rest byte for byte" % name,
          out == wanted and f.dropped == 1, out)
f = mp.UsageFilter()
odd = b'data: {"usage":{"prompt_tokens":3}}\n\ndata: not json, "usage"\n\n: a comment\n\nevent: ping\ndata: {"choices":[],"usage":null}\n\n'
check("... a piece with a count and no choices at all goes too; a line that is no JSON, a comment, another event and a piece whose count is empty stay",
      f.feed(odd) + f.end() == odd[odd.index(b"data: not json"):] and f.dropped == 1, f.dropped)
f = mp.UsageFilter()
check("... and a last line without its line end is handed on at the end", f.feed(b"data: [DO") == b"" and f.feed(b"NE]") == b"" and f.end() == b"data: [DONE]")


# ---- the cap on what a tool hands back, as a function ----------------------------------------------------
long_text = "\n".join("line %d %s" % (i, "y" * 40) for i in range(1, 2001))
piece = mp.cap_text(long_text, 12000)
check("a result within the cap is left as it is", mp.cap_text("short", 12000) is None and mp.cap_text(long_text[:12000], 12000) is None)
check("a longer one is cut to less than the cap, and the same text gives the same piece every time",
      piece is not None and len(piece) < 12000 and piece == mp.cap_text(long_text, 12000), piece and len(piece))
check("its beginning and its end stay, each ended at a whole line",
      piece.startswith("line 1 " + "y" * 40 + "\nline 2 ") and ("\nline 2000 " + "y" * 40 + "\n[The memory proxy cut this result") in piece, piece[-400:])
marks = [l for l in piece.split("\n") if l.startswith("[... ")]
kept = [int(l.split()[1]) for l in piece.split("\n") if l.startswith("line ")]
gone = sorted(set(range(1, 2001)) - set(kept))
check("the line in between names how much was left out, in characters and in lines, and those are the lines that are missing",
      len(marks) == 1 and marks[0] == "[... %d characters left out here by the memory proxy: lines %d to %d of this result ...]"
      % (len(long_text) - sum(len("line %d %s" % (i, "y" * 40)) + 1 for i in kept) + 1, gone[0], gone[-1])
      and gone == list(range(gone[0], gone[-1] + 1)), (marks, gone[:1], gone[-1:]))
check("the last line says how long the result was and how to ask for the part that is needed",
      piece.endswith(mp.CAP_END % len(long_text)) and "Ask for the part you need" in mp.CAP_END)
one_line = mp.cap_text("z" * 50000, 12000)
check("a result that is one long line is cut too, by characters, and no lines are named",
      one_line is not None and len(one_line) < 12000 and "[... 39200 characters left out here by the memory proxy ...]" in one_line, one_line and one_line[7150:7300])
check("no cap where it is switched off, and a cut never makes a result longer", mp.cap_text(long_text, 0) is None and mp.cap_text("ab\ncd\nef", 5) is None)
plain = history(2)
check("where no result needs a cut the messages go on as the very list that came", mp.capped(plain, 12000) == (plain, []) and mp.capped(plain, 12000)[0] is plain)
mixed = [user("the task" + "u" * 30000),
         {"role": "assistant", "content": "a" * 30000, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "bash", "arguments": "{}"}}]},
         {"role": "tool", "tool_call_id": "c1", "content": long_text},
         {"role": "tool", "tool_call_id": "c2", "content": [{"type": "text", "text": long_text}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 30000}}]},
         {"role": "tool", "tool_call_id": "c3", "content": "small"}]
out, cuts = mp.capped(mixed, 12000)
check("only what tools handed back is cut: what the user and the model wrote goes on whole, and so does a small result",
      out[0] is mixed[0] and out[1] is mixed[1] and out[4] is mixed[4] and out is not mixed and mixed[2]["content"] == long_text)
check("a result given as text and a result given in parts are both cut, and a picture among the parts is left alone",
      out[2]["content"] == piece and out[3]["content"][0] == {"type": "text", "text": piece} and out[3]["content"][1] is mixed[3]["content"][1]
      and out[2]["tool_call_id"] == "c1")
check("each cut is named with its call, how long the result was and how much of it goes on",
      cuts == [{"call": "c1", "chars": len(long_text), "kept": len(piece)}, {"call": "c2", "chars": len(long_text), "kept": len(piece)}], cuts)

# ---- the whole server, against the stand-in ---------------------------------------------------------
def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_for(port):
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return True
        except OSError:
            time.sleep(0.1)
    return False


BASH = {"type": "function", "function": {"name": "bash", "description": "Run a command.", "parameters": {
    "type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}


def post(port, body):
    raw = json.dumps(body).encode()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request("POST", "/v1/chat/completions", body=raw, headers={"Content-Type": "application/json", "Content-Length": str(len(raw))})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    answer = mp.Answer()
    answer.feed(data, bool(body.get("stream")))
    answer.end(bool(body.get("stream")))
    return resp.status, answer, data


def empty_old(messages, keep=15000, least=1400):
    """What OpenCode does to a long history, in small: the newest KEEP characters of results stay as
    they are; what is older is emptied, once it comes to more than LEAST characters. What it keeps is
    more than the limit the tests give the proxy, as OpenCode keeps more than a sensible limit: so what
    it empties always lies before the proxy's place."""
    seen, old = 0, []
    for m in reversed(messages):
        if m.get("role") != "tool":
            continue
        if m["content"] == "[emptied]":
            break
        seen += len(m["content"])
        if seen > keep:
            old.append(m)
    if sum(len(m["content"]) for m in old) > least:
        for m in old:
            m["content"] = "[emptied]"


def session(port, steps, first="Run the steps.", empties=False, big=0, usage=True, raws=None, messages=None, most=None):
    """A made-up tool: it keeps its whole history and sends all of it with every request. With `big`,
    the command of that number hands back a very long output. Without `usage` it does not ask for the
    token count; `raws` gets every answer as it came; with `messages` it goes on from that history, and
    with `most` it sends no more than that many requests."""
    messages = messages or [{"role": "system", "content": "You are a tool's agent."}, user(first)]
    sizes, texts = [], []
    for _ in range(most or steps + 5):
        body = {"model": "m", "messages": messages, "tools": [BASH], "stream": True}
        if usage:
            body["stream_options"] = {"include_usage": True}
        status, answer, data = post(port, body)
        if raws is not None:
            raws.append(data)
        sizes.append(len(json.dumps(messages)))
        if status != 200:
            return messages, sizes, ["HTTP %d" % status]
        if not answer.calls:
            texts.append(data.decode("utf-8", "replace"))
            return messages, sizes, texts
        call = answer.calls[0]
        messages = messages + [
            {"role": "assistant", "content": None, "tool_calls": [{"id": "call_%d" % len(messages), "type": "function", "function": call}]},
            {"role": "tool", "tool_call_id": "call_%d" % len(messages),
             "content": BIG if big and len(messages) == 2 * big else "\n".join(str(i) for i in range(1, 401))}]
        if empties:
            empty_old(messages)
    return messages, sizes, ["did not end"]


BIG = "\n".join("line %d of a long output %s" % (i, "x" * 60) for i in range(1, 1201))      # about 100,000 characters


def run(steps, limit, **more):
    work = tempfile.mkdtemp(prefix="small-hours-test-")
    canned_port, proxy_port = free_port(), free_port()
    env = dict(os.environ)
    procs = [
        subprocess.Popen([sys.executable, "-I", STAND_IN],
                         env={**env, "CANNED_PORT": str(canned_port), "CANNED_STEPS": str(steps), "CANNED_LOG": os.path.join(work, "canned.jsonl"),
                              **{k: v for k, v in more.items() if k.startswith("CANNED_")}},
                         stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT),
        subprocess.Popen([sys.executable, "-I", os.path.join(PROXY_DIR, "small_hours.py")],
                         env={**env, "SMALL_HOURS_PORT": str(proxy_port), "SMALL_HOURS_UPSTREAM": "127.0.0.1:%d" % canned_port, "SMALL_HOURS_LIMIT": str(limit),
                              "SMALL_HOURS_LOG": os.path.join(work, "proxy.jsonl"), **{k: v for k, v in more.items() if k.startswith("SMALL_HOURS_")}},
                         stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)]
    raws = []
    try:
        if not (wait_for(canned_port) and wait_for(proxy_port)):
            return None
        messages, sizes, texts = session(proxy_port, steps, empties=bool(more.get("empties")), big=int(more.get("big") or 0),
                                         usage=more.get("usage", True), raws=raws)
        again = session(proxy_port, 1) if more.get("again") else None
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(timeout=10)
    record = [json.loads(l) for l in io.open(os.path.join(work, "proxy.jsonl"), encoding="utf-8") if l.strip()]
    arrived = [json.loads(l)["body"] for l in io.open(os.path.join(work, "canned.jsonl"), encoding="utf-8") if l.strip()]
    return {"messages": messages, "sizes": sizes, "texts": texts, "record": record, "arrived": arrived, "again": again, "raws": raws}


def pieces(raw):
    """The pieces of a streamed answer: every data line's JSON, the end mark left out."""
    out = []
    for line in raw.split(b"\n"):
        line = line.strip()
        if line.startswith(b"data:") and line[5:].strip() != b"[DONE]":
            out.append(json.loads(line[5:]))
    return out


def count_alone(raw):
    """How many pieces of a streamed answer carry the token count and no answer."""
    return sum(1 for p in pieces(raw) if isinstance(p.get("usage"), dict) and not p.get("choices"))


got = run(30, 3000)
if got is None:
    check("the stand-in and the proxy came up", False)
else:
    served = [r for r in got["record"] if r["event"] == "request"]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    asks = [b for b in got["arrived"] if [t["function"]["name"] for t in b.get("tools") or []] == ["notes"]]
    work_requests = [b for b in got["arrived"] if b not in asks]
    check("the made-up tool did its whole job through the proxy: thirty commands, then the model's last word",
          len(got["messages"]) == 2 + 60 and any("all 30 steps are done" in t for t in got["texts"]), (len(got["messages"]), got["texts"][:1]))
    check("the proxy cleared the memory on the way, and asked for the notes once for each clear", len(clears) >= 3 and len(asks) == len(clears), (len(clears), len(asks)))
    check("the request for the notes: the notes tool alone, a call required, thinking off, the request text as the newest message",
          all(a.get("tool_choice") == "required" and (a.get("chat_template_kwargs") or {}).get("enable_thinking") is False
              and a["messages"][-1] == user(mp.NOTES_ASK) for a in asks))
    check("the tool's own messages reach the model server as the tool sent them, in their order",
          all(m in got["messages"] for b in work_requests for m in b["messages"] if m["role"] in ("assistant", "tool")))
    check("the place was found in every request after the first clear", all(r["place"] in ("found", "nothing replaced yet") for r in served),
          [r["place"] for r in served if r["place"] not in ("found", "nothing replaced yet")][:3])
    after = [b for b in work_requests if any(m["role"] == "user" and "has been CLEARED on purpose" in mp.text_of(m) for m in b["messages"])]
    check("after a clear a request holds the tool's system text, one message of the proxy's, and the tool's own messages since",
          bool(after) and all(b["messages"][0]["role"] == "system" and b["messages"][1]["role"] == "user" and "Run the steps." in b["messages"][1]["content"]
                              and "# Notes of the stand-in" in b["messages"][1]["content"] and all(m["role"] in ("assistant", "tool") for m in b["messages"][2:])
                              for b in after), len(after))
    biggest = max(len(json.dumps(b["messages"])) for b in got["arrived"])
    check("what the model server got stayed small while the tool's own history grew past it (%d against %d characters)" % (biggest, got["sizes"][-1]),
          biggest < 6 * 3000 and got["sizes"][-1] > 3 * biggest, (biggest, got["sizes"][-1]))
    check("before the first clear the tool's own bytes went on as they came", served[0]["bytes_in"] == served[0]["bytes_sent"] and served[0]["replaced"] == 0)
    check("the record holds the notes of every clear", all(c.get("notes", "").startswith("# Notes of the stand-in") for c in clears))
    reckoned = [r for r in served if "estimate" in r and "prompt" in r and not r.get("cleared")]
    check("before a request goes on its tokens are reckoned from its size (not the first: no count has come yet), and where it went on as it was, the reckoning came within 2%% of the stand-in's count (%d requests)" % len(reckoned),
          "estimate" not in served[0] and len(reckoned) >= 20 and all(abs(r["estimate"] - r["prompt"]) <= max(2, r["prompt"] // 50) for r in reckoned),
          [(r["estimate"], r["prompt"]) for r in reckoned if abs(r["estimate"] - r["prompt"]) > max(2, r["prompt"] // 50)][:5])
    check("... and every clear was found by that reckoning, before the request that would have passed the limit went on",
          len(clears) >= 3 and [r.get("full_by") for r in served if r.get("full_by")] == ["estimate"] * len(clears),
          [r.get("full_by") for r in served if r.get("full_by")])
    check("a tool that asks for the token count gets the piece that carries it, in every answer, and nothing is taken out",
          len(got["raws"]) == len(served) and all(count_alone(r) == 1 for r in got["raws"]) and not any("usage_dropped" in r for r in served),
          [count_alone(r) for r in got["raws"]][:5])

# A tool that streams and does not ask for the token count: the proxy asks for it, to read it, and the
# piece that carries it alone (no answer in it) must not reach the tool, which never asked for such a piece.
got = run(12, 3000, usage=False)
if got is not None:
    served = [r for r in got["record"] if r["event"] == "request"]
    check("a tool that does not ask for the token count: no answer it gets has a piece with the count and no answer, every answer still has its end mark, and the job ends",
          len(got["raws"]) == len(served) and not any(count_alone(r) for r in got["raws"])
          and all(r.rstrip().endswith(b"data: [DONE]") for r in got["raws"]) and any("all 12 steps are done" in t for t in got["texts"]),
          ([count_alone(r) for r in got["raws"]][:5], [r[-40:] for r in got["raws"]][:2]))
    check("... and the proxy still read every count (none counted roughly from the size), and the record says it took that piece out of each answer",
          all(r.get("usage_asked_for") and r.get("usage_dropped") == 1 and "counted" not in r and r["status"] == 200 for r in served)
          and any(r["event"] == "clear" for r in got["record"]),
          [(r.get("usage_asked_for"), r.get("usage_dropped"), r.get("counted")) for r in served][:4])

got = run(12, 3000, CANNED_STRAY="2")
if got is not None:
    notes = [r for r in got["record"] if r["event"] == "notes"]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    check("a model that calls something else when asked for its notes is told that the call was not run and asked again: no clear without notes, and the job still ends",
          any(not n["ok"] for n in notes) and any(n["ok"] and n["try"] == 3 for n in notes) and bool(clears) and any("all 12 steps are done" in t for t in got["texts"]),
          [(n["try"], n["ok"], n.get("called")) for n in notes][:6])
    strays = [m for b in got["arrived"] for m in b["messages"] if m.get("role") == "tool" and m.get("content") == mp.NOTES_FIRST]
    check("... and neither that call nor the line about it ever reaches the tool or a later request",
          bool(strays) and not any(mp.NOTES_FIRST in json.dumps(m) for m in got["messages"])
          and not any(mp.NOTES_FIRST in json.dumps(b["messages"]) for b in got["arrived"] if [t["function"]["name"] for t in b.get("tools") or []] != ["notes"]))

got = run(12, 3000, CANNED_STRAY="3")
if got is not None:
    notes = [r for r in got["record"] if r["event"] == "notes"]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    check("a model that never hands over its notes: no clear is made up without them, the proxy goes on uncleared and says so in its record",
          bool(notes) and not any(n["ok"] for n in notes) and not clears and any(r.get("cleared") is False for r in got["record"] if r["event"] == "request"),
          (len(notes), len(clears)))

got = run(30, 3000, empties=True)
if got is not None:
    served = [r for r in got["record"] if r["event"] == "request"]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    kept = [r for r in served if r["place"].startswith("found (")]
    biggest = max(len(json.dumps(b["messages"])) for b in got["arrived"])
    check("a tool that empties its old results on the way (OpenCode does): the job ends, the place is never moved back or begun again, and the record says where contents had changed",
          any("all 30 steps are done" in t for t in got["texts"]) and len(clears) >= 3 and bool(kept)
          and not any(r["place"].startswith(("moved back", "began again")) for r in served),
          (len(clears), len(kept), sorted({r["place"].split(" (")[0] for r in served}), [t[-80:] for t in got["texts"][:1]]))
    check("... and what the model server got stayed as small as without the emptying (%d characters)" % biggest, biggest < 6 * 3000, biggest)

got = run(4, 60)
if got is not None:
    alone = [r for r in got["record"] if r["event"] == "left alone"]
    check("a first request that fills the memory by itself: the conversation is left alone, nothing is asked for, and the job ends as without the proxy",
          len(alone) == 1 and "first request" in alone[0]["why"] and not any(r["event"] in ("clear", "notes") for r in got["record"])
          and any("all 4 steps are done" in t for t in got["texts"]), alone)

got = run(8, 250)
if got is not None:
    alone = [r for r in got["record"] if r["event"] == "left alone"]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    check("a memory that is as full as the limit right after a clear: one clear, then left alone (no clear after every action), and the job ends",
          len(clears) == 1 and len(alone) == 1 and "right after a clear" in alone[0]["why"] and any("all 8 steps are done" in t for t in got["texts"]),
          (len(clears), alone))

got = run(12, 8000, big=3)
if got is not None:
    served = [r for r in got["record"] if r["event"] == "request"]
    caps = [r for r in got["record"] if r["event"] == "cap"]
    start = [r for r in got["record"] if r["event"] == "start"]
    whole = [m for m in got["messages"] if m.get("role") == "tool" and m["content"] == BIG]
    arrived_big = [m for b in got["arrived"] for m in b["messages"] if m.get("role") == "tool" and len(mp.text_of(m)) > 12000]
    arrived_cut = [m for b in got["arrived"] for m in b["messages"] if m.get("role") == "tool" and "[The memory proxy cut this result" in mp.text_of(m)]
    check("a command that hands back about 100,000 characters: the job still ends, and the tool itself keeps the whole output",
          any("all 12 steps are done" in t for t in got["texts"]) and len(whole) == 1 and len(BIG) > 90000, (got["texts"][:1], len(whole)))
    check("... the model server never gets it whole: in every request that carries it, and in the request for the notes, it is the cut piece",
          not arrived_big and bool(arrived_cut) and all(m["content"] == mp.cap_text(BIG, 12000) for m in arrived_cut), (len(arrived_big), len(arrived_cut)))
    check("... the record names the cut once, with the call and both lengths, and the requests that carried it say so",
          len(caps) == 1 and caps[0]["chars"] == len(BIG) and caps[0]["kept"] == len(mp.cap_text(BIG, 12000)) and caps[0]["call"].startswith("call_")
          and any(r.get("capped") == 1 for r in served) and start and start[0].get("result_chars") == 12000, (caps, start))
    check("... and before that command the tool's own bytes went on as they came", served[0]["bytes_in"] == served[0]["bytes_sent"] and "capped" not in served[0])

got = run(6, 60000, big=3, SMALL_HOURS_RESULT_CHARS="0")
if got is not None:
    arrived_big = [m for b in got["arrived"] for m in b["messages"] if m.get("role") == "tool" and m["content"] == BIG]
    check("with the cap switched off (SMALL_HOURS_RESULT_CHARS=0) the same output goes on whole, as before the cap was built",
          bool(arrived_big) and not any(r["event"] == "cap" for r in got["record"]) and any("all 6 steps are done" in t for t in got["texts"]), len(arrived_big))

# ---- the limit where SMALL_HOURS_LIMIT is not set -----------------------------------------------------------
def window_server(window):
    """A model server that says only how large its window is (as llama.cpp's server does at /props; with
    window 0 it does not say), and keeps what it was asked."""
    asked = []

    class Props(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            says = bool(window) and self.path == "/props"
            body = json.dumps({"default_generation_settings": {"n_ctx": window}} if says else {"error": "not here"}).encode()
            self.send_response(200 if says else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Props)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, asked


def start_of(window, limit, more=None, record_at=None):
    """Starts the proxy in front of such a server, with SMALL_HOURS_LIMIT set or not, in a folder of its own.
    With `more`, settings beside those (a value of None takes a setting away); with `record_at`, the
    record is looked for there. (the record's start line or None, the proxy's exit code or None,
    what it printed, what the server was asked)."""
    work = tempfile.mkdtemp(prefix="small-hours-limit-")
    server, asked = window_server(window)
    port = free_port()
    env = {k: v for k, v in os.environ.items() if k != "SMALL_HOURS_LIMIT"}
    env.update({"SMALL_HOURS_PORT": str(port), "SMALL_HOURS_UPSTREAM": "127.0.0.1:%d" % server.server_address[1], "SMALL_HOURS_LOG": os.path.join(work, "proxy.jsonl")})
    if limit is not None:
        env["SMALL_HOURS_LIMIT"] = str(limit)
    for k, v in (more or {}).items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    record_at = record_at or env.get("SMALL_HOURS_LOG")
    p = subprocess.Popen([sys.executable, "-I", os.path.join(PROXY_DIR, "small_hours.py")], env=env, cwd=work,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    code = None
    for _ in range(150):
        code = p.poll()
        if code is not None:
            break
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    if code is None:
        p.terminate()
    printed = p.communicate(timeout=10)[0].decode("utf-8", "replace")
    server.shutdown()
    server.server_close()
    starts = []
    if record_at and os.path.exists(record_at):
        starts = [r for r in (json.loads(l) for l in io.open(record_at, encoding="utf-8") if l.strip()) if r.get("event") == "start"]
    start_of.work = work
    return (starts[0] if starts else None), code, printed, asked


start, code, printed, asked = start_of(40000, None)
check("with no SMALL_HOURS_LIMIT the proxy asks the model server for its window, once, and takes three quarters of it",
      start is not None and start.get("limit") == 30000 and "40000" in str(start.get("limit_from")) and asked == ["/props"], (start, code, asked))
start, code, printed, asked = start_of(40000, 5000)
check("with SMALL_HOURS_LIMIT set the proxy asks the model server nothing at its start, and the limit is the one given",
      start is not None and start.get("limit") == 5000 and start.get("limit_from") == "SMALL_HOURS_LIMIT" and asked == [], (start, code, asked))
start, code, printed, asked = start_of(0, None)
check("with no SMALL_HOURS_LIMIT and a model server that does not say its window the proxy does not start, and says what to set",
      start is None and code == 2 and "SMALL_HOURS_LIMIT is not set" in printed and "three quarters" in printed, (start, code, printed[:200]))

# ---- where the record goes ----------------------------------------------------------------------------
# It holds the model's notes word for word. Written into the folder the proxy was started in, it sat in
# the project, where the agent could read it and one `git add -A` would publish it.
home = tempfile.mkdtemp(prefix="small-hours-home-")
where = os.path.join(home, "small-hours", "small-hours.jsonl")
start, code, printed, asked = start_of(0, 5000, more={"SMALL_HOURS_LOG": None, "XDG_STATE_HOME": home, "LOCALAPPDATA": home}, record_at=where)
check("with no SMALL_HOURS_LOG the record goes into a folder of the user's own (here under XDG_STATE_HOME, on Windows LOCALAPPDATA), not into the folder the proxy was started in, and the start line says where",
      start is not None and start.get("session_header") == "X-Small-Hours-Session" and where in printed
      and not os.listdir(start_of.work), (start, printed[:300], os.listdir(start_of.work)))
if os.name == "posix":
    check("... the record is readable by its owner only (0600), and so is its folder (0700)",
          os.stat(where).st_mode & 0o777 == 0o600 and os.stat(os.path.dirname(where)).st_mode & 0o777 == 0o700,
          (oct(os.stat(where).st_mode), oct(os.stat(os.path.dirname(where)).st_mode)))
    given = os.path.join(tempfile.mkdtemp(prefix="small-hours-given-"), "record.jsonl")
    start, code, printed, asked = start_of(0, 5000, more={"SMALL_HOURS_LOG": given})
    check("... and so is a record the proxy makes where SMALL_HOURS_LOG says", start is not None and os.stat(given).st_mode & 0o777 == 0o600, oct(os.stat(given).st_mode))
else:
    print("     (not a POSIX system: the two checks of the record's rights are left out)")
nowhere = os.path.join(tempfile.mkdtemp(prefix="small-hours-nowhere-"), "no such folder", "record.jsonl")
start, code, printed, asked = start_of(0, 5000, more={"SMALL_HOURS_LOG": nowhere})
check("a record that cannot be written stops the proxy at its start, with a line that says what to set",
      start is None and code == 2 and "the record cannot be written" in printed and "SMALL_HOURS_LOG" in printed, (code, printed[:300]))

# ---- a window that is already full ----------------------------------------------------------------------
# One step can take a conversation from under the limit to nearly the end of the window (several long
# results at once). Then the request for the notes may not fit (its answer cut where the window ends, or
# turned down), and a tool's request passed on uncleared is turned down for want of room (400), which
# ends the turn of many agent tools. While a clear can make room, a request that does not fit must not
# be the end of a session.
ROOM_REFUSAL = {"error": {"code": 400, "message": "the request exceeds the available context size, try increasing it",
                          "type": "exceed_context_size_error"}}


PICTURE_TOKENS = 256


def windowed_size(messages, dense=False):
    """What the windowed model counts for these messages: a token for each four characters; with dense,
    a token for each "~" (text that packs more tokens into a byte than what came before it); and
    PICTURE_TOKENS for each picture, whatever its bytes, as a model counts a picture by its pixels."""
    plain, pictures = [], 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            kept = [p for p in content if "image" not in str(p.get("type"))]
            pictures += len(content) - len(kept)
            m = dict(m, content=kept)
        plain.append(m)
    text = json.dumps(plain, separators=(",", ":"))
    return (len(text) + (3 * text.count("~") if dense else 0)) // 4 + PICTURE_TOKENS * pictures


def windowed_model(window, steps, burst_at=0, burst=3, burst_chars=6000, step_chars=1500, notes_cost=300, stray=False, refuse=0, dense=False,
                   notes_delay=0, refuse_after_notes=0):
    """A model server with a window, in this process. A request's size is what windowed_size counts; one
    larger than the window is turned down as llama.cpp's server does it (400,
    exceed_context_size_error), and an answer that does not fit what is left is cut where the window
    ends (finish_reason "length", its call unfinished). The request for the notes (the notes tool alone)
    gets a call of it, of notes_cost tokens; with stray, a call of bash instead. Any other request: a
    call of bash that prints step_chars characters, `steps` times, and at step burst_at `burst` such
    calls at once that print burst_chars each (with dense, characters that count a token each); then a
    last word. With refuse, every request is turned down with that status, for no want of room. With
    notes_delay, the notes come that many seconds late (a model that takes its time over them); with
    refuse_after_notes, the first request after they came is turned down with that status, for no want
    of room. (the server, what it was sent: one entry a request)."""
    seen, state = [], {"steps": 0, "noted": False}

    class Model(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def reply(self, code, data, kind):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            self.close_connection = True

        def answer(self, prompt, completion, calls, finish, text=None):
            delta = {"role": "assistant", "content": text}
            if calls:
                delta["tool_calls"] = [{"index": i, "id": "call_w%d_%d" % (len(seen), i), "type": "function",
                                        "function": {"name": name, "arguments": args}} for i, (name, args) in enumerate(calls)]
            chunks = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                      {"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]},
                      {"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}}]
            self.reply(200, b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n", "text/event-stream")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            size = windowed_size(body["messages"], dense)
            notes = [t["function"]["name"] for t in body.get("tools") or []] == ["notes"]
            entry = {"size": size, "notes": notes, "messages": body["messages"], "status": 200}
            seen.append(entry)
            if refuse:
                entry["status"] = refuse
                return self.reply(refuse, json.dumps({"error": {"code": refuse, "message": "no such model here"}}).encode(), "application/json")
            if size > window:
                entry["status"] = 400
                return self.reply(400, json.dumps(ROOM_REFUSAL).encode(), "application/json")
            if refuse_after_notes and state["noted"] and not notes:
                state["noted"] = False
                entry["status"] = refuse_after_notes
                return self.reply(refuse_after_notes, json.dumps({"error": {"code": refuse_after_notes, "message": "not allowed now"}}).encode(),
                                  "application/json")
            if notes and not stray:
                time.sleep(notes_delay)
                state["noted"] = True
                args = json.dumps({"notes": "# Notes of the windowed model\n- steps done: %d" % state["steps"], "next": "go on with the next step"})
                if size + notes_cost > window:
                    entry["finish"] = "length"
                    return self.answer(size, window - size, [("notes", args[:len(args) // 2])], "length")
                return self.answer(size, notes_cost, [("notes", args)], "tool_calls")
            if notes:
                return self.answer(size, 20, [("bash", json.dumps({"command": "print 10"}))], "tool_calls")
            if state["steps"] >= steps:
                return self.answer(size, 20, [], "stop", "all %d steps are done" % steps)
            state["steps"] += 1
            many = state["steps"] == burst_at
            word = "dense" if many and dense else "print"
            call = ("bash", json.dumps({"command": "%s %d" % (word, burst_chars if many else step_chars)}))
            return self.answer(size, 20, [call] * (burst if many else 1), "tool_calls")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen


def printed(n):
    """What a command that prints n characters hands back: lines of 80."""
    return (("y" * 79 + "\n") * (n // 80 + 1))[:n]


PICTURE = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "iVBORw0KGgo" * 9091}}     # about 100,000 bytes


def ran(command):
    """What a command of the windowed model's hands back: `print n`, n characters in lines of 80;
    `dense n`, n characters that the windowed model counts a token each."""
    word, n = command.split()
    return "~" * int(n) if word == "dense" else printed(int(n))


def post_timed(port, body):
    """post, and how many seconds the head of the answer took to come: (status, answer, data, seconds)."""
    raw = json.dumps(body).encode()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    t0 = time.time()
    conn.request("POST", "/v1/chat/completions", body=raw, headers={"Content-Type": "application/json", "Content-Length": str(len(raw))})
    resp = conn.getresponse()
    head = time.time() - t0
    data = resp.read()
    conn.close()
    answer = mp.Answer()
    answer.feed(data, True)
    answer.end(True)
    return resp.status, answer, data, head


def windowed_session(port, most=60, prior=0, picture_at=0, heads=None, raws=None):
    """A made-up tool that keeps its whole history and sends all of it with every request; it runs every
    call of an answer and hands back what each printed. With prior, its history holds that many steps
    already when it starts (as after a restart of the proxy); with picture_at, the results of that step
    are followed by a message with a picture (PICTURE). `heads` gets how long the head of every answer
    took to come, `raws` every answer as it came. (its messages, the status of every request, the last
    thing it got: the model's last word, or the HTTP status that ended it)."""
    messages = [{"role": "system", "content": "You are a tool's agent."}, user("Run the steps, then say so.")]
    for n in range(prior):
        call = {"id": "call_before_%d" % n, "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": "print 1500"})}}
        messages += [{"role": "assistant", "content": None, "tool_calls": [call]}, {"role": "tool", "tool_call_id": call["id"], "content": printed(1500)}]
    statuses, done = [], 0
    for _ in range(most):
        status, answer, data, head = post_timed(port, {"model": "m", "messages": messages, "tools": [BASH], "stream": True,
                                                       "stream_options": {"include_usage": True}})
        statuses.append(status)
        if heads is not None:
            heads.append(head)
        if raws is not None:
            raws.append(data)
        if status != 200:
            return messages, statuses, "HTTP %d: %s" % (status, data.decode("utf-8", "replace")[:200])
        if not answer.calls:
            return messages, statuses, data.decode("utf-8", "replace")
        calls = [{"id": "call_%d_%d" % (len(messages), i), "type": "function", "function": c} for i, (_, c) in enumerate(sorted(answer.calls.items()))]
        messages = messages + [{"role": "assistant", "content": None, "tool_calls": calls}] + [
            {"role": "tool", "tool_call_id": c["id"], "content": ran(json.loads(c["function"]["arguments"])["command"])}
            for c in calls]
        done += 1
        if picture_at and done == picture_at:
            messages.append({"role": "user", "content": [{"type": "text", "text": "The picture that the command drew:"}, PICTURE]})
    return messages, statuses, "did not end"


def run_windowed(limit, prior=0, picture_at=0, proxy_env=None, **model):
    work = tempfile.mkdtemp(prefix="small-hours-window-")
    server, seen = windowed_model(**model)
    port = free_port()
    env = {**os.environ, "SMALL_HOURS_PORT": str(port), "SMALL_HOURS_UPSTREAM": "127.0.0.1:%d" % server.server_address[1], "SMALL_HOURS_LIMIT": str(limit),
           "SMALL_HOURS_LOG": os.path.join(work, "proxy.jsonl"), **(proxy_env or {})}
    p = subprocess.Popen([sys.executable, "-I", os.path.join(PROXY_DIR, "small_hours.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    heads, raws = [], []
    try:
        if not wait_for(port):
            return None
        messages, statuses, last = windowed_session(port, prior=prior, picture_at=picture_at, heads=heads, raws=raws)
    finally:
        p.terminate()
        p.wait(timeout=10)
        server.shutdown()
        server.server_close()
    record = [json.loads(l) for l in io.open(os.path.join(work, "proxy.jsonl"), encoding="utf-8") if l.strip()]
    return {"messages": messages, "statuses": statuses, "last": last, "record": record, "seen": seen, "heads": heads, "raws": raws}


def handed_over(entry):
    """The message of the proxy's that stands for what was cleared, in a request the model server got."""
    return next((mp.text_of(m) for m in entry["messages"] if m.get("role") == "user" and "CLEARED on purpose" in mp.text_of(m)), "")


openai_style = {"error": {"message": "This model's maximum context length is 32768 tokens. However, you requested 40000 tokens.",
                          "code": "context_length_exceeded"}}
check("a refusal for want of room is known by its words (llama.cpp's server, servers in the manner of OpenAI's API) or by HTTP 413; another refusal is not, and neither is an answer",
      mp.no_room(400, json.dumps(ROOM_REFUSAL).encode()) and mp.no_room(400, json.dumps(openai_style).encode()) and mp.no_room(413, b"")
      and not mp.no_room(500, json.dumps({"error": {"message": "Failed to parse tool call arguments as JSON"}}).encode())
      and not mp.no_room(200, json.dumps(ROOM_REFUSAL).encode()))
conv = mp.Conversation("k", "the task")
conv.notes, conv.next, conv.noted, conv.clears = "the old notes", "edit the file stale.txt", 1, 2
text = mp.handoff_without_notes(conv)
check("a clear without fresh notes after one with them: the message holds the task and the old notes, names the clear they are from, says that what came after is in the files alone, and does not name the old next action",
      "clear number 2 of this session" in text and "\nthe task\n" in text and "\nthe old notes\n" in text and "YOUR NOTES from clear number 1" in text
      and "since your notes were written (at clear number 1) is in the files alone" in text and "stale.txt" not in text, text[:400])


# One step takes the tool's request from under the limit past the window: the memory was not full before
# it. The request's size shows that before it goes on.
got = run_windowed(4500, window=6000, steps=14, burst_at=8)
if got is None:
    check("the windowed model server and the proxy came up", False)
else:
    refused = [e for e in got["seen"] if e["status"] == 400 and not e["notes"]]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    notes = [r for r in got["record"] if r["event"] == "notes"]
    found = [r for r in got["record"] if r["event"] == "request" and r.get("full_by")]
    check("a step that takes the tool's request past the window: its size shows the full memory before it goes on, the model server never turns the tool's request down, and the job ends",
          not refused and set(got["statuses"]) == {200} and "all 14 steps are done" in got["last"]
          and len(found) == 1 and found[0]["full_by"] == "estimate" and found[0]["estimate"] > 6000 and found[0]["cleared"] and not found[0].get("refused"),
          (len(refused), sorted(set(got["statuses"])), found, got["last"][:160]))
    check("... in its place the notes are asked for: the whole conversation does not fit (turned down), with every result of a tool cut short it does, and the memory is cleared with them",
          [(n["ok"], n.get("cut"), n.get("room")) for n in notes] == [(False, None, True), (True, 1, None)]
          and len(clears) == 1 and clears[0]["notes"].startswith("# Notes of the windowed model"),
          ([(n["try"], n["ok"], n.get("cut"), n.get("room")) for n in notes], clears))
    again = [e for e in got["seen"] if not e["notes"] and handed_over(e)]
    work = [e for e in got["seen"] if not e["notes"]]
    check("... the tool's request goes on once, cleared, with the message that stands for what was cleared: no request of the tool's goes twice",
          bool(again) and again[0]["status"] == 200 and "YOUR NOTES" in handed_over(again[0]) and len(work) == len(got["statuses"]),
          (len(work), len(got["statuses"])))

# The same, where the step's results pack more tokens into a byte than the conversation before them (here a
# token for each character): the reckoning comes out low, the request goes on, and the model server turns
# it down. That refusal is kept from the tool, and what was built for it before the size check does the rest.
got = run_windowed(4500, window=6000, steps=14, burst_at=6, burst=1, burst_chars=5000, dense=True)
if got is not None:
    refused = [e for e in got["seen"] if e["status"] == 400 and not e["notes"]]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    notes = [r for r in got["record"] if r["event"] == "notes"]
    served = [r for r in got["record"] if r["event"] == "request"]
    turned = [r for r in served if r.get("refused")]
    check("a step whose results the reckoning puts low (%s tokens reckoned): the model server turns the tool's request down once, and the tool never sees that; its job ends"
          % (turned[0].get("estimate") if turned else "no"),
          len(refused) == 1 and set(got["statuses"]) == {200} and "all 14 steps are done" in got["last"]
          and len(turned) == 1 and turned[0].get("estimate", 4500) < 4500 and not turned[0].get("full_by"),
          (len(refused), sorted(set(got["statuses"])), [(r.get("estimate"), r.get("full_by")) for r in turned], got["last"][:160]))
    check("... in its place the notes are asked for, on a request that carries every result of a tool cut short, and the memory is cleared with them",
          len(clears) == 1 and clears[0]["notes"].startswith("# Notes of the windowed model") and bool(notes) and notes[-1]["ok"]
          and notes[-1].get("cut") == 1 and all(e["size"] <= 6000 for e in got["seen"] if e["notes"]),
          (clears, [(n["try"], n["ok"], n.get("cut"), n.get("room")) for n in notes]))
    again = [e for e in got["seen"] if not e["notes"] and handed_over(e)]
    check("... the tool's request goes again, with the message that stands for what was cleared, and the record names the refusal and the clear",
          bool(again) and again[0]["status"] == 200 and "YOUR NOTES" in handed_over(again[0])
          and any(r.get("refused") and r["refused"].get("status") == 400 and r.get("cleared") for r in served),
          [(r.get("refused"), r.get("cleared")) for r in served if r.get("refused")])

# One step takes the request so far past the window that the request for the notes does not fit even with
# every result cut short: the last try carries only the task, a line and the newest actions.
got = run_windowed(4500, window=6000, steps=16, burst_at=10, burst=5)
if got is not None:
    notes = [r for r in got["record"] if r["event"] == "notes"]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    refused = [e for e in got["seen"] if e["status"] == 400 and not e["notes"]]
    check("a request for the notes that does not fit even with its results cut short: each try carries less (whole, cut short, the newest actions alone), the notes come at the third, and the tool's request is never turned down",
          [(n["ok"], n.get("cut", 0), bool(n.get("room"))) for n in notes[:3]] == [(False, 0, True), (False, 1, True), (True, 2, False)]
          and len(clears) == 1 and clears[0]["notes"].startswith("# Notes of the windowed model") and not refused
          and set(got["statuses"]) == {200} and "all 16 steps are done" in got["last"],
          ([(n["ok"], n.get("cut", 0), n.get("room"), n.get("status")) for n in notes], len(refused), sorted(set(got["statuses"])), got["last"][:160]))
    asked = [e for e in got["seen"] if e["notes"]]
    last_try = asked[2]["messages"] if len(asked) > 2 else []
    gap = [m for m in last_try if m.get("role") == "user" and "earlier messages of this session are left out here" in mp.text_of(m)]
    rest_of_it = last_try[1:-1]
    check("... the last try: the system text, the task, one line for what is left out, then the newest actions, a call before its results, each result cut short",
          len(gap) == 1 and len(rest_of_it) > 2 and rest_of_it[0]["content"] == "Run the steps, then say so." and rest_of_it[1] is not None
          and rest_of_it[1] == gap[0] and rest_of_it[2]["role"] == "assistant"
          and all(len(mp.text_of(m)) <= 1000 for m in rest_of_it if m.get("role") == "tool"),
          [(m.get("role"), len(mp.text_of(m))) for m in last_try][:12])

# A model that never hands its notes over, and a request that does not fit: cleared all the same, and
# the message says that the newest work is in the files alone.
got = run_windowed(4500, window=6000, steps=14, burst_at=8, stray=True)
if got is not None:
    clears = [r for r in got["record"] if r["event"] == "clear"]
    again = [e for e in got["seen"] if not e["notes"] and handed_over(e)]
    check("no notes, and a request that does not fit: the memory is cleared without them, the record says why, and the job still ends without a refusal reaching the tool",
          len(clears) == 1 and clears[0].get("fresh_notes") is False and clears[0].get("why")
          and set(got["statuses"]) == {200} and "all 14 steps are done" in got["last"],
          (clears, sorted(set(got["statuses"])), got["last"][:160]))
    check("... and the message that stands for what was cleared says that the newest work is in the files alone",
          bool(again) and "in the files alone" in handed_over(again[0]) and "YOUR NOTES (you wrote them just before the clear" not in handed_over(again[0]),
          handed_over(again[0])[:300] if again else None)

# The proxy meets a session it knows nothing of, whose whole history, longer than the window, comes with
# its first request (a restart of the proxy with its state lost, or switched off). No result is long
# enough for the first smaller form to cut anything, so the request for the notes goes at once in the
# smallest.
got = run_windowed(4500, prior=16, window=6000, steps=4)
if got is not None:
    notes = [r for r in got["record"] if r["event"] == "notes"]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    check("a session the proxy meets first with a history past the window (as after a restart without its state): refused once, then the notes in the smallest form (the first smaller form would cut nothing), a clear, and the job goes on to its end",
          [e["status"] for e in got["seen"] if not e["notes"]][:2] == [400, 200] and [(n["ok"], n.get("cut")) for n in notes] == [(True, 2)]
          and len(clears) == 1 and clears[0]["fresh_notes"] is True and set(got["statuses"]) == {200} and "all 4 steps are done" in got["last"],
          ([(e["size"], e["notes"], e["status"]) for e in got["seen"]][:5], [(n["ok"], n.get("cut")) for n in notes], got["last"][:160]))

# A refusal that has nothing to do with room comes back to the tool as the model server sent it.
got = run_windowed(4500, window=6000, steps=3, refuse=401)
if got is not None:
    check("a refusal for another reason (401) comes back to the tool as it came, and nothing is asked for or cleared",
          got["statuses"] == [401] and "no such model here" in got["last"]
          and not any(r["event"] in ("clear", "notes") for r in got["record"]),
          (got["statuses"], got["last"][:160], [r["event"] for r in got["record"]]))

# ---- a restart of the proxy in the middle of a job --------------------------------------------------------
# What the proxy knows of a session (its place in the tool's history, the notes) is kept in a file of the
# session's own as well, so that a restart finds it again. Without it the tool's next request is a session
# the proxy has never seen: its whole history goes on, and notes are written anew from what fits.
def run_restart(state=None, plant=False):
    """A job of the made-up tool through the proxy against the stand-in (thirty steps, a limit of 3,000),
    broken off by a restart of the proxy after 14 requests and carried on through the new one. With
    `state`, SMALL_HOURS_STATE; with `plant`, made-up files go into the state folder before the restart:
    one that cannot be read, one unused for 31 days, and a piece of one whose writing never ended."""
    work = tempfile.mkdtemp(prefix="small-hours-restart-")
    record_path, canned_log = os.path.join(work, "proxy.jsonl"), os.path.join(work, "canned.jsonl")
    folder = os.path.join(work, "small-hours-sessions")
    canned_port = free_port()
    env = {k: v for k, v in os.environ.items() if k != "SMALL_HOURS_STATE"}
    env.update({"SMALL_HOURS_UPSTREAM": "127.0.0.1:%d" % canned_port, "SMALL_HOURS_LIMIT": "3000", "SMALL_HOURS_LOG": record_path})
    if state is not None:
        env["SMALL_HOURS_STATE"] = state
    canned = subprocess.Popen([sys.executable, "-I", STAND_IN], env={**os.environ, "CANNED_PORT": str(canned_port), "CANNED_STEPS": "30",
                              "CANNED_LOG": canned_log}, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    out, messages, texts = {}, None, []
    try:
        if not wait_for(canned_port):
            return None
        for n in (1, 2):
            port = free_port()
            proxy = subprocess.Popen([sys.executable, "-I", os.path.join(PROXY_DIR, "small_hours.py")], env={**env, "SMALL_HOURS_PORT": str(port)},
                                     stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            try:
                if not wait_for(port):
                    return None
                messages, sizes, texts = session(port, 30, messages=messages, most=14 if n == 1 else None)
            finally:
                proxy.terminate()
                proxy.wait(timeout=10)
            if n == 2:
                break
            with io.open(record_path, encoding="utf-8") as f:
                out["cut"] = len(f.readlines())
            with io.open(canned_log, encoding="utf-8") as f:
                out["arrived_before"] = len(f.readlines())
            out["files"] = sorted(os.listdir(folder)) if os.path.isdir(folder) else None
            if out["files"]:
                out["modes"] = [os.stat(folder).st_mode & 0o777] + [os.stat(os.path.join(folder, f)).st_mode & 0o777 for f in out["files"]]
            if plant and os.path.isdir(folder):
                for name, text, days in (("0123456789abcdef.json", "this is no state file", 0), ("fedcba9876543210.json", "{}", 31),
                                         ("0123456789abcdef.json.99999.part", "{", 2 / 24)):
                    with io.open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                        f.write(text)
                    then = time.time() - days * 86400
                    os.utime(os.path.join(folder, name), (then, then))
    finally:
        canned.terminate()
        canned.wait(timeout=10)
    record = [json.loads(l) for l in io.open(record_path, encoding="utf-8") if l.strip()]
    arrived = [json.loads(l)["body"] for l in io.open(canned_log, encoding="utf-8") if l.strip()]
    out.update({"texts": texts, "first": record[:out["cut"]], "second": record[out["cut"]:], "arrived_after": arrived[out["arrived_before"]:],
                "files_after": sorted(os.listdir(folder)) if os.path.isdir(folder) else None})
    return out


got = run_restart(plant=True)
if got is None:
    check("the stand-in and both proxies came up", False)
else:
    before = [r for r in got["first"] if r["event"] == "request"]
    after = [r for r in got["second"] if r["event"] == "request"]
    kept = [r for r in got["second"] if r["event"] == "state"]
    unreadable = [r for r in got["second"] if r["event"] == "state unreadable"]
    check("the state of a session is kept in a file of its own, in a folder beside the record: one file for the one session",
          bool(before) and got["files"] == [before[0]["conv"] + ".json"] and any(r["event"] == "clear" for r in got["first"]), (got["files"], before[:1]))
    check("after a restart the proxy finds the session again (one restored); a file it cannot read is named in the record and left where it is; a file unused for 31 days and a piece whose writing never ended are deleted",
          len(kept) == 1 and kept[0]["restored"] == 1 and kept[0]["deleted"] == 2 and [r["file"] for r in unreadable] == ["0123456789abcdef.json"]
          and got["files_after"] == sorted(["0123456789abcdef.json", before[0]["conv"] + ".json"]), (kept, unreadable, got["files_after"]))
    first_after = got["arrived_after"][0]["messages"] if got["arrived_after"] else []
    check("the tool's first request after the restart finds its place in the same session: it goes on cleared, the model server gets the notes written before the restart, and the job ends",
          bool(after) and after[0]["conv"] == before[-1]["conv"] and after[0]["place"] == "found" and after[0]["bytes_sent"] < after[0]["bytes_in"] // 2
          and len(first_after) > 1 and "CLEARED on purpose" in mp.text_of(first_after[1]) and "# Notes of the stand-in" in mp.text_of(first_after[1])
          and any("all 30 steps are done" in t for t in got["texts"]),
          (after[:1], [mp.text_of(m)[:80] for m in first_after[:2]], got["texts"][:1]))
    if os.name == "posix":
        check("... the folder is readable by its owner only (0700), and so is the session's file (0600)", got.get("modes") == [0o700, 0o600], got.get("modes"))
    else:
        print("     (not a POSIX system: the check of the state file's rights is left out)")

got = run_restart(state="off")
if got is not None:
    after = [r for r in got["second"] if r["event"] == "request"]
    starts = [r for r in got["first"] + got["second"] if r["event"] == "start"]
    check("with SMALL_HOURS_STATE=off nothing is kept beside the record, and after a restart the session is new to the proxy: its whole history goes on as it came",
          got["files"] is None and got["files_after"] is None and [s.get("state") for s in starts] == ["off", "off"]
          and bool(after) and after[0]["place"] == "nothing replaced yet" and after[0]["bytes_sent"] == after[0]["bytes_in"]
          and any("all 30 steps are done" in t for t in got["texts"]), (got["files"], [s.get("state") for s in starts], after[:1]))

nowhere_file = os.path.join(tempfile.mkdtemp(prefix="small-hours-nostate-"), "a file")
with open(nowhere_file, "w") as f:
    f.write("in the way")
start, code, said, asked = start_of(0, 5000, more={"SMALL_HOURS_STATE": os.path.join(nowhere_file, "sessions")})
check("a state folder that cannot be made stops the proxy at its start, with a line that names the setting and says it can be switched off",
      code == 2 and "SMALL_HOURS_STATE" in said and "or to off" in said, (code, said[:300]))

# ---- the size check before a request goes on --------------------------------------------------------------
# The count of an answer shows a full memory only at the next request, one step later, and one step of a
# long job can bring in more than all the room between the limit and the window. So before a request goes
# on, the proxy reckons its tokens from its size, at the rate of the last count.
conv = mp.Conversation("k", "the task")
check("no reckoning before the model server has given a count in the conversation", mp.reckon(conv, 40000) is None)
conv.rate_bytes, conv.rate_tokens = 30000, 9000
check("the reckoning is the size at the rate of the last count: 30,000 bytes held 9,000 tokens, so 40,000 bytes hold 12,000",
      mp.reckon(conv, 40000) == 12000, mp.reckon(conv, 40000))
other = {"type": "input_image", "image_url": "data:image/png;base64,iVBORw0KGgo"}
said = [user("look at this"), {"role": "user", "content": [{"type": "text", "text": "the picture:"}, PICTURE]},
        {"role": "tool", "tool_call_id": "c", "content": [{"type": "text", "text": "drawn"}, other]}]
check("the bytes of pictures are found in the parts of any message whose type names an image, and only there",
      mp.picture_bytes(said) == len(json.dumps(PICTURE, separators=(",", ":"))) + len(json.dumps(other, separators=(",", ":")))
      and mp.picture_bytes([user("no picture here")]) == 0, mp.picture_bytes(said))

# A step that takes the request past the limit but not past the window, after a count under the limit:
# the notes are asked for before the request goes on, with the whole conversation, and come at the first
# try (by the count alone they would be asked for one step later, when the whole conversation may no
# longer fit).
got = run_windowed(4500, window=6000, steps=14, burst_at=8, burst=2, burst_chars=3600)
if got is not None:
    notes = [r for r in got["record"] if r["event"] == "notes"]
    clears = [r for r in got["record"] if r["event"] == "clear"]
    served = [r for r in got["record"] if r["event"] == "request"]
    found = [i for i, r in enumerate(served) if r.get("full_by")]
    check("a step that takes the request past the limit but not past the window: the memory counts as full before the request goes on (the count before it was under the limit)",
          len(found) == 1 and found[0] > 0 and served[found[0]]["full_by"] == "estimate" and 4500 <= served[found[0]]["estimate"] < 6000
          and served[found[0] - 1]["tokens"] < 4500 and not served[found[0] - 1]["full"],
          [(r.get("estimate"), r.get("tokens"), r.get("full_by")) for r in served])
    check("... the notes are asked for with the whole conversation and come at the first try, the memory is cleared, nothing is turned down, and the job ends",
          [(n["ok"], n.get("cut"), n.get("room")) for n in notes] == [(True, None, None)] and len(clears) == 1
          and all(e["status"] == 200 for e in got["seen"]) and set(got["statuses"]) == {200} and "all 14 steps are done" in got["last"],
          ([(n["try"], n["ok"], n.get("cut"), n.get("room")) for n in notes], [e["status"] for e in got["seen"]], got["last"][:160]))

# ---- while the notes are written: keep-alive lines ------------------------------------------------------
# The notes take the model a while (here 2 seconds; with a real model half a minute to minutes), and the
# tool's request waits for them. A tool that streams hears from the proxy meanwhile: a line every interval
# that a reader of an event stream passes over, so that a short time limit of the tool's does not end it.
got = run_windowed(4500, window=6000, steps=14, burst_at=8, burst=2, burst_chars=3600, notes_delay=2.0, proxy_env={"SMALL_HOURS_KEEPALIVE": "0.5"})
if got is not None:
    served = [r for r in got["record"] if r["event"] == "request"]
    at = [i for i, r in enumerate(served) if r.get("full_by")]
    i = at[0] if len(at) == 1 else None
    lines = got["raws"][i].count(mp.KEEPALIVE_LINE) if i is not None else 0
    check("while the notes are written (2 seconds), a tool that streams gets the head of its answer after about one keep-alive interval (half a second), and a keep-alive line every interval",
          i is not None and got["heads"][i] < 1.5 and lines >= 3 and got["raws"][i].startswith(mp.KEEPALIVE_LINE) and served[i].get("keepalive") == lines,
          (at, [round(h, 2) for h in got["heads"]], lines, served[i].get("keepalive") if i is not None else None))
    check("... its answer follows them whole (the call, its end, the count, the end mark), no request that waited for nothing has such a line, and the job ends",
          i is not None and got["raws"][i].endswith(b"data: [DONE]\n\n") and len(pieces(got["raws"][i])) == 3
          and all(mp.KEEPALIVE_LINE not in r for j, r in enumerate(got["raws"]) if j != i)
          and set(got["statuses"]) == {200} and "all 14 steps are done" in got["last"],
          (got["raws"][i][-120:] if i is not None else None, got["last"][:120]))

got = run_windowed(4500, window=6000, steps=14, burst_at=8, burst=2, burst_chars=3600, notes_delay=2.0, proxy_env={"SMALL_HOURS_KEEPALIVE": "0"})
if got is not None:
    served = [r for r in got["record"] if r["event"] == "request"]
    at = [i for i, r in enumerate(served) if r.get("full_by")]
    check("with SMALL_HOURS_KEEPALIVE=0 the tool waits in silence while the notes are written: the head of its answer comes after them, and no such line ever",
          len(at) == 1 and got["heads"][at[0]] >= 2.0 and not any(mp.KEEPALIVE_LINE in r for r in got["raws"]) and "keepalive" not in served[at[0]]
          and "all 14 steps are done" in got["last"], (at, [round(h, 2) for h in got["heads"]]))

# Once the head of the answer went out, a refusal can no longer be a status: it goes as the stream's last
# event, an error in the form that OpenAI's API and llama.cpp's server use in the middle of a stream.
got = run_windowed(4500, window=6000, steps=14, burst_at=8, burst=2, burst_chars=3600, notes_delay=1.5, refuse_after_notes=401,
                   proxy_env={"SMALL_HOURS_KEEPALIVE": "0.5"})
if got is not None:
    served = [r for r in got["record"] if r["event"] == "request"]
    last_raw = got["raws"][-1] if got["raws"] else b""
    errors = [p["error"] for p in pieces(last_raw) if "error" in p]
    check("a refusal after keep-alive lines (401, for no want of room) reaches the tool as the stream's last event: an error with the model server's message and the status as its code, and no end mark",
          set(got["statuses"]) == {200} and last_raw.startswith(mp.KEEPALIVE_LINE) and len(errors) == 1 and errors[0].get("code") == 401
          and errors[0].get("message") == "not allowed now" and b"[DONE]" not in last_raw,
          (got["statuses"][-3:], last_raw[-200:]))
    check("... the notes were kept and the memory cleared all the same, and the record names the error",
          any(r["event"] == "clear" and r.get("fresh_notes") for r in got["record"]) and bool(served) and served[-1].get("error_in_stream") == "not allowed now"
          and served[-1].get("status") == 401 and served[-1].get("keepalive", 0) >= 1, served[-1] if served else None)

# A picture in the history: its bytes are no measure of its tokens (a model counts a picture by its pixels),
# so the reckoning leaves it out. Counted by its bytes, this one would make every request after it look full.
got = run_windowed(4500, window=6000, steps=5, picture_at=2)
if got is not None:
    served = [r for r in got["record"] if r["event"] == "request"]
    carried = [e for e in got["seen"] if any(isinstance(m.get("content"), list) and PICTURE in m["content"] for m in e["messages"])]
    check("a picture of about 100,000 bytes in the history is left out of the reckoning: no full memory, nothing asked for or cleared, and the job ends",
          len(carried) >= 3 and not any(r["event"] in ("clear", "notes") for r in got["record"])
          and all(r.get("estimate", 0) < 4500 for r in served) and set(got["statuses"]) == {200} and "all 5 steps are done" in got["last"],
          ([(r.get("estimate"), r.get("prompt")) for r in served], len(carried), got["last"][:160]))

# ---- what goes on to the model server besides chat completions -----------------------------------
check("the list of what passes: entries split by commas, GET where no method is given, a path compared without its query and its last slash",
      mp.pass_list("GET /a, POST /b/, /c?x=1,, ") == frozenset({("GET", "/a"), ("POST", "/b"), ("GET", "/c")}), mp.pass_list("GET /a, POST /b/, /c?x=1,, "))
check("* alone lets every GET and POST request through, and an empty list none",
      mp.pass_list(" * ") is None and mp.pass_list("") == frozenset() and mp.pass_shown(None) == "every GET and POST request" and mp.pass_shown(frozenset()) == "none")
bad = []
for entry in ("PUT /x", "GET x", "GET /a /b", "*, GET /a", "delete /api/delete"):
    try:
        mp.pass_list(entry)
        bad.append(entry)
    except ValueError:
        pass
check("an entry that is not a path after GET or POST is refused (another method, no leading slash, more than two words, * among others)", not bad, bad)
check("by default the model list and llama.cpp's /props and /health pass, each with GET only",
      mp.PASS == frozenset({("GET", "/v1/models"), ("GET", "/models"), ("GET", "/props"), ("GET", "/health")})
      and mp.passes("GET", "/v1/models?x=1") and not mp.passes("POST", "/v1/models") and not mp.passes("GET", "/api/tags"), sorted(mp.PASS))


def any_server():
    """A model server that answers every GET and POST with 200 and keeps what it was asked."""
    asked = []

    class Any(http.server.BaseHTTPRequestHandler):
        def answer(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            asked.append((self.command, self.path))
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = answer

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Any)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, asked


def ask(port, method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else None
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=raw, headers={"Content-Type": "application/json", "Content-Length": str(len(raw))} if raw is not None else {})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data.decode("utf-8", "replace")


def passing(pass_env, tries):
    """Starts the proxy in front of any_server, with SMALL_HOURS_PASS as given (None: not set), sends
    TRIES (method, path, body), and gives back what came for each, what reached the model server, the
    record and what the proxy printed."""
    server, asked = any_server()
    work = tempfile.mkdtemp(prefix="small-hours-pass-")
    port = free_port()
    env = {k: v for k, v in os.environ.items() if k != "SMALL_HOURS_PASS"}
    env.update({"SMALL_HOURS_PORT": str(port), "SMALL_HOURS_UPSTREAM": "127.0.0.1:%d" % server.server_address[1],
                "SMALL_HOURS_LIMIT": "5000", "SMALL_HOURS_LOG": os.path.join(work, "proxy.jsonl")})
    if pass_env is not None:
        env["SMALL_HOURS_PASS"] = pass_env
    out = os.path.join(work, "printed.txt")
    with open(out, "wb") as said:
        p = subprocess.Popen([sys.executable, "-I", os.path.join(PROXY_DIR, "small_hours.py")], env=env, stdout=said, stderr=subprocess.STDOUT)
        try:
            if not wait_for(port):
                return None
            got = [ask(port, m, path, body) for m, path, body in tries]
        finally:
            p.terminate()
            p.wait(timeout=10)
            server.shutdown()
            server.server_close()
    record = [json.loads(l) for l in io.open(os.path.join(work, "proxy.jsonl"), encoding="utf-8") if l.strip()]
    return got, asked, record, io.open(out, encoding="utf-8", errors="replace").read()


CHAT = {"model": "m", "messages": [user("hi")]}
tries = [("GET", "/v1/models", None), ("GET", "/v1/models?x=1", None), ("GET", "/props", None), ("GET", "/health", None),
         ("GET", "/models/", None), ("POST", "/v1/chat/completions", CHAT),
         ("POST", "/api/pull", {"model": "x"}), ("GET", "/api/tags", None), ("POST", "/props", {}),
         ("GET", "/v1/models/../api/tags", None), ("POST", "/v1/completions", {"prompt": "x"})]
got = passing(None, tries)
if got is None:
    check("the proxy came up in front of a model server that answers everything", False)
else:
    answers, asked, record, printed = got
    check("by default the model list, /props and /health go on (with their query, and a path with a slash at its end), and so does a chat completion",
          [s for s, _ in answers[:6]] == [200] * 6
          and asked == [("GET", "/v1/models"), ("GET", "/v1/models?x=1"), ("GET", "/props"), ("GET", "/health"), ("GET", "/models/"),
                        ("POST", "/v1/chat/completions")], (answers[:6], asked))
    check("... nothing else does: a download of a model, the list of an Ollama server's models, a POST to /props, a path that climbs out of /v1/models, another API format; each gets 404",
          [s for s, _ in answers[6:]] == [404] * 5 and len(asked) == 6, ([s for s, _ in answers[6:]], asked[6:]))
    check("... with a message that names the request and the setting, and the list as it stands",
          all("SMALL_HOURS_PASS" in body and "now: GET /health, GET /models, GET /props, GET /v1/models" in body for _, body in answers[6:])
          and "POST /api/pull is not passed on" in answers[6][1], answers[6][1][:300])
    refused = [(r["method"], r["path"]) for r in record if r["event"] == "not passed on"]
    check("... and the record has a line for each, with the method and the path without its query",
          refused == [("POST", "/api/pull"), ("GET", "/api/tags"), ("POST", "/props"), ("GET", "/v1/models/../api/tags"), ("POST", "/v1/completions")],
          refused)
    # A path that begins with two slashes: Python 3.12 and later read it as one slash before the proxy sees
    # it, earlier versions do not. Either way only a listed request may reach the model server.
    doubled = passing(None, [("GET", "//v1/models", None), ("GET", "//api/tags", None)])
    check("a path that begins with two slashes reaches the model server only as a listed request",
          doubled is not None and all(a in (("GET", "/v1/models"),) for a in doubled[1]) and doubled[0][1][0] == 404,
          doubled and (doubled[0], doubled[1]))
    start = [r for r in record if r["event"] == "start"]
    check("the start line and the record's first line say what passes, and the version",
          bool(start) and start[0].get("pass") == "GET /health, GET /models, GET /props, GET /v1/models" and start[0].get("version") == mp.__version__
          and "passed on besides chat completions: GET /health, GET /models, GET /props, GET /v1/models" in printed
          and ("Small Hours %s on " % mp.__version__) in printed, (start, printed[:300]))

got = passing("GET /api/tags, POST /api/show", [("GET", "/api/tags", None), ("POST", "/api/show", {"model": "x"}), ("GET", "/v1/models", None),
                                                ("POST", "/api/tags", {}), ("POST", "/v1/chat/completions", CHAT)])
if got is not None:
    answers, asked, record, printed = got
    check("a list of one's own takes the place of the default one: what it names goes on, with its method only, and the model list no longer does; chat completions still do",
          [s for s, _ in answers] == [200, 200, 404, 404, 200]
          and asked == [("GET", "/api/tags"), ("POST", "/api/show"), ("POST", "/v1/chat/completions")], (answers, asked))

got = passing("*", [("GET", "/api/tags", None), ("POST", "/api/pull", {"model": "x"})])
if got is not None:
    answers, asked, record, printed = got
    check("with * every GET and POST request goes on, as before there was a list",
          [s for s, _ in answers] == [200, 200] and asked == [("GET", "/api/tags"), ("POST", "/api/pull")]
          and "passed on besides chat completions: every GET and POST request" in printed, (answers, asked))

got = passing("", [("GET", "/v1/models", None), ("POST", "/v1/chat/completions", CHAT)])
if got is not None:
    answers, asked, record, printed = got
    check("with an empty list nothing goes on but chat completions",
          [s for s, _ in answers] == [404, 200] and asked == [("POST", "/v1/chat/completions")]
          and "passed on besides chat completions: none" in printed, (answers, asked))

env = {**os.environ, "SMALL_HOURS_PASS": "DELETE /api/delete", "SMALL_HOURS_LIMIT": "5000",
       "SMALL_HOURS_LOG": os.path.join(tempfile.mkdtemp(prefix="small-hours-badpass-"), "proxy.jsonl")}
done = subprocess.run([sys.executable, "-I", os.path.join(PROXY_DIR, "small_hours.py")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
said = done.stdout.decode("utf-8", "replace")
check("a list it cannot read stops the proxy at its start, with a line that names the setting and the entry, and nothing is written",
      done.returncode == 2 and "SMALL_HOURS_PASS" in said and "DELETE /api/delete" in said and not os.path.exists(env["SMALL_HOURS_LOG"]), (done.returncode, said[:300]))

# ---- the version ---------------------------------------------------------------------------------
done = subprocess.run([sys.executable, "-I", os.path.join(PROXY_DIR, "small_hours.py"), "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
check("--version says the version and ends, and the version is three numbers",
      done.returncode == 0 and done.stdout.decode().strip() == "small-hours " + mp.__version__ and bool(re.match(r"^\d+\.\d+\.\d+$", mp.__version__)),
      (done.returncode, done.stdout[:100]))
check("the server names itself with the version in its answers' Server header", mp.Handler.server_version == "small-hours/" + mp.__version__)
changelog = os.path.join(PROXY_DIR, "CHANGELOG.md")
newest = ""
if os.path.exists(changelog):
    with io.open(changelog, encoding="utf-8") as f:
        newest = next((l.strip() for l in f if l.startswith("## ")), "")
check("the newest entry of CHANGELOG.md is this version", newest == "## " + mp.__version__ or newest.startswith("## %s " % mp.__version__), newest)

# ---- the package ---------------------------------------------------------------------------------
# pyproject.toml is read as text, so that these checks run on every Python the proxy runs on; where
# Python has a reader of TOML (3.11 and later), the file must be valid TOML as well.
pyproject = ""
if os.path.exists(os.path.join(PROXY_DIR, "pyproject.toml")):
    with io.open(os.path.join(PROXY_DIR, "pyproject.toml"), encoding="utf-8") as f:
        pyproject = f.read()
try:
    import tomllib
    try:
        tomllib.loads(pyproject)
        toml_ok = True
    except tomllib.TOMLDecodeError:
        toml_ok = False
except ImportError:
    toml_ok = True


def has_line(pattern):
    return re.search(pattern, pyproject, re.M) is not None


def defines(path, name):
    """Whether the Python file at PATH defines a function NAME at its top level (read, not imported)."""
    if not os.path.exists(path):
        return False
    with io.open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    return any(isinstance(node, ast.FunctionDef) and node.name == name for node in tree.body)


def as_command(module, command, *args):
    """Runs MODULE's main() as an installed command runs it: imported, with ARGS on its command line."""
    code = "import sys; sys.path.insert(0, %r); sys.argv = %r; import %s; %s.main()" % (PROXY_DIR, [command] + list(args), module, module)
    return subprocess.run([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)


check("pyproject.toml names the package small-hours, takes its version from small_hours.__version__, and needs Python 3.9 "
      "or later and no other package",
      toml_ok and has_line(r'^name = "small-hours"$') and has_line(r'^dynamic = \["version"\]$')
      and has_line(r'^version = \{ ?attr = "small_hours\.__version__" ?\}$') and has_line(r'^requires-python = ">=3\.9"$')
      and has_line(r'^license = "MIT"$') and not has_line(r'^dependencies\s*='),
      pyproject[:300])
check("the package holds the two files beside the tests' folder, and each of its two commands calls a main() of its file",
      has_line(r'^py-modules = \["small_hours", "small_hours_try"\]$')
      and has_line(r'^small-hours = "small_hours:main"$') and has_line(r'^small-hours-try = "small_hours_try:main"$')
      and defines(os.path.join(PROXY_DIR, "small_hours.py"), "main") and defines(os.path.join(PROXY_DIR, "small_hours_try.py"), "main"),
      pyproject[:300])
done = as_command("small_hours", "small-hours", "--version")
check("the command small-hours (small_hours.main) says the version, as the file does",
      done.returncode == 0 and done.stdout.decode().strip() == "small-hours " + mp.__version__, (done.returncode, done.stdout[:200]))
done = as_command("small_hours_try", "small-hours-try", "--help")
check("the command small-hours-try (small_hours_try.main) answers --help with its settings",
      done.returncode == 0 and b"--upstream" in done.stdout and b"--model" in done.stdout, (done.returncode, done.stdout[:200]))
with io.open(os.path.join(PROXY_DIR, "README.md"), encoding="utf-8") as f:
    links = re.findall(r"\]\(([^)\s]+)\)", f.read())
tagged = ("https://github.com/moss-n/small-hours/blob/v%s/" % mp.__version__,
          "https://raw.githubusercontent.com/moss-n/small-hours/v%s/" % mp.__version__)
wrong = []
for link in links:
    if not link.startswith("https://"):
        wrong.append(link)
    elif link.startswith(("https://github.com/moss-n/small-hours/blob/", "https://raw.githubusercontent.com/moss-n/small-hours/")):
        rest = next((link[len(t):] for t in tagged if link.startswith(t)), None)
        if rest is None or not os.path.exists(os.path.join(PROXY_DIR, rest.split("#")[0])):
            wrong.append(link)
check("every link of README.md is a full address, and one to a file of this repository names this version's tag and a file "
      "that exists, so that the links hold where the README is shown on its own, as on a package index",
      bool(links) and not wrong, wrong[:5])

print()
print("all as expected" if not FAILED else "NOT as expected: %d check(s)" % len(FAILED))
sys.exit(1 if FAILED else 0)
