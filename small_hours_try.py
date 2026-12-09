#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 moss-n
# The licence is in the file LICENSE beside this one.
"""Does your model server work with Small Hours? A made-up job of a few minutes that says so.

    small-hours-try --upstream 127.0.0.1:8080 --model NAME            installed as a package
    python3 small_hours_try.py --upstream 127.0.0.1:8080 --model NAME   or the file, beside small_hours.py

It starts the proxy (small_hours.py, beside this file) with a small limit in front of your model
server, and plays the agent tool itself. The job has twelve steps. Each is a call of a made-up tool
that hands back a page of filler with one code word in it, and at the end the model has to hand in
all twelve with a second made-up tool. With the small limit the memory fills and is cleared a few
times on the way, so the job can only be finished if the code words get across the clears in the
model's own notes.

Nothing the model writes is run: the two tools are a table in this file. It talks to the address
you give and to nothing else.

It says, each with yes or no:
  - the model server counts the tokens of every answer (the proxy needs the count);
  - at a full memory the model answered with its notes, and at which try;
  - the proxy found its place in the tool's history after every clear;
  - the job was finished: the twelve code words handed in, in order, after at least two clears.
Exit code 0 when all four are yes.

Standard library only.
"""
import argparse
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORDS = ["maple", "copper", "lantern", "harbor", "violet", "pebble", "saddle", "thistle", "anchor", "bramble", "cinder", "juniper"]
PARTS = len(WORDS)

TASK = """This is a test of a tool for long jobs. Do exactly this.

There are %d parts, numbered 1 to %d. Read them in order with the tool read_part, one part with each call. Each part is a page of filler with one code word in it.

When you have read all %d parts, hand the code words in with the tool hand_in: all %d of them, in the order of the parts. The job is done when hand_in says that they are right.

Do not guess a word. If you no longer know the word of a part, read that part again.""" % (PARTS, PARTS, PARTS, PARTS)

TOOLS = [
    {"type": "function", "function": {
        "name": "read_part",
        "description": "Hands back one part of the text. One part with each call.",
        "parameters": {"type": "object", "properties": {"part": {"type": "integer", "description": "The number of the part, 1 to %d." % PARTS}},
                       "required": ["part"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "hand_in",
        "description": "Takes the code words of all parts, in the order of the parts, and says whether they are right.",
        "parameters": {"type": "object", "properties": {"words": {"type": "array", "items": {"type": "string"},
                                                                  "description": "The %d code words, the word of part 1 first." % PARTS}},
                       "required": ["words"], "additionalProperties": False}}},
]


def part_text(n, lines):
    """The page of one part: filler, with the code word in the middle."""
    out = ["Part %d of %d." % (n, PARTS)]
    for i in range(1, lines + 1):
        if i == lines // 2:
            out.append("The code word of part %d is: %s." % (n, WORDS[n - 1]))
        out.append("Line %d of part %d. This line is filler and holds nothing that you need." % (i, n))
    return "\n".join(out)


def answer_call(name, arguments, lines):
    """What a made-up tool hands back for one call, and whether the job is done with it.
    A table: nothing of the model's is run."""
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        args = None
    if not isinstance(args, dict):
        return "The arguments could not be read.", False
    if name == "read_part":
        part = args.get("part")
        if isinstance(part, str) and part.strip().isdigit():
            part = int(part.strip())
        if isinstance(part, bool) or not isinstance(part, int) or not 1 <= part <= PARTS:
            return "There is no such part. Give the number of the part, 1 to %d." % PARTS, False
        return part_text(part, lines), False
    if name == "hand_in":
        words = args.get("words")
        if isinstance(words, str):
            words = re.split(r"[\s,;]+", words.strip())
        if not isinstance(words, list):
            return "Give the code words as a list, the word of part 1 first.", False
        given = [str(w).strip().strip(".,;:\"'").lower() for w in words if str(w).strip()]
        right = sum(1 for i, w in enumerate(WORDS) if i < len(given) and given[i] == w)
        if given == WORDS:
            return "All %d code words are right. The job is done." % PARTS, True
        return ("Not right yet: %d words were handed in, and %d of the %d stand in their place. Read the parts you are not "
                "sure of again, then hand in all %d." % (len(given), right, PARTS, PARTS)), False
    return "There is no tool of that name here. The tools are read_part and hand_in.", False


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_for(port, proxy, seconds=15):
    """Whether the proxy listens on PORT within SECONDS; False at once where it has ended."""
    for _ in range(seconds * 10):
        if proxy.poll() is not None:
            return False
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return True
        except OSError:
            time.sleep(0.1)
    return False


def ask(port, body, key, timeout):
    """One streamed chat request, as an agent tool sends it.
    (status, text, calls, how it ended: the finish reason, the thinking, the lines of the stream)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    conn.request("POST", "/v1/chat/completions", json.dumps(body).encode("utf-8"), headers)
    resp = conn.getresponse()
    if resp.status != 200:
        detail = resp.read(2000).decode("utf-8", "replace")
        conn.close()
        return resp.status, detail, [], {}
    text, calls, end = [], {}, {"finish": None, "thinking": "", "lines": 0, "done": False}
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            end["done"] = True
            break
        try:
            chunk = json.loads(data)
        except ValueError:
            continue
        if isinstance(chunk, dict) and chunk.get("error"):
            # a refusal after the head of the answer went out (keep-alive lines): the stream's last event
            err = chunk["error"]
            code = err.get("code") if isinstance(err, dict) else None
            conn.close()
            return (code if isinstance(code, int) else 502), "in the stream: %s" % (err.get("message") if isinstance(err, dict) else err), [], end
        end["lines"] += 1
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if isinstance(delta.get("content"), str):
                text.append(delta["content"])
            for name in ("reasoning", "reasoning_content"):     # a model's thinking, as Ollama and llama.cpp name it
                if isinstance(delta.get(name), str):
                    end["thinking"] += delta[name]
            for call in delta.get("tool_calls") or []:
                slot = calls.setdefault(call.get("index", 0), {"id": None, "name": "", "arguments": ""})
                slot["id"] = call.get("id") or slot["id"]
                fn = call.get("function") or {}
                slot["name"] += fn.get("name") or ""
                slot["arguments"] += fn.get("arguments") or ""
            end["finish"] = choice.get("finish_reason") or end["finish"]
    conn.close()
    return 200, "".join(text), [calls[i] for i in sorted(calls)], end


def read_record(path):
    """The proxy's record so far: one JSON object for each line that is whole."""
    out = []
    if os.path.exists(path):
        with io.open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:      # a line that is being written
                    pass
    return out


def events(record, name):
    return [r for r in record if r.get("event") == name]


def main():
    ap = argparse.ArgumentParser(description="Tries a model server with Small Hours: a made-up job of a few minutes.")
    ap.add_argument("--upstream", required=True, help="host:port of your model server, plain HTTP (llama.cpp: 127.0.0.1:8080, Ollama: 127.0.0.1:11434)")
    ap.add_argument("--model", required=True, help="the model's name as your model server knows it")
    ap.add_argument("--limit", type=int, default=2000, help="tokens from which the memory counts as full in this try (2000)")
    ap.add_argument("--lines", type=int, default=28, help="lines of filler in one part (28: about 600 tokens)")
    ap.add_argument("--key", default="", help="the key your model server wants, if it wants one")
    ap.add_argument("--max-tokens", type=int, default=8000, help="the most tokens of one answer, thinking included (8000)")
    ap.add_argument("--requests", type=int, default=60, help="give up after this many requests (60)")
    ap.add_argument("--timeout", type=int, default=600, help="seconds to wait for one answer (600)")
    ap.add_argument("--keep", default="", help="a new file to keep the proxy's record in (one that exists is refused, not replaced)")
    args = ap.parse_args()

    if args.keep and os.path.lexists(args.keep):
        print("--keep %s: that file exists already. Name a new one; nothing was changed." % args.keep)
        return 2
    work = tempfile.mkdtemp(prefix="small-hours-try-")
    record_path = args.keep or os.path.join(work, "record.jsonl")
    port = free_port()
    env = {**os.environ, "SMALL_HOURS_PORT": str(port), "SMALL_HOURS_ADDR": "127.0.0.1", "SMALL_HOURS_UPSTREAM": args.upstream,
           "SMALL_HOURS_LIMIT": str(args.limit), "SMALL_HOURS_LOG": record_path, "SMALL_HOURS_ALWAYS": "0", "SMALL_HOURS_TIMEOUT": str(args.timeout),
           "SMALL_HOURS_STATE": "off"}      # a try of a few minutes needs no state, and none goes beside a record kept with --keep
    said_path = os.path.join(work, "proxy-output.txt")      # what the proxy itself printed: read when something went wrong
    said = open(said_path, "wb")
    proxy = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "small_hours.py")], env=env, stdout=said, stderr=subprocess.STDOUT)
    messages = [{"role": "system", "content": "You are a careful assistant. You work with the tools you are given."},
                {"role": "user", "content": TASK}]
    reads, hand_ins, done_after, problem, sent, t0 = 0, 0, None, "", 0, time.time()
    try:
        if not wait_for(port, proxy):
            said.flush()
            with open(said_path, "rb") as f:
                lines = f.read().decode("utf-8", "replace").strip().splitlines()
            print("The proxy did not come up%s. What it printed (%s):"
                  % ("" if proxy.poll() is None else " (it ended with exit code %d)" % proxy.returncode, said_path))
            for line in lines[-20:] or ["(nothing)"]:
                print("    " + line[:300])
            return 2
        for n in range(1, args.requests + 1):
            body = {"model": args.model, "messages": messages, "tools": TOOLS, "stream": True, "max_tokens": args.max_tokens}
            status, text, calls, end = ask(port, body, args.key, args.timeout)
            sent = n
            if status != 200:
                problem = "request %d was answered with status %s: %s" % (n, status, " ".join(text.split())[:300])
                break
            if not calls:
                # an answer with no call of a tool: an agent tool ends its turn here, so the try does too
                said_last = " ".join(text.split())[:200]
                thought = " ".join(end["thinking"].split())
                problem = ("at request %d the model stopped before the words were handed in (%s%s). %s"
                           % (n, "finish reason %r" % end["finish"] if end["finish"] else "no finish reason",
                              "" if end["done"] else ", the stream had no end mark",
                              "It said: %r" % said_last if said_last else
                              ("It said nothing; its thinking (%d characters) ended: %r" % (len(thought), thought[-300:]) if thought
                               else "It said nothing and thought nothing.")))
                break
            messages.append({"role": "assistant", "content": text or None, "tool_calls": [
                {"id": c["id"] or "call_%d_%d" % (n, i), "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                for i, c in enumerate(calls)]})
            done = False
            for i, c in enumerate(calls):
                # one call with each answer: a second call in the same answer is not served
                result, right = answer_call(c["name"], c["arguments"], args.lines) if i == 0 else ("One call with each answer. Make this call again, by itself.", False)
                done = done or right
                messages.append({"role": "tool", "tool_call_id": c["id"] or "call_%d_%d" % (n, i), "content": result})
            reads += calls[0]["name"] == "read_part"
            hand_ins += calls[0]["name"] == "hand_in"
            print("request %d: %s(%s)%s%s" % (n, calls[0]["name"], " ".join(calls[0]["arguments"].split())[:60],
                                             "" if len(calls) == 1 else " and %d more call(s), not served" % (len(calls) - 1),
                                             "  -> right, the job is done" if done else ""), flush=True)
            if done:
                done_after = len(events(read_record(record_path), "clear"))
                break
        else:
            problem = "the words were not handed in right within %d requests" % args.requests
    finally:
        for _ in range(50):         # the proxy writes a request's line after its answer has gone out: give it the moment
            if len(events(read_record(record_path), "request")) >= sent:
                break
            time.sleep(0.1)
        proxy.terminate()
        try:
            proxy.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proxy.kill()
        said.close()

    record = read_record(record_path)
    served, notes, clears, alone = events(record, "request"), events(record, "notes"), events(record, "clear"), events(record, "left alone")
    rough = [r for r in served if r.get("counted")]
    lost = [r.get("place") for r in served if r.get("place") not in ("found", "nothing replaced yet")
            and not str(r.get("place", "")).startswith("found (")]
    first_try = [r for r in notes if r.get("ok") and r.get("try") == 1]
    later_try = [r for r in notes if r.get("ok") and r.get("try", 1) > 1]
    never = [r for r in served if r.get("cleared") is False]

    counted = bool(served) and not rough
    notes_came = bool(clears) and not never
    place_kept = bool(clears) and not lost
    finished = done_after is not None and done_after >= 2

    print()
    print("%d requests in %.0f seconds through the proxy, the memory cleared %d time(s) at a limit of %d tokens."
          % (len(served), time.time() - t0, len(clears), args.limit))
    if problem:
        print("STOPPED: %s" % problem)
    print("%s  the model server counts the tokens of every answer%s"
          % ("yes" if counted else "NO ", "" if counted else " (%d of %d answers came without a count; the proxy counted roughly)" % (len(rough), len(served))))
    print("%s  at a full memory the model answered with its notes%s"
          % ("yes" if notes_came else "NO ",
             (": at the first try %d time(s)%s" % (len(first_try), ", at a later try %d time(s)" % len(later_try) if later_try else "")) if notes_came
             else (": the memory never filled" if not notes else ": %d request(s) for the notes brought none; what the model did in their place: %s"
                   % (len([r for r in notes if not r.get("ok")]), sorted({"called " + ", ".join(r.get("called") or ["nothing"]) for r in notes if not r.get("ok")})))))
    print("%s  the proxy found its place in the tool's history after every clear%s"
          % ("yes" if place_kept else "NO ", "" if place_kept else (": no clear to find a place after" if not clears else ": %s" % lost[:3])))
    print("%s  the job was finished: the %d code words handed in, in order, after at least two clears%s"
          % ("yes" if finished else "NO ", PARTS,
             "" if finished else (": they were not handed in right" if done_after is None
                                  else ": they were handed in right, but after %d clear(s) only: try a smaller --limit" % done_after)))
    print("The model read a part %d times (%d is the least) and handed in %d time(s)." % (reads, PARTS, hand_ins))
    if alone:
        print("The proxy left the conversation alone from one point on (%s): try a larger --limit." % alone[0].get("why"))
    with io.open(said_path, encoding="utf-8", errors="replace") as f:
        printed = [line.rstrip() for line in f if line.strip()]
    if len(printed) > 1:            # more than its line at the start: an error of its own
        print("The proxy printed %d lines beyond its first (%s). The last of them:" % (len(printed) - 1, said_path))
        for line in printed[-6:]:
            print("    " + line[:200])
    all_yes = counted and notes_came and place_kept and finished and len(printed) <= 1
    if args.keep:
        print("The proxy's record: %s" % record_path)
    if all_yes:
        # nothing to look into: the temporary folder goes (the record with it, unless --keep put it elsewhere)
        shutil.rmtree(work, ignore_errors=True)
        if not args.keep:
            print("The proxy's record was in a temporary folder and is removed with it (--keep FILE keeps it).")
    else:
        print("Kept for a look: %s (the proxy's record%s and what it printed)" % (work, "" if not args.keep else " is at --keep's file"))
    return 0 if counted and notes_came and place_kept and finished else 1


if __name__ == "__main__":
    sys.exit(main())
