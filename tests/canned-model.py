#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 moss-n
# The licence is in the file LICENSE, one folder up.
"""A stand-in model server for the tests: chat completions in the manner of OpenAI's API, answered
by script. No model, no GPU, no network beyond loopback.

It never thinks. Given a chat request it answers by script:
  - tools are offered and the conversation holds no result of a tool yet -> one call of the offered
    shell tool (the tests never run it)
  - otherwise -> a short fixed text
Every request body is appended to a log file (CANNED_LOG), so that a test can show exactly what
reached the model server.

With CANNED_STEPS=N it plays a longer job instead: the first N requests that offer tools each get
one call of the shell tool, every later one the text "Canned model: all N steps are done.", and a
request without tools a short text. The count is kept for the life of the process, so a
conversation that was cleared on the way still comes to an end. Where it is asked for its notes
(the newest message is Small Hours' request for them, or what came back for a call that was not
run while that request stands), it answers with a call of the "notes" tool, as a model server that
holds a model to a required call makes it do. That call is no step of the job.

With CANNED_STRAY=N as well (1 to 5) it plays a model that goes on with its work where it was asked
for its notes: each time it is asked, its first N answers call a shell command instead, even where
the request offers no such tool (a model server that does NOT hold the model to the one tool).
With 3 or more it never hands its notes over.

Its token count is a quarter of the request's bytes, and 12 for the answer. Standard library only.

With CANNED_WINDOW=N it has a context window of N tokens, and CANNED_REPORTS says where it reports
it, as one of the model servers does: "props" (llama.cpp's server: /props), "ps" (Ollama: /api/ps,
for each model that has had a chat request, as Ollama lists the models it has loaded), "lmstudio"
(LM Studio: /api/v1/models, likewise), "vllm" (vLLM: /v1/models, for CANNED_MODEL), "router"
(llama.cpp's server in router mode: /props answers for the router itself, with no window, and
/v1/models lists every model with the context it was trained for, and the window only of a model
that is loaded, likewise), "router-late" (the same, but a model's window only from its second chat
request on); anything else: nowhere. CANNED_ALSO=name:N,... lists more models with their windows
from the start (a model that another program loaded). With CANNED_DROP=1 a request over the window
is not refused: the oldest messages are dropped until the rest fits (the system messages and the
newest message stay), and the count is that of what is kept, as Ollama does it without an error.

  CANNED_ADDR (127.0.0.1)  CANNED_PORT (8099)  CANNED_MODEL (canned-model)
  CANNED_LOG (canned-model.jsonl in the system's folder for temporary files)
  CANNED_STEPS (0: off)  CANNED_STRAY (0: off; needs CANNED_STEPS)
  CANNED_WINDOW (0: none)  CANNED_REPORTS (nowhere)  CANNED_ALSO (none)  CANNED_DROP (0: off)
"""
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import time

ADDR = os.environ.get("CANNED_ADDR", "127.0.0.1")
PORT = int(os.environ.get("CANNED_PORT", "8099"))
MODEL = os.environ.get("CANNED_MODEL", "canned-model")
LOG = os.environ.get("CANNED_LOG") or os.path.join(tempfile.gettempdir(), "canned-model.jsonl")
COMMAND = "echo done"                       # the one call of the short script
STEP_COMMAND = "seq 1 400"                  # a step of the longer job (the tests make up what it hands back)
STRAY_COMMAND = "seq 1 3"                   # what it calls where it was asked for its notes
SHELL_NAMES = ("bash", "shell", "sh", "exec", "run_command", "execute_command", "terminal")
# how Small Hours asks for the notes, and what comes back for a call that was not run while they wait
NOTES_MARK = "it will be CLEARED"
REFUSED_MARK = "until your notes are written no other call of a tool is run"
try:
    STEPS = max(0, min(200, int(os.environ.get("CANNED_STEPS") or 0)))
except ValueError:
    STEPS = 0
try:
    STRAY = max(0, min(5, int(os.environ.get("CANNED_STRAY") or 0)))
except ValueError:
    STRAY = 0
try:
    WINDOW = max(0, int(os.environ.get("CANNED_WINDOW") or 0))
except ValueError:
    WINDOW = 0
REPORTS = os.environ.get("CANNED_REPORTS", "").strip().lower()
DROP = os.environ.get("CANNED_DROP", "") == "1"
ALSO = []                                   # (name, window) of the models another program loaded
for entry in os.environ.get("CANNED_ALSO", "").split(","):
    name, _, window = entry.strip().rpartition(":")
    if name and window.isdigit():
        ALSO.append((name, int(window)))
served = 0                                  # calls handed out so far as steps of the longer job
noted = 0                                   # times it handed its notes over
strayed = 0                                 # times it called a command where it was asked for its notes
loaded = []                                 # the models that have had a chat request, in that order
requests_of = {}                            # how many chat requests each model has had
loaded_lock = threading.Lock()


def reported():
    """(name, window) of each model whose window it reports."""
    with loaded_lock:
        names = [MODEL] if REPORTS == "vllm" else list(loaded)
    return [(n, WINDOW) for n in names] + ALSO


def kept_for_window(req):
    """The messages a model server that drops the oldest ones keeps of this request: the system messages
    and the longest run of the newest that fits into the window, the newest message at the least."""
    msgs = req.get("messages") or []
    system = [m for m in msgs if m.get("role") == "system"]
    rest = [m for m in msgs if m.get("role") != "system"]
    start = max(0, len(rest) - 1)
    while start > 0 and size_of(req, system + rest[start - 1:]) <= WINDOW:
        start -= 1
    return system + rest[start:]


def size_of(req, messages):
    """The count of tokens of the request with these messages: a quarter of its bytes."""
    return len(json.dumps({**req, "messages": messages}, separators=(",", ":")).encode()) // 4


def pick_shell_tool(tools, command):
    """(name, arguments) for the offered tool that runs a shell command, or None."""
    best = None
    for tool in tools or []:
        fn = tool.get("function") or {}
        props = (fn.get("parameters") or {}).get("properties") or {}
        key = "command" if "command" in props else "cmd" if "cmd" in props else None
        if key and (best is None or fn.get("name") in SHELL_NAMES):
            best = (fn.get("name"), {key: command})
    return best


def pick_notes_tool(tools, notes, nxt):
    """(name, arguments) for the notes tool (a tool "notes" with the two fields "notes" and "next"),
    or None where the request does not offer it."""
    for tool in tools or []:
        fn = tool.get("function") or {}
        props = (fn.get("parameters") or {}).get("properties") or {}
        if fn.get("name") == "notes" and sorted(props) == ["next", "notes"]:
            return ("notes", {"notes": notes, "next": nxt})
    return None


def text_of(message):
    """The text of one message, whether its content is a string or a list of parts."""
    content = (message or {}).get("content")
    if not isinstance(content, str):
        content = " ".join(p.get("text", "") for p in content or [] if isinstance(p, dict) and isinstance(p.get("text"), str))
    return content


def notes_wait(req):
    """Where the conversation stands with a request for the notes. None: the newest message is no part
    of one. 0: the newest message is the request for the notes. N: the newest message is what came back
    for a call that was not run while that request stands, the Nth since it."""
    msgs = req.get("messages") or []
    if not msgs:
        return None
    if msgs[-1].get("role") == "user":
        return 0 if NOTES_MARK in text_of(msgs[-1]) else None
    if msgs[-1].get("role") != "tool" or REFUSED_MARK not in text_of(msgs[-1]):
        return None
    refused = 0
    for m in reversed(msgs):
        if m.get("role") == "user":
            break
        if m.get("role") == "tool" and REFUSED_MARK in text_of(m):
            refused += 1
    return refused


def answer_for(req):
    global served, noted, strayed
    tools = req.get("tools")
    if STEPS:
        if not tools:
            return {"text": "Canned model: %d of %d steps so far." % (served, STEPS)}
        wait = notes_wait(req)
        if wait is not None and wait < STRAY:        # asked for its notes, it goes on with its work instead
            strayed += 1
            return {"tool": pick_shell_tool(tools, STRAY_COMMAND) or ("bash", {"command": STRAY_COMMAND}),
                    "id": "call_canned_stray_%d" % strayed}
        if wait is not None:
            notes = "\n".join(["# Notes of the stand-in", "Done: %d of %d steps." % (served, STEPS), "## Found",
                               "- nothing, it does not read"])
            call = pick_notes_tool(tools, notes, "run step %d of %d" % (min(served + 1, STEPS), STEPS))
            if call:
                noted += 1
                return {"tool": call, "id": "call_canned_notes_%d" % noted}
        call = pick_shell_tool(tools, STEP_COMMAND) if served < STEPS else None
        if call:
            served += 1
            return {"tool": call, "id": "call_canned_%d" % served}
        return {"text": "Canned model: all %d steps are done." % STEPS}
    results = sum(1 for m in req.get("messages") or [] if m.get("role") == "tool")
    call = pick_shell_tool(tools, COMMAND) if results == 0 else None
    if call:
        return {"tool": call}
    return {"text": "Canned model: the tool ran. Done." if results else "Canned model answer."}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/")
        if path in ("/v1/models", "/models"):
            data = [{"id": MODEL, "object": "model", "created": 0, "owned_by": "canned"}]
            if WINDOW and REPORTS == "vllm":
                data = [{"id": n, "object": "model", "created": 0, "owned_by": "canned", "root": n, "max_model_len": w}
                        for n, w in reported()]
            elif WINDOW and REPORTS in ("router", "router-late"):
                # every model the router can start, each with the context it was trained for (which is not its
                # window), and the window it runs with (meta.n_ctx) only for a model that is loaded
                with loaded_lock:
                    late = {n for n in loaded if REPORTS == "router-late" and requests_of.get(n, 0) < 2}
                windows = {n: w for n, w in reported() if n not in late}
                data = [{"id": n, "aliases": [], "tags": [], "object": "model", "owned_by": "llamacpp", "created": 0,
                         "context_length": 262144, "status": {"value": "loaded" if n in windows else "unloaded"},
                         **({"meta": {"n_ctx": windows[n], "n_ctx_train": 262144}} if n in windows else {})}
                        for n in dict.fromkeys([MODEL] + [n for n, _ in reported()])]
            self.send_json(200, {"object": "list", "data": data})
        elif WINDOW and REPORTS in ("router", "router-late") and path == "/props":
            # the router answers for itself: no model, and so no window
            self.send_json(200, {"role": "router", "max_instances": 1, "models_autoload": True, "model_alias": "llama-server",
                                 "model_path": "none", "default_generation_settings": {"params": None, "n_ctx": 0}})
        elif WINDOW and REPORTS == "props" and path == "/props":
            self.send_json(200, {"default_generation_settings": {"n_ctx": WINDOW}, "total_slots": 1})
        elif WINDOW and REPORTS == "ps" and path == "/api/ps":
            self.send_json(200, {"models": [{"name": n, "model": n, "size": 0, "digest": "", "expires_at": "", "size_vram": 0,
                                             "context_length": w} for n, w in reported()]})
        elif WINDOW and REPORTS == "lmstudio" and path == "/api/v1/models":
            # a model that is not loaded lists the largest window it could take, which is not its window
            models = [{"type": "llm", "key": n, "loaded_instances": [{"id": n, "config": {"context_length": w}}],
                       "max_context_length": 262144} for n, w in reported()]
            self.send_json(200, {"models": models + [{"type": "llm", "key": "a-model-not-loaded", "loaded_instances": [],
                                                      "max_context_length": 262144}]})
        else:
            self.send_json(404, {"error": {"message": "canned model: no such path"}})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            req = json.loads(raw)
        except ValueError:
            self.send_json(400, {"error": {"message": "not JSON"}})
            return
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.strftime("%H:%M:%S"), "path": self.path, "body": req}) + "\n")
        if self.path.split("?")[0].rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
            self.send_json(404, {"error": {"message": "canned model: no such path"}})
            return
        ans = answer_for(req)
        model = req.get("model") or MODEL
        with loaded_lock:
            if model not in loaded:
                loaded.append(model)
            requests_of[model] = requests_of.get(model, 0) + 1
        prompt = max(1, len(raw) // 4)
        if WINDOW and DROP and prompt > WINDOW:
            prompt = size_of(req, kept_for_window(req))
        usage = {"prompt_tokens": prompt, "completion_tokens": 12, "total_tokens": prompt + 12}
        base = {"id": "chatcmpl-canned", "created": int(time.time()), "model": model}
        if "tool" in ans:
            name, args = ans["tool"]
            message = {"role": "assistant", "content": None, "tool_calls": [{
                "id": ans.get("id", "call_canned_1"), "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}
            finish = "tool_calls"
        else:
            message = {"role": "assistant", "content": ans["text"]}
            finish = "stop"
        # a thinking model sends its reasoning in this field; the stand-in sends some too, so that a
        # test shows what becomes of it
        message["reasoning_content"] = "Canned reasoning."
        if not req.get("stream"):
            self.send_json(200, {**base, "object": "chat.completion", "usage": usage, "choices": [
                {"index": 0, "message": message, "finish_reason": finish}]})
            return
        delta = dict(message)
        if "tool_calls" in delta:
            delta["tool_calls"] = [{"index": 0, **delta["tool_calls"][0]}]
        chunks = [
            {**base, "object": "chat.completion.chunk",
             "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
            {**base, "object": "chat.completion.chunk",
             "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]},
            {**base, "object": "chat.completion.chunk", "choices": [], "usage": usage},
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    print("canned model on %s:%d, log %s" % (ADDR, PORT, LOG), flush=True)
    try:
        Server((ADDR, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
