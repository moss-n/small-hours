# Using Small Hours

This guide is for running a coding agent that uses the OpenAI Chat Completions API against an
OpenAI-compatible model server (such as llama.cpp's `llama-server` or Ollama) whose model has a small
context window. It needs only `small_hours.py`: Python 3.9 or later, standard library only, on
Linux, macOS or Windows (tested on Linux and Windows; see the README's platform support).
Installed as a package (`pipx install small-hours`), the proxy is the command `small-hours` and the
self-test the command `small-hours-try`; the files run the same with `python3 small_hours.py` and
`python3 small_hours_try.py`.

## What it is

A model with a window of 32,000 to 64,000 tokens fills its memory in ten minutes of real work.
Small Hours is a proxy that lets one session go on past that, with the agent tool as it comes. It
sits between the tool and the model server. When the memory is full it asks the model for its notes itself, in a request
that can be answered with nothing but the notes and a next action, and from then on it sends the
model server the task, word for word, and those notes in the place of the old conversation. The
tool goes on sending its whole history and notices nothing. Nothing is summarised.

That only works if four different things are right. They are done by four different parties, and
only the first is the same every time:

| | What | Done by | The same every time? |
|---|---|---|---|
| **The mechanism** | Counting the memory, reckoning a request's tokens from its size before it goes on, asking for the notes as a call of its own tool, holding the tool's request back while it asks, putting the task and the notes in the place of the old conversation, finding that place again in every request, capping what a tool hands back, making room when a request does not fit into the window, keeping a waiting tool's stream open, keeping each session's state across a restart, forwarding nothing but chat completions and the requests it is told to | the proxy (code) | yes |
| **The setup** | The isolated environment the agent runs in, the proxy between the tool and the model server, the limit, the tool's own tidying switched off, a limit on one thought | you, once per machine | yes, once it is set |
| **The task** | The first message: the whole job, its steps, a command per step that proves the step | **your AI (or you), for every task** | no: it is judgment, and it decides whether the run goes well |
| **The work** | The changes, the notes, the moment it thinks it is finished | the small model | no |

The proxy cannot make up for a first message that is written badly. It hands a muddled task back
word for word after every clear. So most of this page is about the third row.

## 1. What the code does, every time

You do not have to ask for any of this, and the first message should not mention it. Each point
says whether it is a guarantee (code does it) or a hope (the model has to).

- **It passes every chat request on and the answer back as it comes**, streamed or not, and reads
  from the answer how many tokens the model server counted (prompt and answer together). Where the
  tool streams and did not ask for that count, the proxy asks for it, and takes the piece of the
  stream that carries the count and no answer out before it reaches the tool: a tool that did not
  ask for such a piece need not expect one. Where no count comes, it counts roughly, a quarter of
  the bytes, and the record says so. *Guarantee.*
- **The memory counts as full when that count reaches the limit** (`SMALL_HOURS_LIMIT`), **and before a
  request goes on, when its size says that it holds the limit.** The proxy reckons a request's
  tokens from its size in bytes, at the rate that the model server's count gave for the last request
  of the same session, and leaves pictures out of the size (a model counts a picture by its pixels,
  not by its bytes). The count of an answer shows a full memory only at the next request, one step
  later, and one step can bring in more than all the room between the limit and the window (several
  long results at once); the reckoning finds it before that request goes on, while the notes still
  fit. Nothing happens to an answer that crossed the limit. *Guarantee that the reckoning is made
  and acted on. It is no count: text that packs more tokens into a byte than the session's text
  before it (long runs of symbols, some scripts and languages) makes it come out low, and then the
  count of the answer finds the full memory one request later. A session's first request is not
  reckoned: no count has come for it yet.*
- **At a full memory the notes come first.** Before the tool's request goes on, the
  proxy sends one of its own: the conversation as it stands, one more message that asks for the
  notes, the tool `notes` as the only tool on offer, a call of it required
  (`"tool_choice": "required"`), thinking off. The tool `notes` has two fields that are both
  required: `notes` (at most 70 lines: what is done and how it was checked, what was changed, what
  is left in order, what it found in the files it read with file and lines, the commands it needs,
  what did not work) and `next` (one line: the one next thing). *Guarantee that the request goes
  out like that. That the answer is that call is the model server's part. llama.cpp holds the
  model to a required call. Ollama (tried in version 0.40) passes the request on and holds the
  model to nothing: there the notes are a hope, and the next point is what stands behind it.*
- **The tool's request waits while the model is asked for its notes.** If the answer holds no
  notes call, the model is asked again, up to `SMALL_HOURS_TRIES` times (3). If it called another tool,
  that call is not run (the proxy runs nothing), and the next try shows the model its call with
  the line "Not run" as what came back. After the last try the proxy goes on without a clear and
  asks again at the next request. A request for the notes that does not fit into the window is no
  try (next point). *Guarantee. In testing, the first try was always enough, with llama.cpp and
  with Ollama.*
- **A tool that streams hears from the proxy while it waits.** The notes take half a minute to
  several minutes, and the tool's request waits for them. Where the tool asked for a streamed
  answer, it gets a line every `SMALL_HOURS_KEEPALIVE` seconds (10) that a reader of an event stream
  passes over (a comment, `: small-hours: ...`), so that a short time limit of the tool's does not
  end the request. The head of the answer (status 200) goes with the first such line, and that one
  comes only once the tool has waited that long. A refusal after it can no longer be a status: it
  goes as the stream's last event, an error (`data: {"error": {...}}`) in the form that OpenAI's API
  and llama.cpp's server use in the middle of a stream. *Guarantee for a streamed request. A
  request for an answer in one piece waits in silence.*
- **A request that does not fit into the window is made to fit.** One step can take the history
  past the window: several long results at once. Where the reckoning finds the memory full first,
  only the request for the notes can meet that; where it comes out low, or at a session's first
  request, the tool's request can too. The model server then turns a request down for
  want of room (llama.cpp's server answers 400 with `exceed_context_size_error`; servers in the
  manner of OpenAI's API name `context_length_exceeded` or a "maximum context length"; or HTTP 413),
  or cuts its answer off where the window ends (`finish_reason` `length`). Then:
  - The request for the notes goes again, smaller, at most twice. First with every result of a tool
    cut to 2,000 characters; then with the session's first message, a line that says how many
    messages are left out, and the model's last three answers with what came after each, their
    results cut to 600 characters. A form that would cut nothing more is passed over.
  - A request of the tool's that is turned down for want of room does not go back to the tool while
    a clear can help (while there is more than one message to stand for). The notes are asked for,
    starting with the first smaller form, the memory is cleared, and the request goes on again in
    its cleared form; what comes then goes to the tool as it comes. Any other refusal goes to the
    tool as the model server sent it.
  - Where no notes come (even the smallest form does not fit, or the tool's request did not fit and
    the model did not hand them over), the memory is cleared without fresh notes. The message in
    the place of the history then holds the task and, where there are some, the notes of an earlier
    clear with its number; it says that what was done since is in the files alone, and to find out
    from the files where the work stands.

  *Guarantee. That notes written from the last three answers, or no fresh notes, are enough to go
  on from is a hope: the files hold the work, the notes only what the model knew of it.*
- **Then the clear.** From that request on the model server gets: the tool's own system text; one
  message that holds the task (the session's first message, word for word, whatever its length),
  the notes, and under "WHAT TO DO NOW" the `next` field; and after it the tool's own messages from
  the place of the clear on, in their order and unchanged. *Guarantee.*
- **The tool is told nothing.** It keeps its whole history and sends it with every request. The
  proxy finds in each request the messages its one message stands for, by a fingerprint of each.
  *Guarantee.* Three things a tool may do to its history, and what the proxy does then:
  - It changes old messages' content (it empties old results, it drops old thinking: OpenCode does
    both). The messages are the same ones at the same places, so the place stays.
  - It takes its last messages back, or puts others in their place. The place moves back to where
    the two histories part, never into the middle of a call and its result.
  - Nothing is in common beyond the first message. The session starts afresh.
  The record says which of these happened, at every request.
- **Sessions are kept apart.** A session is found again by the text of its first message, by a
  header that names it where the tool sends one (`SMALL_HOURS_SESSION_HEADER`), and, among sessions that
  began with the same words, by the history each sent last. A request goes to the session whose
  history it goes on from; one that goes on from none is a session of its own, and the others keep
  their notes and their place. *Guarantee, with one limit: two sessions whose histories are the
  same word for word, call numbers included, cannot be told apart without the header.*
- **What a tool hands back is capped.** A result longer than `SMALL_HOURS_RESULT_CHARS` characters (12,000)
  goes on to the model as its beginning (six tenths) and its end (three tenths), cut at line ends
  where there are any. A line in between says how many characters were left out and, where the cut
  fell on line ends, which lines of the result they were; a last line says how to ask for the part
  that is needed (a narrower command, or a read of only those lines). The cut is the same at every
  request, so the model server reads nothing anew for it. The tool keeps the whole result.
  *Guarantee. That the model then asks for the part it needs is a hope: in testing it did.*
- **What it knows of a session survives a restart.** The place, the notes and the counts are
  written to a file of the session's own in `SMALL_HOURS_STATE` after every request and every clear,
  whole or not at all, and read back when the proxy starts. After a restart in the middle of a job,
  the tool's next request finds its place and goes on cleared, with the notes written before.
  *Guarantee, where the folder survives the restart too.*
- **A conversation that a clear cannot help is left alone.** If the session's first request fills
  the memory by itself, or a request is as full as the limit right after a clear, a clear frees
  too little and the next would follow at once. Such a conversation goes on as it would without
  the proxy, and the record says so. *Guarantee.*
- **What is no chat request goes on only where it is listed** (`SMALL_HOURS_PASS`). By default
  that is the list of models (`GET /v1/models`, `GET /models`) and llama.cpp's `GET /props` and
  `GET /health`. The method and the path are compared whole, the path without its query, so
  `/v1/models/../api/pull` is not `/v1/models`. Any other request gets a 404 with a message that
  names the setting, and the record gets a `not passed on` line. What is listed goes on untouched,
  and so does a request to the chat path that is not a chat request (the model server says what
  is wrong with it). *Guarantee.*
- **It runs nothing and opens no files but its record and its state files.** It talks to one
  address, the model server. The tool's own key for that server (`Authorization`) is passed on, and
  never written to the record or the state files. A record or state file it makes is readable by
  its owner only (where the system has such rights), and by default both lie in a folder of the
  user's own, outside any project (section 5). *Guarantee.*
- **Everything it decides goes into the record**, one line of JSON per event (section 5).

What stays the model's: what it writes into the notes. *A hope, and the one this method rests on.*

## 2. What you set, once

### Deployment: an isolated environment

The proxy removes the point at which a full context window used to stop an agent: an agent with
shell access can run for hours without supervision. The proxy changes what the model receives, not
what the agent can do. Run the agent in an isolated environment: a container or a virtual machine
that holds the workspace (the job's files, such as a copy of a repository) and nothing else, with no
credentials, and with everything the job needs installed beforehand. What remains to decide is what
the environment can reach. There are two deployments; the first is recommended.

**Recommended: everything inside the environment, no network access.** The model server runs inside
the environment with the GPU assigned to it, and nothing inside the environment can reach anything
outside it. Whatever the agent does is confined to the workspace.

- With Docker: run the agent, the proxy and the model server in separate containers, attached only
  to one network created with `internal: true` in Compose (or `docker network create --internal`).
  Containers on an internal network reach each other by name and nothing else. Separate containers
  keep the agent from stopping or modifying the proxy or the model server, and from reading the
  record. Mount nothing from the host into the agent's container except the workspace: no Docker
  socket, and no privileged mode.
- Give the model server's container the GPU as the container runtime documents it (for NVIDIA with
  Docker: `--gpus all`, which needs the NVIDIA Container Toolkit on Linux, or Docker Desktop with
  the WSL 2 backend on Windows), and mount the model file read-only. llama.cpp publishes a server
  image with CUDA, `ghcr.io/ggml-org/llama.cpp:server-cuda`. With Ollama, pull the model before the
  environment is isolated.
- In the proxy's container, set `SMALL_HOURS_UPSTREAM` to the model server's container name and port,
  `SMALL_HOURS_ADDR=0.0.0.0` (the proxy then listens on the internal network; publish no port), and `SMALL_HOURS_LOG`
  to a path on a volume that the agent's container does not mount; the state folder goes beside it,
  so that a container made anew still finds every session. The agent's endpoint is
  `http://<proxy container>:8098/v1`.
- A virtual machine isolates more strongly than a container, but needs the GPU passed through to it
  (PCI passthrough). A container is the simpler route to this deployment.
- Verify the isolation from the agent's container: an external host name does not resolve, an
  external address does not answer, and the proxy does (`curl http://<proxy container>:8098/v1/models`).
  Verified with Docker 28.5: on an internal network, external names did not resolve, and neither
  external addresses nor the host answered.

**Alternative: the model server outside the environment, reachable alone.** For a model server that
cannot run inside the environment: on a host whose GPU the environment cannot use, or on macOS,
where Docker containers cannot use the GPU.

- With Docker on the model server's host: attach the agent's container to an internal network only.
  Attach the proxy's container to that network and to a second network from which it can reach the
  host: `SMALL_HOURS_UPSTREAM=host.docker.internal:8080` with Docker Desktop (with Docker Engine on Linux, add
  `--add-host=host.docker.internal:host-gateway`, and have the model server listen on an address the
  containers can reach), `SMALL_HOURS_ADDR=0.0.0.0`, no published port. The proxy is then the environment's
  only route out, and it connects to one address only.
- With a virtual machine: a firewall rule on the hypervisor host lets the virtual machine reach the
  model server's address and port, and drops all other traffic.
- **Keep the rest of the model server's API out of reach.** A model server's API does more than
  chat. Ollama's, for example, downloads and uploads models on request (`/api/pull`, `/api/push`),
  from and to whichever registry the model name designates, so a request from inside the
  environment could reach any server. Where the proxy is the environment's only route to the model
  server (the Docker setup above), its list of what passes (`SMALL_HOURS_PASS`) is the filter: by
  default nothing goes through but chat completions, the model list and llama.cpp's `/props` and
  `/health`, all of them requests that change nothing. Where the environment can reach the model
  server's port itself (the virtual machine above), the agent can go around the proxy: put a filter
  in front of the model server that admits chat completion requests only, such as a reverse proxy
  that forwards `POST /v1/chat/completions` alone (then set `SMALL_HOURS_LIMIT`, since the proxy
  cannot query the server's context window; if the agent requests the model list, also allow
  `GET /v1/models`), or use the recommended deployment. The tested configuration (README) uses this
  deployment, behind such a filter.

**Without an isolated environment: supervise the job.** The proxy works the same on an ordinary
machine, with access to that machine's files and network, and then nothing restricts the agent but
the person watching it. Do not leave such a job running unattended.

### The settings

| Setting | Value | Why |
|---|---|---|
| Where the proxy runs | Inside the isolated environment, beside the agent: in a container of its own, or under a user account of its own (above). `small-hours`, or `python3 -I small_hours.py`, with its settings in the environment | The agent can then neither read the record nor stop or modify the proxy. In the tested configuration it ran as a service inside the agent's virtual machine, under a different user account from the agent's. |
| `SMALL_HOURS_UPSTREAM` | host:port of your model server | Plain HTTP, one address. The proxy sends on to the same path the tool asked for. |
| The address the tool is given | `http://127.0.0.1:8098/v1` (or whatever path it had), in the place of the model server's | Pi: `baseUrl` of the provider in `~/.pi/agent/models.json`. OpenCode 2.3.2: `baseURL` in the provider's `settings` in `opencode.json`. Check the names against your version. |
| `SMALL_HOURS_LIMIT` | **The window your model server really has, minus room for one more answer and for the request for the notes.** For a window of 65,536: 49,152. Left out, the proxy asks the model server for its window when it starts and takes three quarters of it: llama.cpp says it (at `/props`, `default_generation_settings.n_ctx`). A server that does not say, such as Ollama, needs the number from you, and the proxy does not start without it. With Ollama, take the window the model really runs with (`ollama ps`, the column CONTEXT), not the one it could take (`ollama show`). | Before the request that reaches the limit goes on, one more goes (the notes), which holds the whole memory, the question and the notes' answer: the limit leaves room for that. At 49,152 the largest such request took about 54,600 tokens with its answer. Do not set it lower than you must: every clear costs a request for the notes, a minute or more, and at half that limit the same job was cleared four times as often. There is no built-in number: a limit above the real window would mean that the memory is never cleared, and nothing would say so. |
| The tool's own tidying of a full memory (compaction) | **Off.** Pi 1.6.0: `"compaction": {"enabled": false}` in `~/.pi/agent/settings.json`. OpenCode 2.3.2: `"compaction": {"auto": false, "background": false}` | The tool's summary is a request with another first message, which the proxy takes for another conversation. And a tool that tidies at about the proxy's limit gets there first: Pi tidies at its window minus 16,384, which is 49,152 at 65,536. |
| The window the tool is told | What the model server has. Leave it. | With its tidying off, the tool's own history grows far past that window and it goes on sending it: Pi 1.6.0 and OpenCode 2.3.2 both did, up to 1.5 million bytes a request. A tool that refuses to send more than the window it believes in would stop there; that is not tried. |
| `SMALL_HOURS_RESULT_CHARS` | 12,000 as it comes. `0` switches the cap off. | One result larger than the room left ends a session at the model server. 12,000 characters are about 3,500 tokens. |
| A limit on one thought, if your model thinks | 2,048 tokens for one answer, with a sentence written where a thought is cut. Every tested run used it (llama.cpp, `LLAMA_ARG_THINK_BUDGET=2048` and `LLAMA_ARG_THINK_BUDGET_MESSAGE`). | A small model works things out in thought at length, and the tool sends earlier thinking back: about a quarter of a full memory was the model's own earlier thinking. Not a need of the proxy: a recommendation. |
| A model server that acts on `"tool_choice": "required"` and `chat_template_kwargs` | llama.cpp started with `--jinja` acts on both. Ollama (0.40) takes both and acts on neither. | The first makes the answer to the request for the notes the notes and nothing else. The second switches thinking off for that one request. Where the server acts on neither, the model is asked and not held, and it thinks before it writes its notes; in a short try with Ollama and a model of 9 billion parameters the notes still came at the first try every time. A server that refuses such a request outright is not tried. `small-hours-try` says in a minute or two how your server and your model do (section 5). |
| `SMALL_HOURS_ADDR` | `127.0.0.1`, beside the agent. In a container of its own: `0.0.0.0`, on the environment's internal network, with no port published | The proxy has no login of its own. Whoever reaches its port reaches the model server through it. |
| `SMALL_HOURS_PASS` | Leave it, unless your agent needs another request of the model server's | What goes on besides chat completions, untouched: entries split by commas, each a path with `GET` or `POST` before it (`GET` where none is given). The default is `GET /v1/models, GET /models, GET /props, GET /health`. A list of your own takes its place, so name those again that you still need. `*` lets every GET and POST request through, as an empty value lets none. Where an agent stops on a 404 that names this setting, the record's `not passed on` line says which request it was; add it only if it changes nothing on the model server. |
| `SMALL_HOURS_LOG` | Leave it, or a file outside the workspace | Not set, the record goes to `small-hours/small-hours.jsonl` under `$XDG_STATE_HOME` (default `~/.local/state`) on Linux and macOS, under `%LOCALAPPDATA%` on Windows: on Linux and macOS in a folder with mode 0700 and a file with mode 0600, on Windows with the permissions of `%LOCALAPPDATA%` (by default the user account and the system's administrators). It holds the notes word for word, and the notes quote what the model read: inside the project the agent could read it, and one `git add -A` would publish it. |
| `SMALL_HOURS_STATE` | Leave it: the folder `small-hours-sessions` beside the record. `off` keeps no state | A file per session, written after every request and every clear and read back at the start, so that a restart of the proxy loses no session's place or notes. Like the record, the files hold the notes word for word, and each session's first message as well: keep them where the agent cannot read them. On Linux and macOS the folder gets mode 0700 and the files 0600. A file unused for 30 days is deleted at the start. |
| `SMALL_HOURS_KEEPALIVE` | 10, as it comes. `0` sends none | Seconds between the lines that a streaming tool gets while its request waits for the notes. A tool whose reader of event streams does not pass over comment lines (lines that begin with a colon) would need `0`; then its time limit must be longer than the notes take. |
| `SMALL_HOURS_SESSION_HEADER` | Leave it, unless two sessions at once may begin with the same first message | The proxy reads the header `X-Small-Hours-Session` where a request carries one: requests with different values never share a memory. Where your tool can be set to send a header of its own (look for headers in its provider settings), give each job its own value. Where a front end already sends a header that names its chat, put that header's name here. |

**A restart of the proxy while a session runs is harmless, where its state folder survives it.**
What the proxy knows of a session (the place, the notes) is in its state folder as well as in its
memory, and the tool's next request after a restart goes on where it stood. Without the folder
(`SMALL_HOURS_STATE=off`, or a container made anew without a volume for it) the tool's whole
history goes on to the model server; where it is longer than the window, the server refuses it, and
the proxy clears with notes written from the session's first message and the model's last three
answers alone (section 1). The job goes on, with less to go on. Two sessions that begin with the same
first message may run through one proxy at the same time: they are told apart by what each sent
last. Only two whose histories are the same word for word, call numbers included (a model server
that numbers calls the same way every time, a model that answers the same), need the header.

## 3. What your AI writes: the first message

This is the part that is different for every task, and where a run is won or lost. Give your AI
this section as it is.

**The first message is the whole task.** It is all the agent knows at the start, and it is all it
has again after every clear, beside its own notes. What you type later in the same session is not
handed back.

| It must hold | Why | How you try it before the run |
|---|---|---|
| **What the thing is**, in five lines | The model has never seen your project. | Read it as someone who knows nothing else. |
| **The rules, numbered**: what it may change, what it must not touch, what it may use | After a clear a rule that was only implied is gone. | Each rule is one sentence that can be broken or kept. |
| **The exact commands**: how to run the thing, how to run its tests, with paths | A small model guesses commands badly and loses minutes to each guess. | Run every command yourself, once, as written. |
| **The job cut into steps, in a fixed order.** Each step is small enough to finish within one filling of the memory: read one module, write one file. | A step is where the agent can lose its memory and still know where it is. A step that needs more reading than the memory holds is never finished. | For each step, add up what must be read. 1,000 lines are about 14,000 tokens, a third of the room a limit of 49,152 leaves after a clear. A step that needs much more than that read should be cut in two. |
| **For every step, one command that says whether it is done.** It prints one line: `clean`, or `NOT DONE:` and the reason. | The model's word does not count, least of all after a clear, when it does not remember what it did. The command's line is the only correction it gets. | Run it on the work as it is now: it must say `NOT DONE`. Do one step by hand: it must say `clean`. Ask what the cheapest way to make it print `clean` without doing the work would be, and close that. |
| **How to find its place**: "take the first step whose check does not print `clean`; run the check to find out, do not guess" | This sentence is what carries the job across a clear and across a new session. | Run the checks in order yourself: the first that fails is where it would start. |
| **When it is finished, and that it must not stop before**: "you are finished only when all N checks print `clean`; do not stop between steps and do not ask whether to go on, nobody answers" | A small model stops early and reports success. | It names a state a command can show, not a feeling. |
| **How to read**: "read a file in pieces of at most 200 lines, and only what the step you are on needs" | The proxy cuts a long result anyway; a model told so reads to the point, and the proxy does not tell it what it read before a clear. | |
| **What you decided at every fork** | The agent cannot ask. An open choice is made differently after each clear. | Look for "or", "if needed", "as appropriate" in your text. |
| **Nothing about notes, memory or clearing** | The proxy asks for the notes in its own words at the right moment. A first message that also speaks of notes can contradict it. | Search your text for "note" and "memory". |

**The checks are the standard.** The model stops when the checks say it is done, as it is told to.
In the tested long job (README), a step's check asked for tests that fail when the module does nothing. The model
wrote tests that pass that check and stopped when all twelve checks were clean, with more than a
third of its time unused. Nothing had told it that sharper tests were wanted. What you want of
the work has to be in a command the agent can run, or it is a hope.

**Keep it short.** The whole first message goes back in with every clear, so its size is what
every clear costs of the memory. A first message for twelve steps fits in 14,000 characters, under
a tenth of a limit of 49,152 tokens.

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

**About the checks.** A check is a program, and writing it is the judgment. A good one fails on
the work as it is, passes on finished work, cannot be met by a trick (an empty file, a test that
asserts nothing), and prints why it fails.

## 4. What it does not do

- **It runs no check.** It does not know whether the work is right. The commands in your first
  message say so to the agent; run them yourself afterwards, and keep checks the agent never saw
  for your own review.
- **It does not start a model again that has stopped.** If the agent stops early, start a new
  session in the same folder with the same first message: the checks tell it where it is.
- **It keeps nothing of the conversation.** After a clear the details are gone. What the agent did
  not put in its notes or in a file, it does not have.
- **It hands back only your first message.** It is made for one-shot jobs. What you type later in
  the same session reaches the agent once, and no code hands it over at a clear: the model is told
  to put it in its notes, and that is a hope, not a guarantee.
- **It does not make the notes good.** That they get written is the code's part; how good they are shows
  only in what the agent does next. They cannot come without a next action (both fields are
  required); whether it is the right one is the model's.
- **It does not tell the agent what it read before.** After a clear the agent reads files again:
  in the tested long runs it read most of its files more than once.
- **It does not end a session that goes round.** A session that only reads the same again runs
  until its time is up or you stop it.
- **It does nothing about pictures.** A picture a tool hands back stays in the requests until the
  next clear. The reckoning of a request's size leaves pictures out, so a picture's tokens reach it
  only through the next count: a request that brings in a large picture can pass the limit before
  the memory counts as full.
- **It does not save an answer cut off where the window ends.** It acts on a refusal. A request of
  the tool's that fits into the window but leaves too little room for the answer gets an answer cut
  off where the window ends, and that goes to the tool as it is; what the tool does then is the
  tool's. The memory counts as full after it, so the next request asks for the notes.
- **It handles the chat-completions protocol only.** Requests in another shape (`/v1/responses`,
  another vendor's messages) get no memory. By default they are refused, as is every other request
  to the model server's API that `SMALL_HOURS_PASS` does not list (section 1); listed, they pass
  untouched.
- **It does not bound how long one command may take**, and nothing else of what the agent may do.
  It is no safety measure. For a job of hours with nobody watching, run the agent in an isolated
  environment (section 2, "Deployment"); without one, supervise it.
- **It keeps no secret.** The record holds the model's notes word for word, and with them whatever
  the agent took from the files it read; the state files hold the notes too, and each session's
  first message. That is why by default both lie outside the workspace and, on Linux and macOS, only
  their owner can read them. Treat them like the work itself.

## 5. How to see that it works

When it starts, the proxy prints one line: its version, where it listens, its model server, its
limit, its cap, what it passes on besides chat completions, and its record. Then read the record: by default `$XDG_STATE_HOME/small-hours/small-hours.jsonl`
on Linux and macOS (`~/.local/state/...` when `XDG_STATE_HOME` is not set),
`%LOCALAPPDATA%\small-hours\small-hours.jsonl` on Windows, or the file `SMALL_HOURS_LOG` names. Every line
has the time (`t`), the kind (`event`) and a short name of the conversation (`conv`). A second
session that began with the same first message has the same name with `-2` after it, and so on.

| Line | Means | Look for |
|---|---|---|
| `start` | The proxy came up, with its version and its settings. | `limit`, `result_chars` and `pass` are what you meant to set. `limit_from` says where the limit is from: `SMALL_HOURS_LIMIT`, or the window the model server reported. `state` is the state folder, or `off`; `keepalive` the seconds between keep-alive lines. |
| `state` | The sessions read back from the state folder at the start. | `restored`: how many; after a restart in the middle of a job, at least the one that was running. `deleted`: files unused for 30 days, and pieces of files whose writing never ended. |
| `state unreadable` | A file in the state folder that is no session's state the proxy can read. | `file` and `why`. It is left where it is; a session it stood for starts afresh. |
| `state not saved` | A session's state could not be written. | `why`: a full disk, or a folder whose rights changed. The session goes on; a restart before its next request would not find its place. |
| `request` | One request of the tool went on and was answered. | `status` 200. `tokens`: the memory after the answer. `messages` and `bytes_in` grow for the whole session (the tool's own history); `sent_messages` and `bytes_sent` fall back at every clear. `full: true` means the notes are asked for at the next request. `estimate`: the tokens reckoned from the request's size before it went on (none on a session's first request); `prompt`: what the model server counted for the request that went. Where nothing was cleared at that request, the two can be set side by side: that is how close the reckoning comes with your model. `keepalive`: how many keep-alive lines the tool got while it waited. `usage_dropped`: the piece with the count alone was kept from a tool that did not ask for it. `error_in_stream`: a refusal that reached the tool as the stream's last event (after keep-alive lines), in the model server's words. |
| `request` with `place` | How the place of the last clear was found in the tool's history. | `nothing replaced yet` before the first clear, `found` after it. `found (N of the M messages replaced had changed their content)` is a tool that prunes its history: harmless. **`moved back`** or **`began again`** means the tool changed its history itself: its own tidying is still on. |
| `request` with `cleared` | The notes were asked for at this request. | `full_by` says what found the full memory: `estimate` (the request's size, before it went on) or `count` (the answer before it). `true`: the memory was cleared, with fresh notes or without them (the `clear` line says which). `false` means three tries brought no notes: read the `notes` lines before it. |
| `request` with `refused` | The model server turned the tool's request down. | `room: true`: it did not fit into the window; the notes were asked for, the memory cleared (`cleared: true`), the request sent again, and `status` is what came then. `room: false`: another refusal, which went to the tool as it came; `error` holds the model server's words. |
| `notes` | One try of the request for the notes. | `ok: true` at `try` 1. With `ok: false`, `called` names what the model called in the notes' place and `finish` how its answer ended. `room: true` marks a request that did not fit into the window (`error`: the model server's words); `cut` 1 or 2 is a smaller form of it (section 1). `secs` is what a clear costs: half a minute to two minutes in the tested configuration (README). |
| `clear` | The memory was cleared. | `tokens_before` is the last count before it: below the limit where the reckoning found the full memory (the request's own size was over it) or where a single step took the history past the window, a little over it where the count found it. `handoff_chars` is the size of what went in its place, the task and the notes. `notes` holds the notes themselves. `fresh_notes: false` is a clear without them: `why` says why, `notes_from_clear` which clear's notes went with it. Many of these mean that single steps bring in more than the window holds. |
| `cap` | A tool's result was cut, once per result. | `chars` is what the tool handed back, `kept` what went on. Many of these: the first message should tell the agent to read in pieces. |
| `left alone` | A clear could not help this conversation, and it goes on without the proxy. | It should not appear. `why` says which case: the first message is too large for the limit, or the task and the notes fill the memory by themselves. |
| `broken` | The model server did not answer a request. | The tool got an error. |
| `not passed on` | A request other than a chat completion that `SMALL_HOURS_PASS` does not list; it got a 404. | `method` and `path` say which. A tool that asks for something at its start and stops when it is refused needs it listed. |
| No `clear` after a long run | The memory never reached the limit, or the tool is not talking to the proxy. | `request` lines at all? Then `tokens` against `limit`. None: the address the tool was given. |

Before you set anything up, the self-test `small-hours-try` (the file `small_hours_try.py`) says
whether your model server and your model will do:

```
small-hours-try --upstream 127.0.0.1:8080 --model NAME
```

It starts the proxy with a tiny limit and plays the agent tool itself: a made-up job of twelve
small steps, a minute or two, in which the memory is cleared a few times. It says yes or no to
four things: the server counts the tokens of every answer, the model writes its notes when the
memory is full, the proxy keeps its place in the history, and the job gets finished across the
clears. Nothing the model writes is run.

To see once that the setup with your agent tool is right, start the proxy with a small limit and
give the tool a job of ten minutes: a `notes` line with `ok: true` and a `clear` must appear, and
the `request` lines after it must say `place: found`. A small limit is a few thousand tokens above
what the session's first request takes (`tokens` in the first `request` line: in testing, about
5,600 with Pi and 9,500 with OpenCode). Limits of 8,192 and 12,288 did for such a try.

The tests need no model: `python3 -I tests/test_small_hours.py`. They start the proxy against a
stand-in model server (`tests/canned-model.py`) and need nothing outside this folder.

## 6. What to expect

Results from the tested configuration in the README: one model (Qwen3.8-27B at 4 bits, a context
window of 65,536 tokens, thinking limited to 2,048 tokens per response) on two GPUs with 24 GB of
VRAM in total, one model server (llama.cpp with `--jinja`), and two agents (Pi 1.6.0 and OpenCode
2.3.2), each with its built-in compaction off. This is not a benchmark.

- **A long job goes through.** Unit tests for an application of 17,000 lines that had none:
  twelve steps in one first message, nobody at the keyboard. Behind Pi it took 78 minutes and the
  memory was cleared 6 times; behind OpenCode 104 minutes and 10 times. The limit was 49,152.
- **The tool's history grows far past the window, and that is fine.** By the end both tools were
  sending more than a megabyte with every request, roughly five to seven times what the window
  holds. The model server never got more than the limit.
- **A clear costs one request**, half a minute to two minutes in this configuration: the model
  reads its whole memory once more and writes the notes. In the long runs, clears took a tenth to a
  seventh of the total time.
- **The notes came at the first try** at every clear in testing. With llama.cpp that is the server
  holding the model to the call. Ollama holds it to nothing, and a model of 9 billion parameters
  still wrote them at the first try each time, in the short made-up job of `small-hours-try`.
- **The model stops when its checks pass**, and does no more than they ask (section 3).
- **Not tested:** macOS, a real job on another model server than llama.cpp (Ollama has had the short
  made-up job only), a third agent tool, a job of more than two hours, a person typing in the
  middle, two sessions at once, a tool that hands back pictures. A restart in the middle of a job
  and the keep-alive lines have been tried against the stand-in model server of the tests only, not
  yet with Pi, OpenCode and a real model.
