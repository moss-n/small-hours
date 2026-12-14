# Using Small Hours

This guide is for running a coding agent that uses the OpenAI Chat Completions API against an
OpenAI-compatible model server (such as llama.cpp's `llama-server` or Ollama) whose model has a small
context window. Small Hours needs Python 3.9 or later and nothing else: it uses the standard library
only, on Linux, macOS or Windows (tested on Linux and Windows; see the README's platform support).
Installed as a package (from its release on GitHub, with the line in the README's quick start), the
proxy is the command `small-hours` and the self-test the command `small-hours-try`; the files run the
same way with `python3 small_hours.py` and `python3 small_hours_try.py`.

This is the guide to the proxy. For OpenClaw there is also a plugin, which does the same inside
OpenClaw and needs neither the proxy nor Python: [openclaw-plugin/README.md](openclaw-plugin/README.md).
[SETUP.md](SETUP.md) takes every way of running Small Hours step by step, with a check for each
step.

## What it is

A model with a context window of 32,000 to 64,000 tokens fills it within ten minutes of real work.
Small Hours is a proxy that lets one session continue past that point, with the coding agent
unchanged. It sits between the agent and the model server. When the context reaches the token limit,
it asks the model for notes, in a request of its own that can be answered with nothing but the notes
and a next step. From then on it sends the model server the task, verbatim, and those notes in place
of the earlier history. The agent keeps sending its full history and is not told. The task is never
summarized: it goes back to the model word for word. What the model keeps of its own work is what
it wrote into its notes. A person, or a program, can follow each session as it runs and send it a
message, which the model receives with its next request and keeps across every clear.

This works only if four things are right. Four different parties do them, and only the first behaves
the same way every time:

| | What | Done by | The same every time? |
|---|---|---|---|
| **The mechanism** | Counting the context, estimating a request's tokens from its size before it is forwarded, requesting the notes as a call of its own tool, holding the agent's request while it does, putting the task and the notes in place of the earlier history, finding that position again in every request, capping tool results, holding the limit below the window the model server reports, making room when a request does not fit the window, keeping a waiting agent's stream open, keeping each session's state across a restart, forwarding only chat completions and the requests it is told to, writing each session's view and putting the messages sent to it into its requests | Small Hours (code) | Yes |
| **The setup** | The isolated environment the agent runs in, Small Hours between the agent and the model server, the limit, the agent's built-in compaction turned off, a limit on thinking | You, once per machine | Yes, once it is set |
| **The task prompt** | The session's first message: the whole job, its steps, and for each step a command that checks it | **Your assistant (or you), for every job** | No: it is judgment, and it decides whether the job goes well |
| **The work** | The changes, the notes, the moment it considers the job finished | The model | No |

Small Hours cannot make up for a badly written task prompt: it hands the same prompt back, verbatim,
after every clear. Most of this guide is therefore about the third row.

## 1. What Small Hours does, every time

None of this needs to be requested, and the task prompt should not mention it. Each point states
whether it is a guarantee (the code does it) or a hope (the model has to).

- **It forwards every chat request, and every response as it comes**, streamed or not, and reads
  from each response the token count the model server reports (prompt plus completion). When the
  agent streams without asking for the count, Small Hours asks for it, and removes the chunk that
  carries the count and no response before the stream reaches the agent: an agent that did not ask
  for such a chunk need not expect one. When no count comes, it estimates roughly (a quarter of the
  bytes of the request and the response), and the record says so. *Guarantee.*
- **The context counts as full when that count reaches the limit** (`SMALL_HOURS_LIMIT`), **and,
  before a request is forwarded, when its estimate reaches it.** The estimate converts the request's
  size in bytes into tokens at the ratio that the model server's count gave for the previous request
  of the same session; pictures are left out of the size, because a model counts a picture by its
  pixels, not its bytes. A response's count shows a full context only at the next request, one step
  later, and one step can add more tokens than the whole room between the limit and the window
  (several large tool results at once). The estimate finds the limit before that request is
  forwarded, while the notes still fit. Nothing happens to a response that crossed the limit.
  *Guarantee that the estimate is made and acted on. It is not a count: text that holds more tokens
  per byte than the session's earlier text (long runs of symbols, some scripts and languages) makes
  it come out low, and the response's count then finds the limit one request later. A session's
  first request has no estimate, since no count has come for it yet.*
- **The limit is held below the window the model server reports.** Once a model has answered,
  Small Hours asks the model server for that model's context window, where the server reports one:
  llama.cpp's server at `/props` (`n_ctx`), Ollama at `/api/ps` (`context_length`, the CONTEXT
  column of `ollama ps`), LM Studio at `/api/v1/models` (the `context_length` of a loaded instance),
  vLLM at `/v1/models` (`max_model_len`). Ollama and LM Studio report it only for a model that is
  loaded. So does llama.cpp's server in router mode (one server for several models, each loaded when
  a request names it): its `/props` answers for the router, with no window, and its `/v1/models`
  gives the window of a loaded model as `meta.n_ctx`. The `context_length` and `meta.n_ctx_train`
  listed there are the context the model was trained for, not the window it runs with, and are
  never taken. Where `SMALL_HOURS_LIMIT` is not set, each model's limit is three quarters of its own
  window. A limit that is set stays as it is below the window; at or above it, it is lowered to
  three quarters of the window for that model, and the console and the record say so. Without
  this, a model server that drops the oldest messages to make a request fit, as Ollama does without
  an error, would never let its count reach the limit, and the task would be the first message
  dropped. The lookups are read-only `GET` requests, made once per model (for the first 64 models)
  and not subject to `SMALL_HOURS_PASS`, which is for the agent's requests; they carry the agent's
  key where its request carried one, and the User-Agent `small-hours/` and the version.
  *Guarantee, where the server reports the window. As a second line, Small Hours watches for a sign
  of dropped messages: when a request grew by 2,000 bytes or more and the server counted no more
  tokens than for the request before, the console and the record (`count stopped`) say so, once per
  session, and nothing is changed. That is a heuristic, not a guarantee.*
- **At the limit, the notes come first.** Before the agent's request is forwarded, Small Hours sends
  one of its own: the conversation so far, one more message that asks for the notes, the `notes` tool
  as the only tool offered, a call of it required (`"tool_choice": "required"`), and thinking off
  (`chat_template_kwargs`). The agent's own limits on the length of a response (`max_tokens`,
  `max_completion_tokens`, `n_predict`) and its stop sequences (`stop`) are left out of that request:
  they are meant for the agent's responses, and notes cut off by them would look like notes cut off
  at the end of the window. The `notes` tool has two fields, both required: `notes` (at most 70
  lines: what is done and how it was checked, what was changed, what remains in order, what was
  found in the files read with file and lines, the commands needed, what did not work) and `next`
  (one line: the single next step). *Guarantee that the request is sent that way. That the response
  is that call is the model server's part: llama.cpp holds the model to a required call. Ollama
  (tested with version 0.40) accepts the request and holds the model to nothing, so there the notes
  are a hope, and the next point is what backs it up.*
- **The agent's request waits while the notes are requested.** If the response contains no call of
  the `notes` tool, the model is asked again, up to `SMALL_HOURS_TRIES` times (3). If it called
  another tool, that call is not executed (Small Hours executes nothing), and the next attempt shows
  the model its call with the result "Not run". After the last attempt Small Hours forwards the
  agent's request without a clear and asks again at the next request. A request for the notes that
  does not fit the window does not count as an attempt (see below). *Guarantee. In testing, the
  model called the tool at the first attempt every time, with llama.cpp and with Ollama.*
- **A streaming agent hears from Small Hours while it waits.** The notes take half a minute to
  several minutes, and the agent's request waits for them. When the agent asked for a streamed
  response, it receives a line every `SMALL_HOURS_KEEPALIVE` seconds (10) that event-stream readers
  skip (a comment, `: small-hours: ...`). The response's head (status 200) goes out with the first
  such line, which comes only after the agent has waited that long. An error after that can no
  longer be a status: it goes out as the stream's last event (`data: {"error": {...}}`), in the form
  OpenAI's API and llama.cpp's server use in the middle of a stream. *Guarantee for a streamed
  request. A request for a whole response waits in silence. Whether the lines reset the agent's own
  timeout depends on how the agent measures it: section 2 gives the settings for Pi and OpenCode.*
- **A request that does not fit the window is made to fit.** One step can take the history past the
  window: several large tool results at once. When the estimate finds the limit first, only the
  request for the notes can be affected; when it comes out low, or at a session's first request,
  the agent's request can be too. The model server then rejects the request as too long (llama.cpp's
  server answers 400 with `exceed_context_size_error`; servers modeled on OpenAI's API, vLLM among
  them, name `context_length_exceeded` or a "maximum context length"; LM Studio says that the model
  is loaded "with context length of only" so many tokens; or HTTP 413), or cuts the response off
  where the window ends (`finish_reason` `length`). Then:
  - The request for the notes is sent again, smaller, at most twice: first with every tool result cut
    to 2,000 characters; then with the session's first message, a line stating how many messages
    were left out, and the model's last three responses with the messages after each, their tool
    results cut to 600 characters. A form that would cut nothing more is skipped.
  - An agent request that is rejected as too long is not passed back to the agent while a clear can
    help (while there is more than one message to replace). Small Hours requests the notes, starting
    with the first smaller form, clears, and forwards the request again in its cleared form; the
    response to that goes to the agent as it comes. Any other error reaches the agent as the model
    server sent it.
  - When no notes come (even the smallest form does not fit, or the agent's request did not fit and
    the model did not write them), Small Hours clears without new notes. The message in place of the
    history then holds the task and, where there are any, the notes of an earlier clear with its
    number; it states that the work done since is in the files only, and that the model should find
    out from the files where the job stands.

  *Guarantee. That notes written from the last three responses, or no new notes, are enough to
  continue from is a hope: the files hold the work, the notes only what the model knew of it.*
- **Then the clear.** From that request on, the model server receives: the agent's own system
  message; one message that holds the task (the session's first message, verbatim, whatever its
  length), the notes, under "WHAT TO DO NOW" the `next` field, and last the messages sent with
  `small-hours tell` where there are any (below); and after it the agent's own messages from the
  point of the clear on, in their order and unchanged. *Guarantee.*
- **The agent is not told.** It keeps its full history and sends it with every request. Small Hours
  finds in each request the messages its one message replaces, by a fingerprint of each.
  *Guarantee.* An agent may change its history in three ways, and Small Hours handles each:
  - It changes the content of old messages (it empties old tool results or drops old thinking, as
    OpenCode does). The messages are the same ones in the same places, so the position holds.
  - It withdraws its last messages, or replaces them. The position moves back to where the two
    histories diverge, never into the middle of a tool call and its result.
  - Nothing beyond the first message is shared. The session starts afresh.

  The record says which of these happened, at every request.
- **Sessions are kept apart.** A session is identified by the text of its first message, by a header
  that names it where the agent sends one (`SMALL_HOURS_SESSION_HEADER`), and, among sessions that
  began with the same words, by the history each sent last. A request belongs to the session whose
  history it continues; one that continues none is a new session, and the others keep their notes
  and their position. Of sessions that began with the same first message, the 16 used most recently
  are kept, and 256 sessions in all; beyond that, the session used longest ago is dropped, with its
  state file, and starts afresh if it returns. *Guarantee, with one limit: two sessions whose
  histories are identical, tool call IDs included, cannot be told apart without the header.*
- **A person can follow a session and send it a message** (`SMALL_HOURS_LIVE`; section 5 shows the
  commands). Each session has a folder there, named as the record names the session (`conv`). Its
  `view.txt` grows as the session goes: the task, then for each request what the tools returned
  since the request before (a long result in part: its first 20 and last 10 lines, at most 2,000
  characters) and what the model writes as the model server streams it (its thinking, its text and
  its tool calls), and each clear with its notes. `small-hours tell` writes a message into the
  folder's `inbox`. Small Hours takes it at the session's next request and adds it after the last
  message of the agent's history (the result of the last tool call, as a rule), as a user message
  that begins `[A message from the user, sent while you were working:]`. From then on it stands at
  that place in every request, as if the agent had sent it, up to the next clear. Every clear hands
  over the messages sent in so far, verbatim and oldest first, at the end of its message, after the
  next step, with a line saying that they count over the next step where the two differ (the newest
  8,000 characters of them, with a line that says how many older ones were left out). The request
  for the notes tells the model that the messages come back after the clear, and that its next step
  must not go against them. They stand last, so that they are what the model reads just before it
  acts. When the agent takes back the message after which
  one stood, the message moves to the end of the history. The agent is not told: its own history
  never holds such a message, and nothing it receives does. A session that starts afresh (above)
  starts without them. Where no message is sent, every request goes on as it would without this.
  *Guarantee that a message reaches the model with the next request and is handed over at every
  clear. That the model does what it says is a hope.*
- **Tool results are capped.** A tool result longer than `SMALL_HOURS_RESULT_CHARS` characters
  (12,000) is forwarded as its beginning (six tenths) and its end (three tenths), cut at line ends
  where there are any. A line in between states how many characters were left out and, where the cut
  fell on line ends, which lines of the result they were; a last line says how to retrieve the part
  that is needed (a narrower command, or a read of only those lines). The cut is the same at every
  request, so the model server has nothing to read again because of it. The agent keeps the full
  result. Only messages of the role `tool` are cut: an agent that hands back what a tool read in a
  message of the user's gets no cap. *Guarantee. That the model then retrieves the part it needs is
  a hope: in testing it did.*
- **What it knows of a session survives a restart.** The position, the notes and the counts are
  written to a file of the session's own in `SMALL_HOURS_STATE` after every request and every clear,
  completely or not at all, and read back at startup. After a restart in the middle of a job, the
  agent's next request finds its position and continues cleared, with the notes written before.
  Only one Small Hours can use a state folder at a time: it holds a lock on the file `lock` in it
  while it runs, and a second one exits at startup with a message that names `SMALL_HOURS_LOG` and
  `SMALL_HOURS_STATE`. *Guarantee, where the folder survives the restart too.*
- **A conversation that a clear cannot help is left alone.** If the session's first request reaches
  the limit by itself, or a request reaches the limit again right after a clear, a clear frees too
  little and the next one would follow at once. Such a conversation continues as it would without
  Small Hours, and the record says so. *Guarantee.*
- **Only chat completions, and the requests it is told to, are forwarded** (`SMALL_HOURS_PASS`). By
  default the other requests forwarded are the model list (`GET /v1/models`, `GET /models`) and
  llama.cpp's `GET /props` and `GET /health`. The method and the path are compared whole, the path
  without its query, so `/v1/models/../api/pull` is not `/v1/models`. Any other request gets a 404
  with a message that names the setting, and the record gets a `not passed on` line. What is listed
  is forwarded unchanged. So is a request to the chat path that Small Hours does not manage (its body
  is not a JSON object, it has no list of messages, a message or its `stream_options` or
  `chat_template_kwargs` is not an object, or it holds no user message): the model server says what
  is wrong with it, and the record gets a `not managed` line. *Guarantee.*
- **Broken connections are told apart.** When the model server does not answer, or breaks off a
  response, the agent gets a 502; when part of the response has already reached it, a stream ends
  with an error event, and a response that is not a stream ends where it broke off. The record says
  `broken`. When the agent hangs up before its response is complete, Small Hours stops reading the
  response, so the model server can stop generating it, and the record says `agent gone`; where the
  agent hung up while the notes were being written, the notes and the clear are kept. A connection
  that stays silent for five minutes while its request is read is dropped. A fault of Small Hours'
  own gets a 500 with a message, a line in the record (`error`) and a traceback on the console, and
  Small Hours carries on. *Guarantee.*
- **It checks its settings at startup.** Each setting is an environment variable and an option of
  the command line (section 2); where both are given, the option wins. A value it cannot read (a
  port out of range, a limit that is not a number, `https://` in `SMALL_HOURS_UPSTREAM`) stops it,
  with one line per setting that names the option or the variable and says what the value must be,
  before anything is written. An empty value, or one of spaces only, leaves a setting at its
  default, except for `SMALL_HOURS_PASS` and `SMALL_HOURS_SESSION_HEADER`, where it means none.
  While it runs, its port is its own: on Windows no other program can listen on it beside Small
  Hours, and a second Small Hours on the same port exits at startup with a message that names
  `SMALL_HOURS_PORT`. A restart can take the port again at once. *Guarantee.*
- **It executes nothing and opens no files but its record, its state folder and its live folder.**
  It talks to one address, the model server, with the agent's requests and its own: the requests for
  the notes and the lookups of the context window (above). The agent's own key for that server (the
  `Authorization` header) is passed on, and never written to the record, the state files or the
  views. A record, state file, view or message it creates is readable by its owner only, and so are
  the folders of the live folder (where the system has such permissions); by default all of them
  lie in a folder of the user's own, outside any project (section 5). Of the live folder it reads
  the inboxes only. *Guarantee.*
- **Every decision goes into the record**, one line of JSON per event, and each clear, each refusal
  of the model server, each change of the limit and each warning also onto the console, as one line
  without the notes (section 5).

What remains the model's: what it writes in the notes. *A hope, and the one the method rests on.*

## 2. What you set, once

### Deployment: an isolated environment

Small Hours removes the point at which a full context window used to stop an agent: an agent with
shell access can run for hours without supervision. Small Hours changes what the model receives, not
what the agent can do. Run the agent in an isolated environment: a container or a virtual machine
that holds the workspace (the job's files, such as a copy of a repository) and nothing else, with no
credentials, and with everything the job needs installed beforehand. What remains to decide is what
the environment can reach. There are two deployments; the first is recommended.

**Recommended: everything inside the environment, no network access.** The model server runs inside
the environment with the GPU assigned to it, and nothing inside the environment can reach anything
outside it. Whatever the agent does is confined to the workspace.

- With Docker: run the agent, Small Hours and the model server in separate containers, attached only
  to one network created with `internal: true` in Compose (or `docker network create --internal`).
  Containers on an internal network reach each other by name and nothing else. Separate containers
  keep the agent from stopping or modifying Small Hours or the model server, and from reading the
  record. Mount nothing from the host into the agent's container except the workspace: no Docker
  socket, and no privileged mode.
- Give the model server's container the GPU as the container runtime documents it (for NVIDIA with
  Docker: `--gpus all`, which needs the NVIDIA Container Toolkit on Linux, or Docker Desktop with
  the WSL 2 backend on Windows), and mount the model file read-only. llama.cpp publishes a server
  image with CUDA, `ghcr.io/ggml-org/llama.cpp:server-cuda`. With Ollama, pull the model before the
  environment is isolated.
- In Small Hours' container, set `SMALL_HOURS_UPSTREAM` to the model server's container name and
  port, `SMALL_HOURS_ADDR=0.0.0.0` (Small Hours then listens on the internal network; publish no
  port), and `SMALL_HOURS_LOG` to a path on a volume that the agent's container does not mount; the
  state folder goes beside it, so that a recreated container still finds every session. The agent's
  endpoint is `http://<Small Hours container>:8098/v1`.
- A virtual machine isolates more strongly than a container, but needs the GPU passed through to it
  (PCI passthrough). A container is the simpler route to this deployment.
- Verify the isolation from the agent's container: an external host name does not resolve, an
  external address does not answer, and Small Hours does
  (`curl http://<Small Hours container>:8098/v1/models`). Verified with Docker 28.5: on an internal
  network, external names did not resolve, and neither external addresses nor the host answered.

**Alternative: the model server outside the environment, reachable alone.** For a model server that
cannot run inside the environment: on a host whose GPU the environment cannot use, or on macOS,
where Docker containers cannot use the GPU.

- With Docker on the model server's host: attach the agent's container to an internal network only.
  Attach Small Hours' container to that network and to a second network from which it can reach the
  host: `SMALL_HOURS_UPSTREAM=host.docker.internal:8080` with Docker Desktop (with Docker Engine on
  Linux, add `--add-host=host.docker.internal:host-gateway`, and have the model server listen on an
  address the containers can reach), `SMALL_HOURS_ADDR=0.0.0.0`, no published port. Small Hours is
  then the environment's only route out, and it connects to one address only.
- With a virtual machine: a firewall rule on the hypervisor host lets the virtual machine reach the
  model server's address and port, and drops all other traffic.
- **Keep the rest of the model server's API out of reach.** A model server's API does more than
  chat. Ollama's, for example, downloads and uploads models on request (`/api/pull`, `/api/push`),
  from and to whichever registry the model name designates, so a request from inside the environment
  could reach any server. Where Small Hours is the environment's only route to the model server (the
  Docker setup above), its list of what passes (`SMALL_HOURS_PASS`) is the filter: by default
  nothing goes through but chat completions, the model list and llama.cpp's `/props` and `/health`,
  all of them requests that change nothing. Where the environment can reach the model server's port
  itself (the virtual machine above), the agent can go around Small Hours: put a filter in front of
  the model server that admits chat completion requests only, such as a reverse proxy that forwards
  `POST /v1/chat/completions` alone (then set `SMALL_HOURS_LIMIT`, since Small Hours cannot ask the
  server for its context window through such a filter, unless it also lets through the one `GET`
  request where the server reports it, section 1; if the agent requests the model list, also allow
  `GET /v1/models`), or use the recommended deployment. The tested configuration (README) uses this
  deployment, behind such a filter.

**Without an isolated environment: supervise the job.** Small Hours works the same way on an
ordinary machine, where the agent has that machine's files and network, and then nothing restricts
the agent but the person watching it. Do not leave such a job running unattended.

### The settings

Each of Small Hours' settings is an option of the command line and an environment variable:
`--limit 49152` and `SMALL_HOURS_LIMIT=49152` are the same, and where both are given, the option
wins. `small-hours --help` lists each with its default. The table also covers what to set in the
agent and the model server; the folder `examples/` holds complete configuration files for Pi and
OpenCode that do so.

| Setting | Value | Why |
|---|---|---|
| Where Small Hours runs | Inside the isolated environment, beside the agent: in a container of its own, or under a user account of its own (above). `small-hours`, or `python3 -I small_hours.py`, with its settings as options or in the environment | The agent can then neither read the record nor stop or modify Small Hours. In the tested configuration it ran as a service inside the agent's virtual machine, under a different user account from the agent's. Run one Small Hours per record: a second one with the same record (and so the same state folder) does not start. |
| `SMALL_HOURS_UPSTREAM`, `--upstream` | `host:port` of the model server; `127.0.0.1:8080`, where llama.cpp's server listens by default, when not set | Plain HTTP, one address. `http://` before it and a slash after it are accepted; `https://` and a path are not. Small Hours forwards each request to the path the agent used. Ollama listens on port 11434. |
| The agent's endpoint | `http://127.0.0.1:8098/v1` (or whatever path it had), in place of the model server's | Pi: `baseUrl` of the provider in `~/.pi/agent/models.json`. OpenCode 2.3.2: `baseURL` in the provider's `settings` in `opencode.json`. OpenClaw 2026.10.10: `baseUrl` of a provider under `models.providers`. Check the names against your version; `examples/` has the files whole. |
| `SMALL_HOURS_LIMIT`, `--limit` | **The context window the model server really has, minus room for one more response and for the request for the notes.** For a window of 65,536: 49,152. When not set, Small Hours asks the model server for its window at startup and takes three quarters of it, and once a model has answered, three quarters of that model's own window (section 1). llama.cpp's server, Ollama, LM Studio and vLLM report their window; Ollama and LM Studio only while a model is loaded, so start Small Hours after the model is loaded, or set the limit. In front of llama.cpp's server in router mode, Small Hours starts with no model loaded too, and each model's limit comes after its first response: until then a session is cleared only where the model server turns a request down for want of room. A server that reports none needs the number from you, and Small Hours does not start without it. A limit that is set is checked against the window too: at or above it, it is lowered to three quarters of it. | Before the request that reaches the limit is forwarded, one more is sent (the notes), which holds the whole context, the instruction and the notes' response: the limit leaves room for that. At 49,152 the largest such request took about 54,600 tokens with its response. Do not set it lower than necessary: every clear costs a request for the notes, a minute or more, and at half that limit the same job was cleared four times as often. There is no built-in number: a limit above the real window would mean that no clear ever happens, and nothing would say so. Hence the check against the window the server reports, and the warning where it reports none (section 1). |
| The agent's built-in compaction | **Off.** Pi 1.6.0: `"compaction": {"enabled": false}` in `~/.pi/agent/settings.json`. OpenCode 2.3.2: `"compaction": {"auto": false, "background": false}`. OpenClaw 2026.10.10: `"compaction": {"enabled": false}` under `agents.defaults`, which is not enough by itself: see "The window the agent is told" | The agent's summary is a request with another first message, which Small Hours takes for another conversation. And an agent that compacts at about Small Hours' limit gets there first: Pi compacts at its window minus 16,384, which is 49,152 at 65,536. |
| The agent's timeouts | Longer than the notes take: half an hour in the tested configuration. Pi 1.6.0: `"httpIdleTimeoutMs": 1800000` in `~/.pi/agent/settings.json`. OpenCode 2.3.2: `"headerTimeout": 1800000` and `"chunkTimeout": 1800000` in the provider's `settings` in `opencode.json` (milliseconds). OpenClaw 2026.10.10: `"timeoutSeconds": 1800` in the provider (seconds) | The agent's request waits while the notes are written. Whether the keep-alive lines reset an agent's timeout depends on whether it counts bytes or only whole events; a request for a whole response receives no lines at all. A timeout longer than the notes take works either way. |
| The window the agent is told | What the model server has. Leave it. **OpenClaw is the exception:** tell it a window that its own count never reaches (`"contextWindow": 1000000000` in the example file) | With its compaction off, the agent's own history grows far past that window and it keeps sending it: Pi 1.6.0 and OpenCode 2.3.2 both did, up to 1.5 million bytes per request. An agent that refuses to send more than the window it believes in would stop there; that is not tested. OpenClaw 2026.10.10 counts its history itself, and when its count passes the window it was told, it compacts that history by itself, with its compaction off too: Small Hours then hands OpenClaw's summary on as the task. Told a window it never reaches, it sends its whole history as the others do (run against a stand-in for the model, not with a model). |
| `SMALL_HOURS_RESULT_CHARS`, `--result-chars` | 12,000 by default. `0` turns the cap off. | One tool result larger than the room left ends a session at the model server. 12,000 characters are about 3,500 tokens. |
| A limit on thinking, if the model thinks | 2,048 tokens per response, with a sentence inserted where the thinking is cut. Every tested run used it (llama.cpp, `LLAMA_ARG_THINK_BUDGET=2048` and `LLAMA_ARG_THINK_BUDGET_MESSAGE`). | A small model reasons at length, and the agent sends earlier thinking back: about a quarter of a full context was the model's own earlier thinking. A recommendation, not a requirement of Small Hours. |
| A model server that acts on `"tool_choice": "required"` and `chat_template_kwargs` | llama.cpp started with `--jinja` acts on both. Ollama (0.40) accepts both and acts on neither. | The first makes the response to the request for the notes the notes and nothing else. The second turns thinking off for that one request. Where the server acts on neither, the model is asked but not held, and it thinks before it writes its notes; in a short test with Ollama and a model of 9 billion parameters the notes still came at the first attempt every time. A server that rejects such a request outright is not tested. `small-hours-try` shows within a minute or two how your server and model do (section 5). |
| `SMALL_HOURS_ADDR`, `--addr` | `127.0.0.1`, beside the agent. In a container of its own: `0.0.0.0`, on the environment's internal network, with no port published | Small Hours has no authentication of its own. Any client that reaches its port reaches the model server through it. |
| `SMALL_HOURS_PORT`, `--port` | `8098` by default | The port Small Hours listens on. While it runs, the port is its own (section 1). |
| `SMALL_HOURS_PASS`, `--pass` | Leave it, unless the agent needs another of the model server's requests | What is forwarded unchanged besides chat completions: entries separated by commas, each a path with `GET` or `POST` before it (`GET` when none is given). The default is `GET /v1/models, GET /models, GET /props, GET /health`. A list of your own replaces it, so include again those you still need. `*` forwards every GET and POST request; an empty value, none. When an agent stops on a 404 that names this setting, the record's `not passed on` line says which request it was; add it only if it changes nothing on the model server. |
| `SMALL_HOURS_LOG`, `--log` | Leave it, or a file outside the workspace | When not set, the record goes to `small-hours/small-hours.jsonl` under `$XDG_STATE_HOME` (default `~/.local/state`) on Linux and macOS, and under `%LOCALAPPDATA%` on Windows: on Linux and macOS in a folder with mode 0700 and a file with mode 0600, on Windows with the permissions of `%LOCALAPPDATA%` (by default the user account and the system's administrators). It holds the notes verbatim, and the notes quote what the model read: inside the project the agent could read it, and one `git add -A` would publish it. |
| `SMALL_HOURS_STATE`, `--state` | Leave it: the folder `small-hours-sessions` beside the record. `off` keeps no state | A file per session, written after every request and every clear and read back at startup, so that a restart loses no session's position or notes. Like the record, the files hold the notes verbatim, and each session's first message too: keep them where the agent cannot read them. On Linux and macOS the folder gets mode 0700 and the files 0600. A file unused for 30 days is deleted at startup. |
| `SMALL_HOURS_LIVE`, `--live` | Leave it: the folder `small-hours-live` beside the record. `off` writes no view and takes no messages | A folder per session, with its view (`view.txt`) and its inbox (`inbox/`). `small-hours watch` and `small-hours tell` find it the way Small Hours does: run them where it runs, with the same `SMALL_HOURS_LOG` or `SMALL_HOURS_LIVE` in the environment, or give them `--live FOLDER` (for a Small Hours started with `--log` or `--live`, always). A view holds what the tools returned and what the model wrote, and an inbox steers its session: keep the folder where the agent can neither read nor write it. On Linux and macOS its folders get mode 0700 and its files 0600. A session's folder unused for 30 days is deleted at startup. |
| `SMALL_HOURS_KEEPALIVE`, `--keepalive` | 10 by default. `0` sends none | Seconds between the lines a streaming agent receives while its request waits for the notes. An agent whose event-stream reader does not skip comment lines (lines that begin with a colon) needs `0`, and then a timeout longer than the notes take. |
| `SMALL_HOURS_SESSION_HEADER`, `--session-header` | Leave it, unless two sessions at once may begin with the same first message | Small Hours reads the header `X-Small-Hours-Session` where a request carries one: requests with different values never share a context. Where the agent can be set to send a header of its own (look for headers in its provider settings), give each job its own value. Where a front end already sends a header that names its chat, put that header's name here. An empty value reads none. |
| `SMALL_HOURS_TRIES`, `--tries` | 3 by default | Attempts to obtain the notes before the agent's request is forwarded without a clear. A request for the notes that does not fit the window does not count: it is sent again smaller. |
| `SMALL_HOURS_TIMEOUT`, `--timeout` | 1800 by default | Seconds to wait for the model server, per request. |
| `SMALL_HOURS_ALWAYS`, `--always` | 0 by default | `1` clears at every request, whatever the count: for testing only. |

**A restart of Small Hours while a session runs is harmless, where its state folder survives it.**
What Small Hours knows of a session (the position, the notes) is in its state folder as well as in
memory, and the agent's next request after a restart continues where it stood. Without the folder
(`SMALL_HOURS_STATE=off`, or a container recreated without a volume for it) the agent's full history
goes to the model server; where it is longer than the window, the server rejects it, and Small Hours
clears with notes written from the session's first message and the model's last three responses
alone (section 1). The job continues, with less to go on. Two sessions that begin with the same
first message can run through one Small Hours at the same time: they are told apart by what each
sent last. Only two whose histories are identical, tool call IDs included (a model server that
numbers calls the same way every time, a model that responds the same way), need the header.

## 3. What your assistant writes: the task prompt

This is the part that differs for every job, and where a job succeeds or fails. Give the assistant
that writes your jobs this section as it is.

**The task prompt is the whole job.** It is all the agent knows at the start, and all it has again
after every clear, besides its own notes. What you type later in the same session is not carried
across clears.

| It must contain | Why | How to test it before the job |
|---|---|---|
| **What the project is**, in five lines | The model has never seen your project. | Read it as someone who knows nothing else. |
| **The rules, numbered**: what it may change, what it must not touch, what it may use | After a clear, a rule that was only implied is gone. | Each rule is one sentence that can be kept or broken. |
| **The exact commands**: how to run the project, how to run its tests, with paths | A small model guesses commands badly and loses minutes on each guess. | Run every command yourself, once, as written. |
| **The job divided into steps, in a fixed order.** Each step is small enough to finish within one context window: read one module, write one file. | A step is where the agent can lose its context and still know where it is. A step that needs more reading than the window holds is never finished. | For each step, add up what must be read. 1,000 lines are about 14,000 tokens, a third of the room a limit of 49,152 leaves after a clear. A step that needs much more reading than that should be split. |
| **For every step, one command that says whether it is done.** It prints one line: `clean`, or `NOT DONE:` and the reason. | The model's own claim does not count, least of all after a clear, when it does not remember what it did. The command's output is the only correction it gets. | Run it on the work as it is now: it must print `NOT DONE`. Do one step by hand: it must print `clean`. Ask what the cheapest way to make it print `clean` without doing the work would be, and close that gap. |
| **How to find its position**: "take the first step whose check does not print `clean`; run the check to find out, do not guess" | This sentence is what carries the job across a clear and across a new session. | Run the checks in order yourself: the first that fails is where it would start. |
| **When it is finished, and that it must not stop before**: "you are finished only when all N checks print `clean`; do not stop between steps and do not ask whether to continue, nobody answers" | A small model stops early and reports success. | It names a state that a command can show, not a feeling. |
| **How to read**: "read a file in pieces of at most 200 lines, and only what the current step needs" | Small Hours caps a long tool result anyway; a model told this reads to the point, and Small Hours does not tell it what it read before a clear. | |
| **What you decided at every fork** | The agent cannot ask. An open choice is made differently after each clear. | Look for "or", "if needed", "as appropriate" in your text. |
| **Nothing about notes, memory or clearing** | Small Hours asks for the notes in its own words at the right moment. A task prompt that also talks about notes can contradict it. | Search your text for "note" and "memory". |

**The checks define "done".** The model stops when the checks say it is done, as it is told to. In
the tested long job (README), a step's check required tests that fail when the module does nothing.
The model wrote tests that pass that check and stopped when all twelve checks were clean, with more
than a third of its time unused. Nothing had told it that sharper tests were wanted. What you want of
the work has to be in a command the agent can run; otherwise it is a hope.

**Keep it short.** The whole task prompt is sent again at every clear, so its size is what every
clear costs of the window. A task prompt for twelve steps fits in 14,000 characters, under a tenth of
a limit of 49,152 tokens.

**A skeleton:**

```
# Task: <one line>

<What the thing is and what is to be made, in five lines.>

You are alone with this for several hours. Nobody answers questions; decide, and say why in a comment.

## The rules
1. <What may be changed, and that everything else stays as it is.>
2. <What may be used: languages, libraries, no network.>
...

## What you need to know
- <The exact command that runs one file, and the one that runs all.>
- A step's check is one command, given with the step. It prints `clean: ...` when the step is
  right and `NOT DONE: ...` with the reason when it is not.
- Read a file in pieces of at most 200 lines, and only what the step you are on needs.

## How to work: one session, the steps in order
Take the steps in order, the first one that is not done first (a step is done when its check
prints `clean`; run the check to find out, do not guess). For each step: <read, write, run the
check until it prints `clean`, run everything once>, and go straight on to the next step.
Do not stop between steps and do not ask whether to go on: nobody will answer. You are finished
only when all <N> checks print `clean`. Then run them once more, say in a few lines what you
did, and stop.

## The <N> steps
1. <What to make, from what, and what it must cover.>
   Check: `<the one command>`
2. ...
```

**About the checks.** A check is a program, and writing it is where the judgment goes. A good one
fails on the work as it is, passes on finished work, cannot be satisfied by a trick (an empty file,
a test that asserts nothing), and prints why it fails.

## 4. What it does not do

- **It runs no checks.** It does not know whether the work is right. The commands in the task prompt
  tell the agent; run them yourself afterwards, and keep checks the agent never saw for your own
  review.
- **It does not restart a model that has stopped.** If the agent stops early, start a new session in
  the same folder with the same task prompt: the checks tell it where it is.
- **It keeps nothing of the conversation.** After a clear the details are gone. What the agent did
  not put in its notes or in a file, it no longer has.
- **It carries only the task prompt, and the messages sent with `small-hours tell`, across clears.**
  It is made for one-shot jobs. What you type into the agent later in the same session reaches the
  model once, and no code carries it across a clear: the model is told to put it in its notes, and
  that is a hope, not a guarantee. To correct a running job, use `small-hours tell` (section 5).
- **It does not interrupt the model.** A message sent with `small-hours tell` waits for the agent's
  next request: the response being written, and the command the agent runs, finish first. A
  session whose agent has stopped takes in no more messages.
- **It does not make the notes good.** That they are written is the code's part; how good they are
  shows only in what the agent does next. They cannot come without a next step (both fields are
  required); whether it is the right one is the model's choice.
- **It does not tell the agent what it read before.** After a clear the agent reads files again: in
  the tested long jobs it read most of its files more than once.
- **It does not stop a session that goes in circles.** A session that keeps reading the same files
  runs until its time is up or you stop it. The view shows it, and a message can turn it (section
  5); nothing does either by itself.
- **It does nothing about pictures.** A picture a tool returns stays in the requests until the next
  clear. The estimate leaves pictures out, so a picture's tokens reach it only through the next
  count: a request that adds a large picture can pass the limit before the context counts as full.
- **It does not rescue a response cut off at the end of the window.** It acts on a rejection. An
  agent request that fits the window but leaves too little room for the response gets a response cut
  off where the window ends, and that reaches the agent as it is; what the agent does then is up to
  the agent. The context counts as full after it, so the next request asks for the notes.
- **It handles the Chat Completions API only.** Requests in another format (`/v1/responses`,
  another vendor's messages API) get no memory management. By default they are refused, like every
  other request to the model server's API that `SMALL_HOURS_PASS` does not list (section 1); listed,
  they are forwarded unchanged.
- **It does not limit how long a command may take**, or anything else the agent may do. It is not a
  safety measure. For a job of several hours with nobody watching, run the agent in an isolated
  environment (section 2, "Deployment"); without one, supervise it.
- **It keeps no secrets.** The record holds the model's notes verbatim, and with them whatever the
  model took from the files it read; the state files hold the notes too, and each session's first
  message; the views hold what the tools returned and what the model wrote. That is why by default
  all of them lie outside the workspace and, on Linux and macOS, only their owner can read them.
  Treat them like the work itself.
- **It does not trim the record or the views.** The record grows by a line per event for as long as
  Small Hours runs, and a view for as long as its session does. Small Hours opens the record only
  for the moment of each write, and a view only while a request of its session is served, so either
  can be moved or deleted at any time: what comes next starts a new file.

## 5. How to see that it works

At startup, Small Hours prints one line: its version, where it listens, the model server, the limit,
the cap on tool results, what it forwards besides chat completions, its record, its state folder and
its live folder.
While it runs, it prints a line for each clear (the session, the clear's number, and how many
messages and tokens it replaced), each refusal of the model server (in the server's words, at most
200 characters), each change of a model's limit, and each warning: notes that did not come, a
session left alone, a count that stopped growing. It never prints the notes, which quote what the
model read. Then read the record: by default `$XDG_STATE_HOME/small-hours/small-hours.jsonl` on
Linux and macOS (`~/.local/state/...` when `XDG_STATE_HOME` is not set),
`%LOCALAPPDATA%\small-hours\small-hours.jsonl` on Windows, or the file `SMALL_HOURS_LOG` names.
Every line has the time (`t`: ISO 8601 with the offset from UTC, such as
`2026-12-08T18:57:13-05:00`), the kind of event (`event`) and, for a session's events, a short name
of the session (`conv`). A second session that began with the same first message has the same name
followed by `-2`, and so on.

| Line | Means | Look for |
|---|---|---|
| `start` | Small Hours started, with its version and its settings. | `limit`, `result_chars` and `pass` are what you meant to set. `limit_from` says where the limit came from: `SMALL_HOURS_LIMIT`, `--limit`, or the window the model server reported (`window`, and `window_at`: where it was read). `limit` is null in front of llama.cpp's server in router mode with no model loaded: each model's limit comes once it has answered. A model's own limit can differ: see `window`. `state` is the state folder, or `off`, and `live` the live folder, or `off`; `keepalive` and `timeout` are in seconds. |
| `state` | The sessions read back from the state folder at startup. | `restored`: how many; after a restart in the middle of a job, at least the one that was running. `deleted`: files unused for 30 days, pieces of files whose writing never finished, and sessions beyond the number kept (section 1). |
| `state unreadable` | A file in the state folder that is not a session state Small Hours can read. | `file` and `why`. It is left where it is; the session it stood for starts afresh. |
| `state not saved` | A session's state could not be written. | `why`: a full disk, or a folder whose permissions changed. The session continues; a restart before its next request would not find its position. |
| `window` | Small Hours asked the model server for a model's context window, after the model's first response. Once per model; where no limit is set and the server reported no window for the model, it is asked again after each response until it does, and the record has a second line then. | `model`, `window` and `limit`: the limit that model's sessions get. `at` is where the server reported the window; where it reported none, `window` is null and `why` says why not, and with no limit set `limit` is null as well. `was` appears where the limit changed: a limit set at or above the window was lowered, or, with none set, the model's own window gave another limit than the one at startup. |
| `live` | The live folder, at startup. | `deleted`: the folders of sessions unused for 30 days. |
| `live not kept` | A session's folder in the live folder could not be made. | `why`. The session continues without a view, and takes no messages. |
| `told` | A message sent with `small-hours tell` went into the session. | `text` holds it verbatim, `id` is its number in the session, `n` the request it went in with. `cut_from`: it was longer than 4,000 characters and was cut there. |
| `told moved` | The agent took back the message after which a message sent in stood. | It now stands at the end of the history (`to`). |
| `told empty` | A file in the inbox held nothing but spaces. | It was removed. |
| `told not removed` | A message went into the session, but its file could not be removed from the inbox. | `why`. It does not go in twice: the session's state names its file. |
| `request` | One request of the agent was forwarded and answered. | `status` 200. `tokens`: the context after the response. `messages` and `bytes_in` grow for the whole session (the agent's own history); `sent_messages` and `bytes_sent` drop at every clear. `full: true` means the notes are requested at the next request. `estimate`: the tokens estimated from the request's size before it was forwarded (none on a session's first request); `prompt`: what the model server counted for the request that was sent. Where nothing was cleared at that request, the two can be compared: that is how close the estimate comes with your model. `keepalive`: how many keep-alive lines the agent received while it waited. `usage_dropped`: the chunk with only the count was withheld from an agent that did not ask for it. `error_in_stream`: an error that reached the agent as the stream's last event, in the model server's words. `told_new`: messages sent in that went into the session with this request; `told_in`: messages sent in that the request carried as messages of their own (none after a clear, whose handoff holds them). |
| `request` with `place` | How the position of the last clear was found in the agent's history. | `nothing replaced yet` before the first clear, `found` after it. `found (N of the M messages replaced had changed their content)` is an agent that prunes its history: harmless. **`moved back`** or **`began again`** means the agent changed its history itself: its built-in compaction is probably still on. |
| `request` with `cleared` | The notes were requested at this request. | `full_by` says what found the full context: `estimate` (the request's size, before it was forwarded) or `count` (the previous response). `true`: the context was cleared, with new notes or without them (the `clear` line says which). `false` means the attempts brought no notes: read the `notes` lines before it. |
| `request` with `refused` | The model server rejected the agent's request. | `room: true`: it did not fit the window; the notes were requested, the context cleared (`cleared: true`), the request sent again, and `status` is what came back then. `room: false`: another error, which reached the agent as it came; `error` holds the model server's words. |
| `notes` | One attempt at the request for the notes. | `ok: true` at `try` 1. With `ok: false`, `called` names what the model called instead and `finish` how its response ended. `room: true` marks a request that did not fit the window (`error`: the model server's words); `cut` 1 or 2 is a smaller form of it (section 1). `secs` is what a clear costs: half a minute to two minutes in the tested configuration (README). |
| `clear` | The context was cleared. | `tokens_before` is the last count before it: below the limit where the estimate found the full context (the request's own size was over it) or where a single step took the history past the window, a little over it where the count found it. `handoff_chars` is the size of what went in its place, the task and the notes. `notes` holds the notes themselves. `fresh_notes: false` is a clear without new notes: `why` says why, `notes_from_clear` which clear's notes went with it. Many of these mean that single steps add more than the window holds. `told_handed_over`: the messages sent in that the handoff carries; `told_left_out`: older ones left out for room. |
| `cap` | A tool result was cut, once per result. | `chars` is what the tool returned, `kept` what was forwarded. Many of these: the task prompt should tell the agent to read in pieces. |
| `left alone` | A clear could not help this conversation, and it continues without Small Hours' memory management. | It should not appear. `why` says which case: the task prompt is too large for the limit, or the task and the notes fill the context by themselves. |
| `count stopped` | A request grew by 2,000 bytes or more, and the model server counted no more tokens than for the request before: it may be dropping the oldest messages to make the request fit. Once per session; nothing is changed. | `bytes_before` and `bytes`, `prompt_before` and `prompt`, and `limit`. Set the limit to about three quarters of the window the server really has. |
| `broken` | The model server did not answer a request, or broke off its response. | `why` names the error. The agent got a 502, or, where part of the response had reached it, an error at the end of the stream or a response that ends where it broke off. |
| `agent gone` | The agent hung up before its response was complete: it gave up, or it was stopped. | `why` names the error. Many of these: the agent's timeout is shorter than the notes take (section 2). |
| `error` | A fault of Small Hours' own while it served a request. | `why` names it; the agent got a 500, and the console shows the traceback. It should not appear: please report it, with the traceback. |
| `not managed` | A request to the chat path that Small Hours forwarded unchanged, without memory management. | `why` says what it lacked. An agent that sends only such requests gets no clears. |
| `not passed on` | A request other than a chat completion that `SMALL_HOURS_PASS` does not list; it got a 404. | `method` and `path` say which. An agent that requests something at startup and stops when refused needs it listed. |
| No `clear` after a long session | The context never reached the limit, or the agent is not talking to Small Hours. | Any `request` lines at all? Then compare `tokens` with `limit`. None: check the endpoint the agent was given. |

Before you set anything up, the self-test `small-hours-try` (the file `small_hours_try.py`) shows
whether your model server and your model will do:

```
small-hours-try --upstream 127.0.0.1:8080 --model NAME
```

It starts Small Hours with a tiny limit and acts as the agent itself: a synthetic job of twelve
small steps, a minute or two, during which several clears occur. It answers yes or no to four
questions: does the server report the token count of every response, does the model write its notes
when the context is full, does Small Hours keep its position in the history, and is the job finished
across the clears. Nothing the model writes is executed. When Small Hours does not start (a setting
it cannot read, a port in use), the self-test says so at once, with what Small Hours printed.

To check once that the setup with your agent is right, start Small Hours with a small limit and give
the agent a job of ten minutes: a `notes` line with `ok: true` and a `clear` must appear, and the
`request` lines after it must say `place: found`. A small limit is a few thousand tokens above what
the session's first request takes (`tokens` in the first `request` line: in testing, about 5,600
with Pi and 9,500 with OpenCode). Limits of 8,192 and 12,288 worked for such a check.

### Following a session, and correcting it

Run these where Small Hours runs, with its settings: they find the live folder the way Small Hours
does, or take `--live FOLDER`.

```
small-hours sessions          # the sessions, the one used last first: last request, messages waiting, the task's first line
small-hours watch             # the view of the session used last: its last 4,000 characters, then what comes (Ctrl+C ends it)
small-hours watch --session 3f2a --chars 0 --no-follow     # all of one session's view, once
small-hours tell "Step 4 asks for tests of the parser, not a new parser. Leave parser.py as it is."
small-hours tell - < message.txt                           # a longer message, from a file or a pipe
```

`--session` takes a session's name, as the record and `sessions` give it, or the beginning of
one. `tell` says which session it wrote to and how its task begins, and warns when that session's
last request is more than ten minutes old: its agent may have stopped, and a message waits in the
inbox until a request comes. A message holds at most 4,000 characters; `tell` refuses a longer one,
and an empty one.

With the agent's next request, the model receives the message as a user message after the result
of the last tool call:

```
[A message from the user, sent while you were working:]

Step 4 asks for tests of the parser, not a new parser. Leave parser.py as it is.
```

It stands at that place in every request up to the next clear, and every clear after it hands it
over at the end of its message, after the next step:

```
MESSAGES FROM THE USER, sent while you worked, word for word and oldest first. They count over the next action above: where one asks for something else, do what it asks; where two of them differ, the later one counts:
[sent at 14:05] Step 4 asks for tests of the parser, not a new parser. Leave parser.py as it is.
```

A message is worth sending when the view shows the model reading the same files again and again,
undoing its own work, or working on something the task does not ask for. Write it as an instruction
that holds for the rest of the job: it comes back at every clear. A program can do what a person
does: read `view.txt`, and put a message into the session's `inbox` the way `small-hours tell` does,
as a file whose name ends in `.txt`, written under another name and then renamed, so that Small
Hours never reads half of one. Messages are taken in the order of their file names.

### The tests

The tests need no model: `python3 -I tests/test_small_hours.py`. They start Small Hours against a
stub model server (`tests/canned-model.py`) and need nothing outside this folder. Their files go
into one temporary folder, which is removed when every check passes and kept, with its path
printed, when one does not.

## 6. What to expect

Results from the tested configuration in the README: one model (Qwen3.8-27B at 4 bits, a context
window of 65,536 tokens, thinking limited to 2,048 tokens per response) on two GPUs with 24 GB of
VRAM in total, one model server (llama.cpp with `--jinja`), and two agents (Pi 1.6.0 and OpenCode
2.3.2), each with its built-in compaction off. This is not a benchmark.

- **A long job completes.** Unit tests for an application of 17,000 lines that had none: twelve
  steps in one task prompt, unattended. Behind Pi it took 78 minutes and the context was cleared 6
  times; behind OpenCode 104 minutes and 10 times. The limit was 49,152.
- **The agent's history grows far past the window, and that is fine.** By the end both agents were
  sending more than a megabyte with every request, roughly five to seven times what the window
  holds. The model server never received more than the limit.
- **A clear costs one request**, half a minute to two minutes in this configuration: the model reads
  its whole context once more and writes the notes. In the long jobs, clears took a tenth to a
  seventh of the total time.
- **The notes came at the first attempt** at every clear in testing, with one exception. With
  llama.cpp, that is the server holding the model to the call. Ollama holds it to nothing, and a
  model of 9 billion parameters still wrote them at the first attempt each time, in the short
  synthetic job of `small-hours-try`. The exception: in one job of three hours with a 35B model,
  at three of the 28 clears the request for notes was cut off at the end of the window while the
  model was still writing, and the smaller request that follows (section 1) held each time. Each
  cost about four minutes.
- **Whether it beats the agent's own compaction depends on the job.** Measured with Pi, each job
  once each way: level on a job of small steps, slower on a job that goes item by item and keeps a
  ledger, and the difference between a written program and no file on a job whose every step has
  to read much. The README's "When to use it" has the numbers and how to tell which job you have.
- **The model stops when its checks pass**, and does no more than they require (section 3).
- **Not tested:** macOS, a real job on a model server other than llama.cpp (Ollama has had the
  synthetic job only; LM Studio and vLLM nothing but the stub model server of the tests, which
  answers as their documentation and error messages describe), a third agent with a model (OpenClaw
  2026.10.10 behind the proxy has been run against a stand-in for the model only; its plugin, which
  is not the proxy, has run the long job with the model: the README's tested configuration), a job
  of more than three hours, a person typing in the middle, two sessions at once. A restart in the middle of a job, the keep-alive lines, and the views and
  messages of `small-hours watch` and `small-hours tell` have been tested against the stub model
  server of the tests only, not yet with Pi, OpenCode and a real model: whether a model keeps to
  such a message through a job is not yet known.
