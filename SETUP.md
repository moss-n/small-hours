# Setting up Small Hours

This page takes each way of running Small Hours from nothing to a setup that has been checked. It
is written to be carried out step by step, by a coding assistant or by a person who wants every
step spelled out. What Small Hours is, and which way suits which agent, is on the
[front page](README.md). The plugin has [a page of its own](openclaw-plugin/README.md), and the
proxy [a full guide](USING-SMALL-HOURS.md).

## How to read this page

Each step has up to four parts:

- **Do:** the command, or the change.
- **Check:** how to see that it worked, with what the program prints.
- **If skipped or wrong:** what happens then, and where it shows.
- **Undo:** how to take the step back.

What this page says about an agent or a model server carries a mark that says how it is known:

| Mark | How it is known |
|---|---|
| `[model]` | Run with a real model, in the tested configuration (section 9) |
| `[stand-in]` | Run with the agent itself, in the version section 9 names, against a small server that answers by a script in the model's place. It shows what the agent does, not what a model does |
| `[docs]` | Read in the agent's own documentation or code, and not run |

Where a consequence follows from the above and was not run, the page says "not run".

Words in capitals stand for values of yours: `SERVER` is the model server's address
(`127.0.0.1:8080` for llama.cpp's server unless it was told otherwise), `MODEL` the name the model
server knows the model by, and `WINDOW` the context window the model runs with, in tokens.

### For an assistant: ask first

If you are setting this up for someone, these steps are theirs to allow. Ask before each, and say
what it changes:

1. **Installing the plugin** (step 1.2). A plugin is code that runs inside OpenClaw with
   OpenClaw's rights. The flags `--force` and `--accept-capabilities` answer OpenClaw's two
   questions in the user's place: add them only after the user has said yes.
2. **Changing an agent's configuration** (steps 1.3, 1.4, 3.1, 4.1, 5.1 and 6.2). Keep a copy of
   the file first, and say which settings change.
3. **Restarting OpenClaw's Gateway** (step 1.5). It interrupts whatever its sessions are doing.
4. **Using the model** (steps 1.6 and 2.3). Each takes the model server for a minute or two.
5. **Leaving a job to run unattended.** Only in an isolated environment (step 0.2).

## Which way

| The agent | The way | Sections |
|---|---|---|
| OpenClaw, in sessions that run through its Gateway: `openclaw agent` from the command line `[model]`, its chat page `[stand-in]`, and its apps `[docs]` | The plugin | 0, 1 |
| OpenClaw's headless one-shot, `openclaw agent exec` | The proxy | 0, 2, 3 |
| Pi | The proxy | 0, 2, 4 |
| OpenCode | The proxy | 0, 2, 5 |
| Another agent that uses the Chat Completions API | The proxy | 0, 2, 6 |

Use one way for one agent. The two together, the proxy between the model server and an OpenClaw
that has the plugin, have not been tried.

Both ways do the same at their core: when the conversation is about to outgrow the model's context
window, the model is asked for its notes, and from then on it is sent the task, word for word, and
those notes in place of what came before. They differ in what a clear keeps of what you wrote
later. The plugin hands back your messages: the first whole, then the newest of the later ones, as
many as fit into a set number of characters. The proxy hands back the session's first message, and
the messages sent with `small-hours tell`. The plugin's page has
[the whole comparison](openclaw-plugin/README.md#how-it-differs-from-the-proxy).

## 0. Before any way

### 0.1 A model server, and three facts about it

**Do:** have a local model server running that speaks the OpenAI Chat Completions API, with a
model that calls tools. Tested: llama.cpp's `llama-server`, started with `--jinja`. Note its
address (`SERVER`), the model's name (`MODEL`) and its context window (`WINDOW`):

```sh
curl -s http://SERVER/v1/models     # "id" is MODEL
curl -s http://SERVER/props         # llama.cpp: "n_ctx", under "default_generation_settings", is WINDOW
curl -s http://SERVER/api/ps        # Ollama: "context_length" of the loaded model is WINDOW
```

**Check:** `MODEL` is a name the first command lists, and `WINDOW` is the window the model runs
with, not the one it was trained for (llama.cpp's server lists that one too, as `n_ctx_train`).

**If wrong:** the proxy asks the model server for its window itself, and needs `WINDOW` from you
only where the server reports none. The plugin cannot ask: OpenClaw believes the number it is given
(step 1.3).

### 0.2 A place to run the job

**Do:** for a job that runs unattended, put the agent into an isolated environment: a container or
a virtual machine that holds the workspace and nothing else, with no credentials and no network
access beyond the model server. [USING-SMALL-HOURS.md](USING-SMALL-HOURS.md), section 2, describes
two such deployments.

**If skipped:** Small Hours works the same on an ordinary machine. It takes away the point at
which a full context window used to stop an agent, so an agent with a shell then works for hours
with that machine's files and network, and nothing restricts it but the person watching. Do not
leave such a job alone.

## 1. OpenClaw: the plugin

For OpenClaw sessions that run through its Gateway. The Gateway is part of OpenClaw, the service
its chat and its apps talk to `[docs]`: there is nothing to write and nothing to run besides
OpenClaw itself. The plugin is one JavaScript file with no dependency. It needs no Python and no proxy.

Written for OpenClaw 2026.10.10, and tested with that version only `[model]`.

Run every command as the user, and on the machine or in the container, that OpenClaw's Gateway
runs as: OpenClaw keeps its configuration and its plugins under that user's `~/.openclaw`.

### 1.1 Get the plugin's folder

**Do:**

```sh
git clone --depth 1 --branch v0.7.0 https://github.com/moss-n/small-hours.git
```

**Check:** `small-hours/openclaw-plugin` holds `index.js`, `openclaw.plugin.json`, `package.json`,
`README.md` and `LICENSE`. `openclaw --version` prints `OpenClaw 2026.10.10`, or a later version.

**Undo:** delete the folder `small-hours`. After step 1.2 OpenClaw has a copy of its own.

### 1.2 Install it

**Do**, in a terminal:

```sh
openclaw plugins install small-hours/openclaw-plugin
```

OpenClaw wants two things confirmed: that you trust a source outside its registry, and what the
plugin registers (a context engine, and nothing else). In a terminal it warns and asks `[docs]`.
Where no terminal is attached it refuses, until the command says both `[stand-in]`:

```sh
openclaw plugins install small-hours/openclaw-plugin --force --accept-capabilities
```

OpenClaw copies the folder to `~/.openclaw/extensions/small-hours`, enables the plugin and puts it
into its context-engine slot. Among the lines it prints `[stand-in]`:

```
WARNING - Installing plugin from local path: ...
Plugin manifest id "small-hours" differs from npm package name "small-hours-openclaw"; using manifest id as the config key.
Installed plugin: small-hours
Saved for the next Gateway start.
```

The first two are expected. Where a Gateway is running, the last line is
`Applied in Gateway generation N.` instead: that Gateway has loaded the plugin already.

**Check** `[stand-in]`:

```sh
openclaw plugins list                              # a row: Small Hours, small-hours, enabled, 0.7.0
openclaw config get plugins.slots.contextEngine    # small-hours
```

**If skipped:** the settings of step 1.3 then name a plugin that is not there, and nothing stops
the job `[stand-in]`. `openclaw config patch` prints
`plugins.entries.small-hours: plugin not found: small-hours (stale config entry ignored; remove it from plugins config)`,
`openclaw config validate` still says that the configuration is valid, with that warning, and a
turn runs: with OpenClaw's own engine and its own compaction. The one sign is a line in the
Gateway's log: `Context engine "small-hours" degraded to "legacy" for this logical turn`.

**Undo:** section 8.

**Instead of a copy**, `openclaw plugins install -l small-hours/openclaw-plugin` makes OpenClaw
load the folder where it lies (`Linked plugin path: ...`), with the same two confirmations
`[stand-in]`. The folder must then stay where it is.

### 1.3 Give OpenClaw its settings

Two settings are needed. The file
[examples/openclaw-plugin/openclaw.json](examples/openclaw-plugin/openclaw.json) holds both, with a
provider for llama.cpp's server and a few settings more for a job that runs for hours;
[examples/README.md](examples/README.md) says what each of its lines is for.

**Do:**

1. Keep a copy of your `openclaw.json` as it is now (`openclaw config file` prints its path). It is
   the way back.
2. Copy the example, and in the copy replace `your-model` by `MODEL` (in two places: the model's
   `id`, and after the slash in `agents.defaults.model.primary`), the address in `baseUrl` by
   `http://SERVER/v1`, and `contextWindow` by `WINDOW`.
3. Apply the copy, first as a dry run:

   ```sh
   openclaw config patch --file COPY --dry-run    # Dry run successful: N update(s) validated against ~/.openclaw/openclaw.json.
   openclaw config patch --file COPY              # Applied N config update(s). ...
   ```

Two things to know before applying it. The example calls its provider `local`: where you already
have a provider of that name, give the example's another name, in the same two places. And it
makes its model the default for your agents (`agents.defaults.model.primary`): take that line out
of the copy to keep your default, and choose `local/MODEL` for the session that does the job.

Where OpenClaw already has a provider for your model server, the two settings alone are enough
`[stand-in]`:

```sh
openclaw config set 'models.providers.PROVIDER.models[0].contextWindow' WINDOW --strict-json
openclaw config set agents.defaults.compaction.timeoutSeconds 900 --strict-json
```

**Check** `[stand-in]`:

```sh
openclaw config validate                                                # Config valid: ~/.openclaw/openclaw.json
openclaw config get 'models.providers.local.models[0].contextWindow'    # WINDOW
openclaw config get agents.defaults.compaction.timeoutSeconds           # 900
openclaw config get plugins.entries.small-hours                         # "enabled": true, and its settings
```

OpenClaw refuses a setting of the plugin's that the plugin does not know, and a value outside its
range (`must not have additional properties`, `must be >= 1`) `[stand-in]`.

A long output of a command needs no setting: the plugin keeps the whole of a result of `exec` or
`process` longer than 12,000 characters in a file, and hands the model its first and last lines and
the `read` call for the rest, in the place of OpenClaw's own cut `[stand-in]`; the model read the
next piece with that call `[model]`. OpenClaw lets a plugin do this only where the plugin is
enabled on purpose; being named in the context-engine slot counts `[docs]`. To switch it off:
`openclaw config set plugins.entries.small-hours.config.longOutputs.enabled false --strict-json`.

**If skipped or wrong:**

| Setting | What happens |
|---|---|
| `contextWindow` above the window the model runs with | OpenClaw asks for a clear when its own count comes near the number it was told: too late, or never. The model server then refuses the request or drops its beginning, as that server does. Not run |
| `contextWindow` below it | Clears come sooner than they need to. Each costs a request for the notes. Not run |
| `agents.defaults.compaction.timeoutSeconds` left out | OpenClaw ends a compaction after 180 seconds `[docs]`, and the request for the notes with it: nothing is cleared, the turn ends, and OpenClaw says `Auto-compaction timed out before the next model request.` The plugin's record then holds `NO CLEAR`, and its `why` begins "OpenClaw ended the compaction after" `[stand-in]`, tried with a shorter limit. One clear took one and a half to three minutes in the tested configuration `[model]` |
| `notesTokens` (the example sets 8192; the plugin's default is 4096) | A model that thinks before it answers spends these tokens on its thinking too. An answer cut off before its notes is asked for again, and after `notesAttempts` answers without notes the clear goes on without them: `CLEAR WITHOUT NOTES` in the record `[stand-in]` |
| `agents.defaults.heartbeat.every` (the example sets `0m`) | OpenClaw starts a turn of its own every 30 minutes `[docs]`. On one local model server that turn and the job wait for each other |
| `skills.workshop.autonomous.mode` (OpenClaw's default is `auto`; the example leaves it alone) | After ten of the model's steps in a session, and 30 seconds with no turn running, OpenClaw reviews the conversation in the background to learn skills from it: one more run of the model `[docs]`. The review is handed OpenClaw's whole record of the conversation, not what the model was last sent. Where that is more than the line for a clear, OpenClaw asks the plugin to compact the review's own session, which holds no message of the user's: nothing is cleared, and the review ends before any request to the model, with `skill experience review failed` in the Gateway's log and `NO CLEAR` in the plugin's record. The session that was reviewed goes on as before `[stand-in]`. `openclaw config set skills.workshop.autonomous.mode off` stops the reviews `[docs]` |
| `longOutputs.maxChars` above OpenClaw's own cut (16,000 characters for windows under 100,000 tokens `[docs]`) | OpenClaw cuts what the plugin hands on: the output's last lines and the line that names the file are lost. Not run |
| `tools.exec.timeoutSeconds` (the example sets 10800) | OpenClaw ends a command of the agent's after 1,800 seconds `[docs]`. The example gives a command three hours |
| The provider's `timeoutSeconds` (the example sets 900) | OpenClaw gives up on a local model server that sends nothing for 300 seconds `[docs]`. A model that reads a full window before its first word can take longer |

**Undo:** put back the copy of `openclaw.json` from point 1, or take single settings out with
`openclaw config unset PATH`.

### 1.4 Optional: a smaller prompt

OpenClaw sends its instructions and the descriptions of all its tools with every request. With the
thirteen tools OpenClaw 2026.10.10 comes with, that is about 8,100 tokens (an estimate: a quarter
of the request's bytes `[stand-in]`); with five tools, about 3,200 by the model server's count
`[model]`. On a small window, the difference is room for the work.

**Do:** apply [examples/openclaw-plugin/smaller-prompt.json](examples/openclaw-plugin/smaller-prompt.json)
the same way (`openclaw config patch --file ... --dry-run`, then without). It leaves the agent the
tools `read`, `write`, `edit`, `exec` and `process`, and switches off OpenClaw's skills, its memory
plugin and memory search, its web search and web fetch, its tool search, its elevated tools, and
its adding of the workspace's own files, such as `AGENTS.md`, to the prompt.

This is for an OpenClaw that does one job. On an OpenClaw you also use for other things it takes
away what those things need: say so before applying it.

**Check:** `openclaw config get tools.allow` lists the five tools `[stand-in]`.

**If skipped:** the plugin works with OpenClaw as it comes, with all thirteen tools `[stand-in]`.
Both jobs with a model ran with this file applied `[model]`.

**Undo:** the copy of `openclaw.json` from step 1.3.

### 1.5 Restart the Gateway, where a command said so

After every change `openclaw config` prints whether a restart is needed: `Restart the gateway to
apply.`, or `Change will apply without restarting the gateway.` The install's
`Saved for the next Gateway start.` means the same as the first.

**Do:** `openclaw gateway restart` `[docs]`, or restart it the way it is run on your machine (a
service, a container).

**Check** `[stand-in]`, with the Gateway running:

```sh
openclaw plugins inspect small-hours --runtime --json
```

Its `"capabilities"` hold one entry, of the kind `"context-engine"` with the id `"small-hours"`,
and its `"diagnostics"` are empty.

### 1.6 Check it with one clear

This uses the model: two short turns and one request for the notes.

**Do** `[stand-in]`:

```sh
openclaw agent --session-id small-hours-check --message "Answer with the one word: ready."
openclaw sessions --json                                           # the session's key; here it ends in :small-hours-check
openclaw sessions compact "agent:main:explicit:small-hours-check"  # Compacted session ... (N → M tokens).
openclaw agent --session-id small-hours-check --message "Answer with the one word: done."
```

**Check:** the plugin's record, `~/.openclaw/agents/main/agent/small-hours/record.jsonl` (`main` is
the agent where none was made). This prints how many lines of each kind it holds, and nothing of
what was written in the session:

```sh
grep -o '"event":"[^"]*"' ~/.openclaw/agents/main/agent/small-hours/record.jsonl | sort | uniq -c
```

It must show one `notes asked`, one `clear` and one `assembled`. In the `notes asked` line,
`"notes":true` says that the model's answer held its notes. The `clear` line's `handoff` is the
message the model is sent from now on in place of what was cleared; it begins "Your memory was
full, so everything before this message has been CLEARED on purpose".

**If it shows something else:**

| The record | Means |
|---|---|
| No file, or no new line | The plugin is not in use: step 1.2's check, step 1.5, and the Gateway's log for `degraded to "legacy"`. Or the session did not run through the Gateway |
| `NO CLEAR` | Nothing was cleared. Its `why` says which: the model server did not answer, OpenClaw ended the compaction (step 1.3), or the session held no message of the user's (a session of OpenClaw's own, such as its background review: step 1.3's table) |
| `CLEAR WITHOUT NOTES` | The model answered `notesAttempts` times without notes. `answer_begins` in the `notes asked` lines shows how each answer began; raise `notesTokens` where they were cut off |

In a long session nothing is asked for by hand: the `clear` lines come by themselves, with
`"trigger":"budget"`, each time OpenClaw's count passes three quarters of the window it was told
`[model]`.

### 1.7 A new version

**Do:** get the new folder (step 1.1, with the new version's tag) and install it again with
`--force`, which lets OpenClaw write over its copy; without a terminal, with `--accept-capabilities`
as before `[stand-in]`. The plugin's settings and the slot stay. `openclaw plugins update` passes
over a plugin that was installed from a folder (`Skipping "small-hours" (source: path).`).

## 2. The proxy: install and start it

For every way but the plugin. The proxy is one Python file that uses the standard library only.

### 2.1 Python

**Check:** `python3 --version` (on Windows `py --version`) prints 3.9 or later.

### 2.2 Install it

**Do**, where the agent runs:

```sh
pipx install https://github.com/moss-n/small-hours/releases/download/v0.7.0/small_hours-0.7.0-py3-none-any.whl
```

`uv tool install` with the same address does the same. Small Hours is released on GitHub only: do
not install it by its name from a package index. Without either tool, copy `small_hours.py` and
`small_hours_try.py` from the repository and run them with `python3`, which is all the package
does.

**Check:** `small-hours --version` prints `small-hours 0.7.0`.

**Undo:** `pipx uninstall small-hours`.

### 2.3 Try it against the model server

This uses the model, for a minute or two.

**Do:**

```sh
small-hours-try --upstream SERVER --model MODEL
```

It plays an agent that works through a made-up job with a very low limit, so that several clears
happen. Nothing the model writes is run.

**Check:** four results, each yes or no: the server reports token counts, the model writes its
notes when asked, Small Hours keeps its position in the history, and the job completes.
[USING-SMALL-HOURS.md](USING-SMALL-HOURS.md), section 5, says what each no means.

**If skipped:** the first real job is the test.

### 2.4 Start it

**Do**, and leave it running for as long as the agent works:

```sh
small-hours --upstream SERVER
```

**Check:** its first line names the version, where it listens (`127.0.0.1:8098` unless told
otherwise), the model server, and the limit, for example
`full from 49152 tokens (three quarters of the window of 65536 tokens that the model server reports at /props)`.

**If the model server reports no window,** Small Hours does not start, and says so: give it the
limit, three quarters of `WINDOW` (`--limit 49152` for a window of 65,536). In front of llama.cpp's
server in router mode it starts without one, and takes each model's window after that model's
first answer.

**If it is not running** when the agent starts, the agent's requests are refused at
`127.0.0.1:8098`: nothing reaches the model server by another route.

Every setting is in [USING-SMALL-HOURS.md](USING-SMALL-HOURS.md), section 2.

## 3. The proxy in front of OpenClaw

For `openclaw agent exec`, OpenClaw's headless one-shot. It runs without the Gateway and uses no
context engine: with the plugin installed, OpenClaw's own compaction ran there and the plugin
wrote nothing `[stand-in]`. It also works for sessions through the Gateway, with the limits of
step 3.3.

Everything in this section has been run with a stand-in for the model, in OpenClaw 2026.10.10. No
job with a real model has been run this way.

### 3.1 Point OpenClaw at Small Hours

**Do:** keep a copy of your `openclaw.json` (`openclaw config file` prints its path). Copy
[examples/openclaw-proxy/openclaw.json](examples/openclaw-proxy/openclaw.json), replace `your-model`
by `MODEL` in its two places, and apply the copy:

```sh
openclaw config patch --file COPY --dry-run
openclaw config patch --file COPY
```

The plugin must not be in the slot at the same time: `openclaw config get
plugins.slots.contextEngine` prints `small-hours` where it is (section 8 takes it out).

**What the file sets, and what happens without it:**

| Setting | Why |
|---|---|
| A provider at `http://127.0.0.1:8098/v1` | Small Hours' address, in place of the model server's |
| `contextWindow`: 1000000000 | **Not the real window.** OpenClaw counts its whole history itself. Told the real window, it compacts that history by itself when its own count passes it, even with its compaction off, and what Small Hours then hands on as the task is OpenClaw's summary `[stand-in]`. A number its count never reaches prevents that |
| `agents.defaults.compaction.enabled`: false | No compaction of OpenClaw's own at the end of a turn |
| The provider's `timeoutSeconds`: 1800 | OpenClaw's request waits while the notes are written. As long as Small Hours itself waits for the model server |
| `agents.defaults.heartbeat.every`: `0m`, `tools.exec.timeoutSeconds`: 10800 | As in step 1.3 |

**Check:** `openclaw config validate`, then `openclaw config get
agents.defaults.compaction.enabled` prints `false`.

**Undo:** put back the copy of `openclaw.json`.

### 3.2 Run a job, and see a clear

**Do:** start Small Hours (step 2.4), then the job:

```sh
openclaw agent exec --message-file TASK.md --cwd WORKSPACE --timeout SECONDS
```

`--timeout` is the time the job may take: without it, OpenClaw ends the run after 600 seconds
`[docs]`.

**Check** `[stand-in]`: Small Hours prints a line for each clear,
`Small Hours: session ...: clear 1: 42 messages (47652 tokens at the last count) replaced by the task and the model's notes`,
and no request of OpenClaw's for a summary reaches the model server.

### 3.3 What to know before a long job this way

- **A job is one message.** Small Hours carries the session's first message across every clear,
  and the messages sent with `small-hours tell`. A second message typed into the same OpenClaw
  session reaches the model, and is gone after the next clear unless the notes hold it
  `[stand-in]`.
- **A turn that OpenClaw starts by itself is a new session to Small Hours.** Through the Gateway,
  OpenClaw starts a turn of its own when a command it left running has ended. It words the
  beginning of that request differently, and Small Hours tells sessions apart by how they begin:
  it takes such a turn for a session it has not seen, and the notes it held are not used for it
  `[stand-in]`.
- **In the one-shot, a command still running when the model ends its turn is ended** `[stand-in]`.
  Have the job's commands run to their end before the model stops.

## 4. The proxy in front of Pi

Tested with Pi 1.6.0 `[model]`.

### 4.1 Point Pi at Small Hours

**Do:** merge the two example files into Pi's own, rather than replacing those:

| Example file | Pi's file | What to change |
|---|---|---|
| [examples/pi/models.json](examples/pi/models.json) | `~/.pi/agent/models.json` | The model's `id`: `MODEL`. `contextWindow`: `WINDOW`, the window the model server really has |
| [examples/pi/settings.json](examples/pi/settings.json) | `~/.pi/agent/settings.json` | `defaultModel`: `MODEL` |

**What they set, and what happens without it:**

| Setting | Why |
|---|---|
| The provider's `baseUrl`: `http://127.0.0.1:8098/v1` | Small Hours' address, in place of the model server's |
| `"compaction": {"enabled": false}` | Pi's own compaction starts at its window less 16,384 tokens, which for a window of 65,536 is Small Hours' limit: Pi gets there first. Its summary is a request with another first message, which Small Hours takes for another conversation |
| `"httpIdleTimeoutMs": 1800000` | Pi's request waits while the notes are written: half an hour is longer than that takes |
| `contextWindow`: the real window | With its compaction off, Pi sends its whole history with every request, far past the window, and Small Hours decides what reaches the model `[model]` |

**Check:** start Small Hours (step 2.4), then Pi with a small task. `small-hours sessions` lists a
session, and `small-hours watch` shows what the model writes.

**Undo:** put back your copies of the two files.

## 5. The proxy in front of OpenCode

Tested with OpenCode 2.3.2 `[model]`.

### 5.1 Point OpenCode at Small Hours

**Do:** merge [examples/opencode/opencode.json](examples/opencode/opencode.json) into the file
OpenCode reads its settings from, `~/.config/opencode/opencode.json` or a project's own
`opencode.json`. Replace `your-model` by `MODEL` (in `model`, as the key under `models`, and as
`modelID`), and `limit.context` by `WINDOW`.

**What it sets, and what happens without it:**

| Setting | Why |
|---|---|
| `baseURL` in the provider's `settings`: `http://127.0.0.1:8098/v1` | Small Hours' address, in place of the model server's |
| `"compaction": {"auto": false, "background": false}` | OpenCode's own summary is a request with another first message, which Small Hours takes for another conversation |
| `"headerTimeout"` and `"chunkTimeout"`: 1800000 | OpenCode's request waits while the notes are written |
| `limit.context`: the real window | As for Pi: with its compaction off, OpenCode sends its whole history, and Small Hours decides what reaches the model `[model]` |

**Check:** as in step 4.1: `small-hours sessions` lists a session once OpenCode has sent its first
request.

**Undo:** put back your copy of the file.

## 6. The proxy in front of another agent

No third agent has been run with a model. Section 3 shows what can differ from one agent to the
next.

### 6.1 See whether the agent fits

It fits where it uses the OpenAI Chat Completions API with an address of your choice, sends its
whole history with every request, and has a compaction of its own that can be switched off (or
none).

### 6.2 Give it four settings

| Setting | Value |
|---|---|
| Its model server address | `http://127.0.0.1:8098/v1` |
| Its own compaction | Off |
| Its timeouts for a request | Half an hour or more: its request waits while the notes are written |
| The window it is told | The real one. Where the agent compacts by its own count whatever its switch says, as OpenClaw does, a number its count never reaches |

### 6.3 Check it with a job that clears early

**Do:** start Small Hours with a low limit, `small-hours --upstream SERVER --limit 16000`, and
give the agent a job of a few steps that read files. The limit has to be well above what the
agent's first request holds (its instructions, its tools and the job): a conversation whose first
request reaches the limit by itself is left alone, and the record says so (`left alone`).

**Check:** Small Hours prints a line for a clear, and the agent goes on working after it. In the
record, the `request` lines after the clear say `"place": "found"`: Small Hours found its position
in the agent's history.

**If no clear comes, or the agent stops at one:** [USING-SMALL-HOURS.md](USING-SMALL-HOURS.md),
section 5, says what each line of the record means. Do not start a long job before this check
passes.

## 7. Running a job

The job is the session's first message: what the project is, the rules, the steps in order, and
for each step a command that says whether it is done. That message is what the model is handed
again, word for word, after every clear. [USING-SMALL-HOURS.md](USING-SMALL-HOURS.md), section 3,
has a template for it and says what makes one work.

| | With the plugin | With the proxy |
|---|---|---|
| Start | Nothing to start. Give the job to a new OpenClaw session: in OpenClaw's chat, or with `openclaw agent --session-id NAME --message-file TASK.md --timeout SECONDS` (from the command line OpenClaw ends a turn after 600 seconds unless `--timeout` says otherwise; a turn from its chat has 48 hours `[docs]`) | Start Small Hours (step 2.4), then the agent with the job as its first message |
| What you write later | Kept: every clear hands your messages back, word for word, the newest that fit into `laterChars` characters. A message sent from OpenClaw's chat page while a turn runs reaches the model with its next request, and is kept like the others `[stand-in]` | Reaches the model, and is gone after the next clear. A message sent with `small-hours tell` is kept |
| What the model wrote in the chat | Not kept, beyond what its notes hold. Have it write a plan into a file before it starts, and work from the file | The same |
| Follow it | OpenClaw's interface shows the whole session: the plugin never changes OpenClaw's record. Its chat page showed every message and every command of a session after four clears, also after a reload `[stand-in]` | `small-hours watch` |
| Each clear | A line in the plugin's record (step 1.6). In the chat page, `/compact` is answered with `Context compacted`; a clear that came by itself left no mark there `[stand-in]` | A line on Small Hours' console and in its record |
| Stop a turn | The chat page's stop button ends the turn, and the session goes on with your next message `[stand-in]` | The agent's own way |

When the agent stops, run the job's checks yourself: the model stops when it believes it is done.

## 8. Taking it out again

**The plugin** `[stand-in]`:

```sh
openclaw plugins uninstall small-hours --dry-run    # what it would remove
openclaw plugins uninstall small-hours              # without a terminal: --force
```

OpenClaw removes its copy of the folder and the plugin's settings and sets the context-engine slot
back to its own engine (`legacy`). Three things stay:

- An entry `plugins.entries.small-hours` that holds nothing but `"enabled": false`.
  `openclaw config unset plugins.entries.small-hours` removes it.
- What steps 1.3 and 1.4 set. The copy of `openclaw.json` you kept puts all of it back at once;
  `openclaw config unset agents.defaults.compaction.timeoutSeconds` and the like take out single
  settings.
- The folder `small-hours` in each agent's folder (`~/.openclaw/agents/main/agent/small-hours`),
  with the record and a file for each session. They hold what was written in those sessions, and
  the model's notes: delete the folder where that should not stay.

What OpenClaw's own engine then sends of a session that the plugin had cleared has not been tried:
start a new session for new work.

**The proxy:** put back the agent's configuration from your copy, stop Small Hours, and
`pipx uninstall small-hours`. Its record, its sessions' state and their views stay where Small
Hours' first line named them (by default `~/.local/state/small-hours` on Linux and macOS,
`%LOCALAPPDATA%\small-hours` on Windows). They hold each session's first message and the model's
notes: delete the folder where that should not stay.

## 9. How far each way has been tried

One model throughout: Qwen3.8-27B at 4-bit quantization, with a context window of 65,536 tokens,
on llama.cpp's `llama-server` with `--jinja`. This is one configuration, not a benchmark.

- **The plugin, with the model:** OpenClaw 2026.10.10 through its Gateway, on Linux, its tools cut
  to five (step 1.4), the plugin loaded from a folder named in `plugins.load.paths`. One short job,
  and one job of twelve steps that ran for 97 minutes to its end, with five clears in the middle of
  the work; each time the notes came at the first request. Each job was given in one message.
- **The plugin, with a stand-in for the model:** the steps of sections 1 and 8 that carry the
  mark, in OpenClaw 2026.10.10: the install with and without its flags, with and without a Gateway running,
  linked, and a second time over itself; both example files, and OpenClaw as it comes; a compaction
  asked for by hand, and clears that came by themselves; sessions with several messages of the
  user's; a restart of the Gateway in the middle of a session; the step left out; the removal. And
  in OpenClaw's chat page, with OpenClaw as it comes and the first example file: a session's
  messages, `/compact` typed into the chat, a turn of 48 commands with four clears that came by
  themselves, a message sent while that turn ran, a turn stopped from the page, a reload of the
  page, and OpenClaw's background review of that session (step 1.3's table).
- **Long outputs (the plugin), with the model:** OpenClaw as above, in one job of reading a
  repository and writing a report, 32 minutes to its end: three outputs were longer than
  `maxChars` and kept whole, and in two of them the model read the next piece with the `read` call
  it was handed.
- **Long outputs (the plugin), with a stand-in for the model:** in OpenClaw 2026.10.10 through its
  Gateway, with the plugin in the context-engine slot: an output longer than `maxChars` kept whole
  in a file, and what reached the model in its place.
- **The proxy, with the model:** Pi 1.6.0 and OpenCode 2.3.2, on the same job of twelve steps: 78
  and 104 minutes, each to its end.
- **The proxy in front of OpenClaw:** with a stand-in for the model only, in OpenClaw 2026.10.10,
  both through `openclaw agent exec` and through the Gateway.
- **Not tried:** an OpenClaw other than 2026.10.10; OpenClaw's chat page with a real model (every
  session with the model was started from the command line), and its apps; a session with several
  messages of the user's, or a message sent while a turn runs, with a real model; OpenClaw
  installed any other way than from its container image, and OpenClaw on macOS or Windows; a model
  server other than llama.cpp's for a real job; a third agent behind the proxy.
