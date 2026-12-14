# Small Hours

*Lets a local model work on long tasks: a plugin for OpenClaw, and a proxy for other coding agents.*

Locally served models typically run with context windows of tens of thousands of tokens; hosted
frontier models offer hundreds of thousands. A coding agent fills a window of that size within
minutes: it reads files, runs tests and reads their output. What happens next depends on the agent:
it summarizes the older part of the conversation, drops it, or the model server rejects the request.

Small Hours lets one session go on past that point, for hours. When the conversation is about to
outgrow the window, it has the model write structured notes. From then on the model is sent three
things in place of the earlier history: the task, verbatim, the model's notes, and the next step.
The job continues across as many context windows as it needs.

It comes in two forms, which do the same at their core:

- **A plugin for OpenClaw.** It sits in OpenClaw's context-engine slot, where OpenClaw's own
  compaction would otherwise act. One JavaScript file with no dependency, installed with one
  command; it needs no Python and no proxy. Sessions, messages and the interface stay OpenClaw's
  own, and what you wrote, not the first message alone, goes back to the model word for word after
  a clear. It also keeps the whole of a long command output in a file, where OpenClaw would keep
  only its beginning, and hands the model the output's first and last lines and the call that
  reads the rest.
- **A proxy for other agents.** It sits between a coding agent and an OpenAI-compatible model
  server. One Python file that uses only the standard library; the agent needs two configuration
  changes and is not aware of it. While a job runs, `small-hours watch` shows what the model writes
  and what its tools return, as it happens, and `small-hours tell` sends the model a message:
  the model receives it with its next request, and Small Hours keeps it, verbatim, across every
  clear.

Both are under the MIT license.

## When to use it

Small Hours is not a better compaction for every job. Where an agent's own compaction keeps up, it
adds nothing. On one kind of job it was the difference between a result and none.

**Use it when all three hold:**

- **The context window is small:** tens of thousands of tokens, as with a model served on one or
  two consumer GPUs.
- **The job is long:** an hour or more of the model's work in one session.
- **Each step has to take in a lot before it can act,** and no search or script can do that
  reading for the model: building something from reference documents, writing a new module after
  the pattern of an existing one, working against a long specification or a long checker.

**You do not need it when:**

- **The steps are small.** When a model writes unit tests file by file, a request adds a few
  hundred tokens, and the agent's own compaction has room to work in. In testing, Pi's own
  compaction and Small Hours finished such a job with the same result in the same time.
- **The job goes item by item and keeps its progress in files,** such as an audit that fills a
  ledger. The model can then work from the files. In testing, Pi's own compaction was the faster
  of the two there, 78 minutes against 135, because after a clear the model reads again what it
  needs; Small Hours found slightly more.

**How much, on the kind of job it is for.** One job, run once each way with the same agent, model
and context window of 65,536 tokens (the details are under "Tested configuration"): a 3D model of
a machine, built part by part from its published drawings, manual and parts list as a new module
of an existing application, in ten steps that each have a check.

- **With Pi's own compaction,** no file was written. Each summary took longer than the one before,
  32 seconds the first and 383 the last, and 87% of the model's time went into summaries. After 108
  minutes the window was full and the session ended by itself.
- **With Small Hours,** the module was written: thirteen files, a model of 94 parts that loads in
  the application. In the three hours it was given, the model took four of the ten steps through
  their checks one after another and was at work on the fifth when the time was up. It did not
  finish the job, and with the fifth step half done, only the first step's check passed at that
  moment. 35% of the model's time went into notes, over 28 clears. A request for them took one to
  four minutes, and about as long late in the job as early: 103 seconds on average over the first
  ten requests, 117 over the last ten.

**Why.** An agent's compaction keeps the newest part of the conversation and a summary, and each
summary has to carry what the one before it carried. On a job that has to read much, what was read
ends up in the summary: the summary grows, the room that is left after a compaction shrinks, and
each compaction takes longer, until nothing else fits. Small Hours hands back the task, the notes
and the next step, and nothing else. Nothing piles up, so the room after a clear is the same late
in the job as early.

**How to tell which kind of job you have.** In the agent's own log: each compaction takes longer
than the last; the context right after a compaction is already close to the threshold; the same
files are read again and again; no file is written between two compactions.

**The price.** What was read is gone after a clear, and the model reads again what it needs: in
the audit above it took in about ten times as many tokens as with the agent's own compaction. And
one step, its reading and its doing together, has to fit between two clears: about 30,000 to
40,000 tokens at a limit of 49,152, depending on the length of the task and of the notes.

## Ways to run it

| The way | For | What you set up | How far it has been tried |
|---|---|---|---|
| **The plugin** | OpenClaw, in sessions that run through its Gateway | Install the plugin's folder with `openclaw plugins install`. Tell OpenClaw the context window the model really has, and give it more time for a compaction | With a model, started from the command line (`openclaw agent`): a job of twelve steps, 97 minutes, to its end. In OpenClaw's chat page: with a stand-in for the model only |
| **The proxy in front of Pi or OpenCode** | Pi, OpenCode | Install Small Hours and start it in front of the model server. Point the agent at it, and turn off the agent's own compaction | With a model: the same job, 78 and 104 minutes, each to its end |
| **The proxy in front of OpenClaw** | OpenClaw's headless one-shot, `openclaw agent exec`, which uses no context engine and so not the plugin | The same, and tell OpenClaw a context window that its own count never reaches | With a stand-in for the model only |
| **The proxy in front of another agent** | An agent that uses the Chat Completions API with an address of your choice, sends its whole history with every request, and whose own compaction can be turned off | The same as for Pi | With no third agent yet |

[SETUP.md](https://github.com/moss-n/small-hours/blob/v0.7.0/SETUP.md) takes each way step by
step, each step with a check, what happens where it is skipped, and how to undo it. It is written
so that a coding assistant can carry it out, and it says for every statement whether it was run
with a model, run against a stand-in for one, or read in an agent's documentation.

The two forms differ in three things that matter when choosing:

| | The plugin | The proxy |
|---|---|---|
| What starts a clear | OpenClaw's own count, against the window it was told | Small Hours' limit, against the model server's count |
| What a clear keeps of what you wrote | Your messages, word for word: the first whole, then the newest of the later ones, as many as fit into a set number of characters | The session's first message, and the messages sent with `small-hours tell` |
| Following and correcting a job | OpenClaw's interface | `small-hours watch` and `small-hours tell` |

In both, that the notes are asked for, and that the task goes back verbatim, is the code's part.
What the notes say is the model's.
[The plugin's page](https://github.com/moss-n/small-hours/blob/v0.7.0/openclaw-plugin/README.md)
has the whole comparison. Use one form for one agent: the two together have not been tried.

## Quick start: the plugin for OpenClaw

For OpenClaw 2026.10.10, the version it has been tested with, and a local model server that
OpenClaw can use. There is nothing to write and nothing to run besides OpenClaw itself.

1. **Get the plugin's folder** on the machine where OpenClaw's Gateway runs:

   ```sh
   git clone --depth 1 --branch v0.7.0 https://github.com/moss-n/small-hours.git
   ```

2. **Hand it to OpenClaw**, and confirm its two questions (a source outside its registry, and
   what the plugin registers: a context engine):

   ```sh
   openclaw plugins install small-hours/openclaw-plugin
   ```

3. **Give OpenClaw two settings:** the context window the model server really has, and more time
   for a compaction than its 180 seconds.
   [examples/openclaw-plugin/openclaw.json](https://github.com/moss-n/small-hours/blob/v0.7.0/examples/openclaw-plugin/openclaw.json)
   holds both. Change the model's name, the address and the window in a copy, and apply it:

   ```sh
   openclaw config patch --file openclaw.json --dry-run
   openclaw config patch --file openclaw.json
   ```

4. **Restart the Gateway** where a command's last line said so, and work in OpenClaw as before.
   Every session that runs through the Gateway now goes on past a full window. For a long job,
   give the whole job in the session's first message, each step with a command that checks it.

[The plugin's page](https://github.com/moss-n/small-hours/blob/v0.7.0/openclaw-plugin/README.md)
shows how to check that it works, what it does and does not do, and how to remove it. As with the
proxy, run a job that nobody watches in an isolated environment (below).

## Architecture

The diagram and the table show the proxy. With the plugin, Small Hours runs inside OpenClaw and is
no component of its own; the isolated environment, the model server and the task prompt are the
same.

![Recommended deployment: an isolated environment, a container or a virtual machine with no network access, holds the coding agent, its workspace, Small Hours and the model server. The coding agent sends every request with its full history to Small Hours, which forwards only what fits under the token limit to the model server, appends every clear to its record and keeps each session's state beside it.](https://raw.githubusercontent.com/moss-n/small-hours/v0.7.0/architecture.svg)

| Component | Role | Provided by |
|---|---|---|
| **Small Hours** | Proxy between the coding agent and the model server (`small_hours.py`); writes the record, each session's state and each session's view, and takes messages for a session from its inbox | This project |
| **Isolated environment** | A container or virtual machine that holds the workspace and has no network access | The user, set up once |
| **Model server** | An OpenAI-compatible server with the model loaded, such as llama.cpp's `llama-server` or Ollama | The user, set up once |
| **Coding agent** | Pi, OpenCode, or another agent that uses the Chat Completions API and sends its whole history with every request, with its endpoint set to Small Hours and its built-in compaction disabled | The user, set up once |
| **Task prompt** | The session's first message: the whole job as ordered steps, each with a command that checks it | The user, for each job |

The components that are set up once can be set up by hand, or by a coding assistant following
[SETUP.md](https://github.com/moss-n/small-hours/blob/v0.7.0/SETUP.md);
[USING-SMALL-HOURS.md](https://github.com/moss-n/small-hours/blob/v0.7.0/USING-SMALL-HOURS.md) is
the proxy's full guide.

The diagram shows the recommended deployment: the model server runs inside the isolated environment,
and nothing inside it has network access. When the model server has to run elsewhere, for example on
a host whose GPU the environment cannot use, the environment may reach that server and nothing else,
through a filter that admits chat completion requests only. Small Hours is such a filter where it is
the environment's only route to the server: it forwards chat completions and a short list of
read-only requests, and refuses the rest of the server's API.
[USING-SMALL-HOURS.md](https://github.com/moss-n/small-hours/blob/v0.7.0/USING-SMALL-HOURS.md), section 2, describes both deployments. Without an
isolated environment, do not leave a job running unattended.

## Requirements

For the plugin: **OpenClaw 2026.10.10**, the only version it has been tested with, in sessions that
run through its Gateway, and a model server as below. It needs nothing else.

For the proxy:

- **Python 3.9 or later.** Standard library only: Small Hours depends on no other package.
- **An OpenAI-compatible model server.** Tested with llama.cpp's `llama-server` (started with
  `--jinja`) and with Ollama 0.40. Small Hours also reads the context window that LM Studio and vLLM
  report, and their refusal of a request that is too long; neither has been tested beyond the unit
  tests.
- **A coding agent** that can use a custom OpenAI-compatible endpoint and whose built-in compaction
  can be turned off. Tested with Pi 1.6.0 and OpenCode 2.3.2.
- **An isolated environment** for the agent: a container runtime such as Docker, or a virtual
  machine. Recommended for every unattended job.

### Platform support

| Platform | Status |
|---|---|
| Linux | Tested on Ubuntu 24.04 with Python 3.12: every run listed under [Tested configuration](https://github.com/moss-n/small-hours/blob/v0.7.0/README.md#tested-configuration). The unit tests: on Debian 13 with Python 3.12 |
| Windows | Tested on Windows 10 with Python 3.9 and 3.13: the unit tests |
| macOS | Not tested. The code's platform-specific parts (the record's default location, the lock on the state folder, how the port is held) take the same path on macOS as on Linux |
| Windows Subsystem for Linux 1 | Works, with two differences, as its network calls follow Windows rules: another program can listen on Small Hours' port beside it, and an agent that hangs up is not always noticed. WSL 2 runs a Linux kernel and has neither |

## Quick start: the proxy

For Pi, OpenCode, OpenClaw's headless one-shot and other agents.
[SETUP.md](https://github.com/moss-n/small-hours/blob/v0.7.0/SETUP.md) has a section for each.

The commands below are those of the installed package. To run the files instead, write
`python3 small_hours.py` in place of `small-hours` and `python3 small_hours_try.py` in place of
`small-hours-try`; on Windows, `py` or `python` in place of `python3`.

### Once

1. **Set up the isolated environment:** a container or a virtual machine that holds the workspace and
   nothing else, with no credentials and no network access. Install what the job needs before
   closing it off. Run the model server inside it where possible; otherwise let the environment
   reach the model server and nothing else. Small Hours removes the point at which a full context
   window used to stop an agent, so an agent with shell access can run for hours without
   supervision. See [USING-SMALL-HOURS.md](https://github.com/moss-n/small-hours/blob/v0.7.0/USING-SMALL-HOURS.md), section 2.
2. **Install Small Hours** where it will run, as set out in
   [USING-SMALL-HOURS.md](https://github.com/moss-n/small-hours/blob/v0.7.0/USING-SMALL-HOURS.md), section 2.
   The package is attached to its [release on GitHub](https://github.com/moss-n/small-hours/releases/tag/v0.7.0):

   ```sh
   pipx install https://github.com/moss-n/small-hours/releases/download/v0.7.0/small_hours-0.7.0-py3-none-any.whl
   ```

   This provides two commands: `small-hours`, the proxy, and `small-hours-try`, the self-test.
   `uv tool install` with the same address does the same. Small Hours is released on GitHub only,
   not on PyPI. It depends on nothing but Python, so the two files `small_hours.py` and
   `small_hours_try.py` can also simply be copied and run.
3. **Run the self-test** against the model server:

   ```sh
   small-hours-try --upstream 127.0.0.1:8080 --model MODEL
   ```

   It takes a minute or two. It acts as an agent working through a synthetic job with a very low
   limit, so that several clears occur, and reports four results, each yes or no: the server
   reports token counts, the model writes its notes when asked, Small Hours keeps its position in
   the history, and the job completes. Nothing the model writes is executed.
4. **Configure the coding agent:** set its model server endpoint to the address Small Hours listens
   on (by default `http://127.0.0.1:8098/v1`), and turn off its built-in compaction, which would
   otherwise conflict with Small Hours. [USING-SMALL-HOURS.md](https://github.com/moss-n/small-hours/blob/v0.7.0/USING-SMALL-HOURS.md) gives the settings for Pi
   and OpenCode, and [examples/](https://github.com/moss-n/small-hours/blob/v0.7.0/examples/README.md) has complete configuration
   files for both, and for OpenClaw. OpenClaw differs in one setting: it has to be told a context
   window that its own count never reaches, not the real one.

### For each job

1. **Start Small Hours** with the model server's address:

   ```sh
   small-hours --upstream 127.0.0.1:8080
   ```

   `127.0.0.1:8080`, where llama.cpp's server listens unless told otherwise, is also Small Hours'
   default; Ollama listens on port 11434. Without a limit, Small Hours asks the model server for its
   context window and sets the limit to three quarters of it. llama.cpp's server, Ollama, LM Studio
   and vLLM report it, Ollama and LM Studio only while a model is loaded. llama.cpp's server in
   router mode (several models behind one server) reports a model's window only once that model is
   loaded; Small Hours starts in front of it all the same and takes each model's limit after the
   model's first response. Where the server reports none, give the limit yourself, three quarters
   of the window the model runs with (for 32,768: `--limit 24576`); Small Hours does not start
   without one. Once the model has answered, Small
   Hours checks the limit against that model's window, and lowers a limit set at or above it. Each
   option can be set in the environment instead (`SMALL_HOURS_UPSTREAM`, `SMALL_HOURS_LIMIT`; see
   [Configuration](https://github.com/moss-n/small-hours/blob/v0.7.0/README.md#configuration)).
2. **Write the task prompt:** what the project is, the rules, the steps in order, and for each step a
   command that reports whether it is done. After every clear this message is what the model
   receives again, verbatim, so it is the part that decides the outcome.
3. **Start the coding agent** with the task prompt. Inside an isolated environment it can run
   unattended; outside one, supervise it. Small Hours prints a line for each clear as it happens.
4. **Follow it, and correct it if needed** (optional), on the machine where Small Hours runs:

   ```sh
   small-hours watch                                   # what the model writes and the tools return, as it happens
   small-hours tell "The parser exists already: extend it rather than writing a new one."
   ```

   The message goes in with the model's next request, after what the running command returns, and
   stays in every clear's hand-over. `small-hours sessions` lists the sessions; `--session` picks one
   other than the one used last. All three find the sessions where Small Hours keeps them; for a
   Small Hours started with `--log` or `--live`, give them the same folder with `--live`.
5. **Review the result** when the agent stops, and run the checks. The record holds every clear with
   the notes the model wrote; Small Hours prints its path at startup (see
   [Configuration](https://github.com/moss-n/small-hours/blob/v0.7.0/README.md#configuration)). The notes quote what the model read, so handle the record with
   the same care as the workspace.

**llama.cpp and Ollama differ in one respect.** llama.cpp enforces the notes request: Small Hours
requires a call of its `notes` tool, and the response can be nothing else. Ollama 0.40 accepts the
request without enforcing it, so there the notes are requested but not guaranteed. When a response
contains no notes, Small Hours asks again, up to `SMALL_HOURS_TRIES` times, and records each attempt.

## Use cases

- **Jobs that outgrow the context window.** The model fits the hardware, but a job of an hour or
  more does not fit the model's context window.
- **Long sessions in OpenClaw with a local model.** The plugin acts where OpenClaw's own compaction
  would: the session goes on in OpenClaw's own interface, and what you wrote is handed back to the
  model word for word after every clear.
- **One-shot, unattended jobs.** Writing tests for a code base, porting a set of scripts, working
  through a checklist: the whole job is stated in one message, and no one needs to intervene.
- **Correcting a job without restarting it.** A person, or a program that supervises the agent,
  reads the session's view and sends a message when the model goes in circles or down a wrong path.
  The message is kept across every clear, so the correction holds for the rest of the job.
- **Keeping an existing agent.** Small Hours speaks the OpenAI Chat Completions API on both sides.
  It works behind an agent that uses that API with an endpoint of the user's choice, sends its whole
  history with every request, and can have its own compaction turned off. Tested with Pi and
  OpenCode.

## How it works

This section describes the proxy. The plugin does the same inside OpenClaw, where OpenClaw's own
count decides when a clear is due;
[its page](https://github.com/moss-n/small-hours/blob/v0.7.0/openclaw-plugin/README.md) says what
it does, point by point.

Small Hours sits between the coding agent and the model server, as the diagram shows.

1. **It counts.** Every request passes through, and Small Hours reads the token count of each
   response (prompt plus completion, as counted by the model server). When an agent streams without
   asking for the count, Small Hours asks for it and removes the chunk that carries only the count
   before the stream reaches the agent. Before forwarding a request, it also estimates the
   request's tokens from its size in bytes, at the ratio of tokens to bytes that the count gave for
   the previous request of the same session.
2. **At the limit, it asks for notes.** When the estimate for the agent's request reaches the limit,
   or the count of the previous response passed it, Small Hours first sends a request of its own:
   the conversation so far, and an instruction that the model can answer only by calling a `notes`
   tool with two fields: the notes (what is done, what was found, what remains) and the single next
   step. The estimate matters when one step adds many tokens at once: it finds the limit before
   that request goes out, while the window still has room for the notes, instead of one request
   later.
3. **It clears.** From then on the model server receives the task, the notes and the next step in
   place of the earlier history, followed by the agent's new messages.
4. **It repeats** each time the limit is reached.

```
what the model server receives

before a clear                         after a clear
┌────────────────────────────┐         ┌────────────────────────────┐
│ the task                   │         │ the task, verbatim         │
│ 200 messages of work       │  ────►  │ the model's notes          │
│ ...                        │         │ the next step              │
│ (the window is full)       │         │ (most of the window free)  │
└────────────────────────────┘         └────────────────────────────┘
```

The agent is not informed. It keeps its full history and keeps sending it; Small Hours finds its
position in every request.

Eight further functions:

- **It lets a person follow and correct a session.** Each session has a folder under
  `SMALL_HOURS_LIVE`. Its view, which `small-hours watch` prints as it grows, shows what the tools
  return and what the model writes as the model server streams it: its thinking, its text and its
  tool calls. `small-hours tell` puts a message into the session's inbox. Small Hours adds it to the
  session's next request, after what the tools returned, as a user message marked as sent during
  the work; from then on it stands at that place in every request, and every clear hands it over
  verbatim, after the task, the notes and the next step, as counting over the next step where the
  two differ. The agent is not informed, and the record holds each message.

- **It survives a restart.** Small Hours keeps what it knows of each session (its position in the
  history, the notes, the counts) in a file of the session's own as well as in memory, written
  after every request and every clear, and reads the files back at startup. When Small Hours is
  restarted in the middle of a job, the agent's next request continues where the job stood.
- **It keeps a waiting agent's stream open.** While Small Hours asks the model for its notes, the
  agent's request waits, for half a minute to several minutes. An agent that streams receives a
  comment line of the event stream every 10 seconds (`SMALL_HOURS_KEEPALIVE`), which stream readers
  skip; for an agent whose read timeout counts bytes, that keeps the request alive. Set the agent's
  own timeout longer than the notes take as well:
  [USING-SMALL-HOURS.md](https://github.com/moss-n/small-hours/blob/v0.7.0/USING-SMALL-HOURS.md)
  gives the settings for Pi and OpenCode.
- **It makes room when a request does not fit.** One step can take the history past the context
  window (several large tool results at once). The estimate usually finds the limit before such a
  request goes out; when it comes out low, the model server rejects the agent's request as too
  long. Small Hours does not pass that rejection on: it asks for the notes, clears, and sends the
  request again. When the request for the notes does not fit either, it is sent again
  smaller: first with every tool result cut to 2,000 characters, then with only the task and the last
  three steps. If even that does not fit, Small Hours clears without new notes, and the message in
  place of the history says that the latest work is in the files only. Other errors reach the agent
  unchanged.
- **It caps tool results.** A tool result longer than 12,000 characters (`SMALL_HOURS_RESULT_CHARS`) is
  forwarded as its beginning and its end, with a line that states what was left out and how to
  retrieve it. A single large file can no longer fill the window. The agent keeps the full result.
- **It forwards only what it should.** Besides chat completions, only the requests that
  `SMALL_HOURS_PASS` lists reach the model server: by default the model list and llama.cpp's
  `/props` and `/health`. Anything else, such as a model server's endpoints for downloading or
  deleting models, gets a 404 that names the setting.
- **It holds the limit below the model server's window.** Once a model has answered, Small Hours
  asks the model server for that model's context window. Where no limit is set, it takes three
  quarters of that window; a limit set at or above the window is lowered to three quarters of it. A
  model server that drops the oldest messages to make a request fit, as Ollama does, never lets its
  count reach a limit above its window, and the task is the first message dropped. Where the server
  reports no window, Small Hours warns when a request grew and the server's count did not.
- **It keeps a record, and says what it does.** One JSON line per decision; each clear includes the
  notes the model wrote. The console gets a line for each clear, each refusal of the model server,
  each change of the limit and each warning, without the notes.

## Why not the agent's own compaction?

An agent's own compaction, where it has one, asks the model to summarize the older conversation and
puts the summary in its place. Small Hours does the same at its core, with four differences:

- **The task is never summarized.** It goes back to the model verbatim after every clear, however
  many there are.
- **The notes have a fixed form, and they are forced.** The request for them offers one tool and
  requires a call of it, with what is done, what was found, what remains, and the single next step.
  llama.cpp's server holds the model to that call.
- **Tool results are capped** before they reach the model, so a single large file does not fill the
  window.
- **It behaves the same whichever agent is in front of it**, with a record of every clear and its
  notes, and it also works behind an agent that has no compaction of its own.

The first two hold for the plugin as well, where the fixed form is an answer of two fields whose
shape the request names; the last two are the proxy's. With the plugin, the user's later messages
go back to the model verbatim as well, the newest that fit into a set number of characters.

How the results compare with an agent's own compaction on the same job has been measured with Pi
on three kinds of job, and with OpenClaw on one: "When to use it" says what came of it, and
"Tested configuration" has each job. With other agents it has not been measured.

## Tested configuration

- **Model:** Qwen3.8-27B, 4-bit quantization, context window of 65,536 tokens, thinking limited to
  2,048 tokens per response.
- **Model server:** llama.cpp's `llama-server` with `--jinja`, on two GPUs with 24 GB of VRAM in
  total (RTX 5080 and RTX 3060 Ti).
- **Deployment:** Small Hours and the agent in a virtual machine (Ubuntu 24.04, Python 3.12) with no
  network access except to the model server, through a filter that admits chat completion requests
  only: the alternative deployment of [USING-SMALL-HOURS.md](https://github.com/moss-n/small-hours/blob/v0.7.0/USING-SMALL-HOURS.md), section 2.
- **Agents:** Pi 1.6.0 and OpenCode 2.3.2, each with its built-in compaction off; a limit of 49,152
  tokens.
- **Job:** unit tests for a 17,000-line application that had none, as twelve steps in one task
  prompt, unattended. It ran for 78 minutes with Pi and for 104 minutes with OpenCode, each time to
  its end.
- **The plugin:** the same model, model server and job, with OpenClaw 2026.10.10 through its
  Gateway, in a container with no network access except to the model server, and OpenClaw's tools
  cut down to five by its own settings. The job ran for 97 minutes, to its end, with five clears;
  each time the notes came at the first request. In a second job, of reading a repository and
  writing a report (32 minutes, to its end), three outputs were longer than the plugin's
  `longOutputs.maxChars` and kept whole, and in two of them the model read the next piece with the
  `read` call it was handed.

By the end, Pi and OpenCode were each sending more than a megabyte of history with every request,
five to seven times what the context window holds; the model server never received more than the
limit.

Against the agent's own compaction, each job once each way:

- **Model and agent:** Qwen4-35B-A3B at a 3-bit quantization, about 75 tokens per second, with the
  same context window, model server, GPUs and deployment; Pi 1.6.0, once with its own compaction as
  it comes (it compacts at 49,152 tokens and keeps the newest 20,000) and once behind the proxy with
  a limit of 49,152.
- **The job of tests above:** both finished all twelve steps in 38 minutes, and the tests each
  wrote noticed the same number of planted faults, 153 of 260.
- **An audit of a repository,** file by file and through its history, in twelve steps, with the
  findings kept in a ledger: Pi's own compaction finished in 78 minutes and found 10 of 14 planted
  items; Small Hours finished in 135 minutes and found 12 of 14. Summaries took 57% of the model's
  time, notes 42%.
- **A 3D model of a machine from its published documents,** ten steps with checks, pictures of the
  drawings read by the model, at most three hours: the results are under "When to use it". At three
  of that job's 28 clears, the request for notes was cut off at the end of the window while the
  model was still writing; the smaller request that follows held each time.
- **An earlier, smaller job of that kind with the 27B model:** Pi's own compaction wrote no file in
  45 minutes, when it was stopped.
- **The plugin against OpenClaw's own compaction,** the job of tests with the 35B model: the plugin
  finished all twelve steps, OpenClaw's own compaction eleven, and the tests they wrote noticed 144
  and 140 of the 260 planted faults. A clear took 49 to 80 seconds, a compaction 125 to 158.

This is one configuration, not a benchmark, and each job was run once in each form. With Ollama,
only the self-test has been run. The proxy in front of OpenClaw has been run with a stand-in for
the model only.

## Getting good results

Small Hours behaves the same way on every run. Three things outside it decide the outcome:

- **The task prompt contains the whole job:** what the project is, the rules, the steps in order,
  and for each step a command that reports whether it is done. After every clear it is, with the
  messages sent by `small-hours tell`, the only instruction the model receives verbatim.
- **The checks define "done".** The model stops when the check commands pass. A requirement that
  no check tests is not enforced.
- **The limit fits the context window**, and the agent's built-in compaction is off. Small Hours
  checks the first where the model server reports its window. With the plugin, the same thing is
  one setting of OpenClaw's: the context window it is told is the one the model server really has.

[USING-SMALL-HOURS.md](https://github.com/moss-n/small-hours/blob/v0.7.0/USING-SMALL-HOURS.md) covers each setting and its rationale, the Pi and
OpenCode configuration, a task-prompt template to give to the assistant that writes the jobs, and
how to read the record.

## Limitations

These are the proxy's. The plugin's are on
[its page](https://github.com/moss-n/small-hours/blob/v0.7.0/openclaw-plugin/README.md), under
"What it does not do".

- **One-shot jobs, not chat.** Only the session's first message and the messages sent with
  `small-hours tell` are carried across clears. A message the agent itself sends during the session
  (a person typing into the agent) reaches the model and is not preserved after the next clear.
- **A message waits for the next request.** `small-hours tell` does not interrupt the model: the
  message goes in when the agent sends its next request, after the running command and the model's
  current response end. A session that has ended takes in no more messages. A message holds at most
  4,000 characters, and a clear hands over the newest 8,000 characters of them.
- **Whoever can write the inbox can steer the session.** The view and the inbox are in the user's
  own folders (mode 0700 where the system has such rights), on the machine where Small Hours runs.
  The view holds what the tools return; handle it with the same care as the workspace.
- **Not a sandbox.** Small Hours changes what the model receives, not what the agent can do.
  Isolation is the job of the deployment (see [Architecture](https://github.com/moss-n/small-hours/blob/v0.7.0/README.md#architecture)).
- **No authentication.** Small Hours listens on `127.0.0.1` by default. Any client that can reach
  its port can use the model server through it.
- **Only chat completions are managed.** Requests in other API formats, such as OpenAI's Responses
  API (`/v1/responses`) or the Messages API that Claude Code uses (`/v1/messages`), get no memory
  management. They, and every other request that is not a chat completion, are refused with
  a 404 unless `SMALL_HOURS_PASS` lists them; a listed request reaches the model server unchanged, so
  list only what the agent needs.
- **The task is the first user message.** Small Hours carries the session's first user message
  across clears, verbatim, as the task. An agent that puts something else there, such as a
  description of its environment, has that carried in the task's place, and the task then lives on
  only in the notes.
- **The cap covers tool results only.** It cuts messages of the role `tool`. An agent that hands
  back what its tools read in another form, such as a message of the user's, gets no cap.
- **A window the model server does not report.** Where the model server reports no context window
  for the model, a limit set by hand is not checked. A server that drops the oldest messages to make
  a request fit, instead of refusing it, then never lets its count reach a limit above its window,
  and the task is dropped first, without an error. Small Hours warns on the console and in the
  record when a request grew by 2,000 bytes or more and the server's count did not grow; it changes
  nothing by itself.
- **A restart without the state folder loses the position.** Small Hours restores each session from
  the folder `SMALL_HOURS_STATE` names. With that set to `off`, or when the folder does not survive
  the restart (a container recreated without a volume for it), the agent's next request carries its
  full history; when the model server rejects it as too long, Small Hours clears with notes written
  from the task and the last three steps alone, and the job continues with less to go on.
- **Keep-alive needs streaming.** An agent that asks for whole responses rather than a stream
  receives nothing while the notes are written, and a short timeout on its side can end the request.
  For a streamed request, an error that occurs after the first keep-alive line reaches the agent as
  an `error` event in the stream, since the HTTP status (200) has been sent by then.
- **The estimate is not a count.** It assumes that new text holds as many tokens per byte as the
  session's text so far. Text that is denser in tokens, such as long runs of symbols or some
  scripts and languages, makes it come out low; the count of the response then finds the limit one
  request later. Pictures are left out of the estimate, because a model counts a picture by its
  pixels, not its bytes; a picture's tokens enter it only through the next count. A session's first
  request has no estimate.
- **A response cut off at the end of the window.** Small Hours acts on a rejection. A request that
  fits the window but leaves too little room for the response gets a response cut off where the
  window ends, and that reaches the agent as it is. Whether the agent continues after it depends on
  the agent.
- **Sessions with identical histories.** Two concurrent sessions whose histories are identical,
  tool call IDs included, cannot be told apart without the `X-Small-Hours-Session` header.
- **The notes can carry what the model read.** The notes are the model's own account of the files
  and outputs it read, and the next step is its own choice. Text in the workspace that addresses the
  model as instructions can find its way into the notes, and from there into every request until
  the next clear. Small Hours does not filter the notes: the isolated environment and the checks in
  the task prompt are what limit the effect.
- **Note quality depends on the model.** Small Hours guarantees that the notes are requested and,
  with a server that enforces `"tool_choice": "required"` (such as llama.cpp), that they are written.
  Their content, and the choice of next step, are the model's.
- **No judgment of the work, no time limits.** Small Hours runs no checks and does not limit how
  long a command or a session runs. The quality of the result depends on the model and on the checks
  in the task prompt.

## Configuration

Every setting is an option of the command line and an environment variable: `--limit 49152` and
`SMALL_HOURS_LIMIT=49152` are the same, and where both are given, the option wins. With llama.cpp's
server on its default port none needs to be set; for another server, give `--upstream`, and
`--limit` for a server that does not report its context window. An empty value leaves a setting at
its default (for `--pass` and `--session-header` it means none), and a value Small Hours cannot read
stops it at startup with a message that names the option or the variable it came from.
`small-hours --version` prints the version, and `--help` every option with its variable and its
default.

| Option | Variable | Default | Description |
|---|---|---|---|
| `--upstream` | `SMALL_HOURS_UPSTREAM` | `127.0.0.1:8080` | Model server address, `host:port`, plain HTTP (`http://` before it is accepted; `https://` and a path are not) |
| `--limit` | `SMALL_HOURS_LIMIT` | Three quarters of the context window the server reports | Token count at which the context counts as full: the count of the previous response (prompt plus completion, as counted by the server), or the estimate for the request about to be forwarded. When not set, Small Hours asks the model server for its window at startup and takes three quarters of it, and once a model has answered, three quarters of that model's own window. llama.cpp's server, Ollama, LM Studio and vLLM report their window, Ollama and LM Studio only while a model is loaded; llama.cpp's server in router mode reports a model's window once that model is loaded, and Small Hours starts in front of it without one, taking each model's limit after the model's first response; for a server that reports none, it must be set. A limit that is set is checked too: at or above the window the server reports for a model, it is lowered to three quarters of that window, and the console says so |
| `--addr`, `--port` | `SMALL_HOURS_ADDR`, `SMALL_HOURS_PORT` | `127.0.0.1`, `8098` | Address and port Small Hours listens on |
| `--pass` | `SMALL_HOURS_PASS` | `GET /v1/models, GET /models, GET /props, GET /health` | Requests other than chat completions that are forwarded unchanged, separated by commas: a path, with `GET` or `POST` before it (`GET` when none is given), compared without its query. `*` forwards every GET and POST request; an empty value, none. Anything not listed gets a 404 |
| `--result-chars` | `SMALL_HOURS_RESULT_CHARS` | `12000` | Maximum characters of one tool result (a message of the role `tool`) forwarded to the model; `0` disables the cap |
| `--log` | `SMALL_HOURS_LOG` | See below | Path of the record |
| `--state` | `SMALL_HOURS_STATE` | `small-hours-sessions` beside the record | Folder that holds a file of each session's state: its position, the notes and the counts, with the session's first message and the notes verbatim. Read at startup, so that a restart continues every session. `off` keeps no state. Files unused for 30 days are deleted at startup |
| `--live` | `SMALL_HOURS_LIVE` | `small-hours-live` beside the record | Folder that holds a folder for each session: its view (`view.txt`, which `small-hours watch` prints) and its inbox (`inbox/`, where `small-hours tell` puts a message). `off` writes no view and takes no messages. Folders unused for 30 days are deleted at startup |
| `--keepalive` | `SMALL_HOURS_KEEPALIVE` | `10` | Seconds between keep-alive lines (event-stream comments) sent to a streaming agent while its request waits for the notes; `0` sends none |
| `--session-header` | `SMALL_HOURS_SESSION_HEADER` | `X-Small-Hours-Session` | Request header that names a session; requests with different values never share a memory. Needed only when two sessions with the same first message run at the same time |
| `--tries` | `SMALL_HOURS_TRIES` | `3` | Attempts to obtain the notes before forwarding without a clear. A request for the notes that does not fit the window does not count: it is sent again smaller |
| `--timeout` | `SMALL_HOURS_TIMEOUT` | `1800` | Seconds to wait for the model server |
| `--always` | `SMALL_HOURS_ALWAYS` | `0` | `1` clears at every request; for testing only |

**Default record location:**

- Linux and macOS: `$XDG_STATE_HOME/small-hours/small-hours.jsonl`, or
  `~/.local/state/small-hours/small-hours.jsonl` when `XDG_STATE_HOME` is not set to an absolute
  path. The folder is created with mode 0700, and a record file that Small Hours creates gets mode
  0600.
- Windows: `%LOCALAPPDATA%\small-hours\small-hours.jsonl`. The file inherits the permissions of
  `%LOCALAPPDATA%`, which by default only the user account and the system's administrators can
  read.

**Default state location:** the folder `small-hours-sessions` in the folder of the record. Its files
hold each session's first message and the notes verbatim. On Linux and macOS the folder is created
with mode 0700, and each file gets mode 0600; on Windows they inherit the permissions of the folder
they are in.

**One Small Hours per record.** While Small Hours runs, it holds a lock on its state folder; a
second Small Hours with the same record, or the same `SMALL_HOURS_STATE`, exits at startup with a
message that names both settings. Give each one its own `SMALL_HOURS_LOG` (and its own
`SMALL_HOURS_PORT`).

If the record cannot be written, Small Hours exits at startup with a message that names `SMALL_HOURS_LOG`;
if the state folder cannot be created or written, with one that names `SMALL_HOURS_STATE`; if its
port is in use, with one that names `SMALL_HOURS_PORT`. The record is never trimmed: Small Hours
opens it only for the moment of each write, so it can be moved or deleted at any time, and the next
line starts a new file.

## Files

| File | Description |
|---|---|
| `small_hours.py` | The proxy; installed, the command `small-hours` |
| `small_hours_try.py` | Self-test: reports within a minute or two whether a model server and model work with Small Hours; installed, the command `small-hours-try` |
| `pyproject.toml` | The package's description, for pip and the package index |
| `openclaw-plugin/` | The plugin for OpenClaw: its code (`index.js`), its manifest and package file, its own page and a copy of the license. The folder is what `openclaw plugins install` takes |
| `SETUP.md` | Every way to run Small Hours, step by step, each step with a check; written so that a coding assistant can carry it out |
| `USING-SMALL-HOURS.md` | The proxy's full guide: deployment, settings, writing task prompts, reading the record |
| `examples/` | Complete configuration files for OpenClaw (for the plugin, and for the proxy), Pi and OpenCode |
| `architecture.svg` | The deployment diagram |
| `tests/` | Unit tests against a stub model server; no model or GPU required (`python3 -I tests/test_small_hours.py`). The plugin's checks run against a pretend OpenClaw and need Node 20 or later (`node tests/test_openclaw_plugin.mjs`); the Python tests run them where Node is found |
| `CHANGELOG.md` | Changes by version |
| `LICENSE` | MIT license |

## License

MIT. See [LICENSE](https://github.com/moss-n/small-hours/blob/v0.7.0/LICENSE).
