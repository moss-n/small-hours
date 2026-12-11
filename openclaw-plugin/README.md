# Small Hours for OpenClaw

*An OpenClaw plugin that lets a local model work on long tasks.*

A locally served model has a context window of tens of thousands of tokens, and an agent at work
fills it within minutes. This plugin lets one OpenClaw session continue past that point, for hours.

It fills OpenClaw's context-engine slot. While the conversation fits the model's window, it changes
nothing. When OpenClaw finds the conversation too large, the plugin asks the model for its notes.
From then on the model is sent one message in place of everything before that moment: what the user
wrote, word for word, the model's notes, and the next action. What the user wrote is never
summarized, and no second model takes part: the notes are the working model's own. OpenClaw's own
record of the conversation is not changed, so its interface still shows all of it.

It also keeps a long output of a command whole. OpenClaw keeps only the beginning of a long result;
the plugin writes the whole output to a file, and hands the model its first and last lines and the
call that reads the rest.

This is the method of [Small Hours](https://github.com/moss-n/small-hours/blob/v0.7.0/README.md).
Small Hours also comes as a proxy, for agents other than OpenClaw; the plugin needs neither the
proxy nor Python. It is one JavaScript file with no dependency and no build step, under the MIT
license.

## Requirements

- **OpenClaw 2026.10.10 or later.** 2026.10.10 is the version the plugin was written for, and the
  only one it has been tested with.
- **Sessions that run through OpenClaw's Gateway.** The headless one-shot, `openclaw agent exec`,
  does not use a context engine: there OpenClaw's own compaction runs, and the plugin does nothing.
- **A local model server that OpenClaw can use**, with a model that calls tools. Tested with
  llama.cpp's `llama-server`, started with `--jinja`.

## Install

This is the short form. [SETUP.md](https://github.com/moss-n/small-hours/blob/v0.7.0/SETUP.md) has
every step with its check, what goes wrong when the step is skipped, and how to undo it, written so
that a coding assistant can carry it out.

1. **Get this folder**, on the machine where OpenClaw's Gateway runs. It is part of the Small Hours
   repository:

   ```sh
   git clone --depth 1 --branch v0.7.0 https://github.com/moss-n/small-hours.git
   ```

2. **Hand it to OpenClaw:**

   ```sh
   openclaw plugins install small-hours/openclaw-plugin
   ```

   OpenClaw copies the folder to `~/.openclaw/extensions/small-hours`, enables the plugin and puts
   it into the context-engine slot (`plugins.slots.contextEngine` becomes `small-hours`). Before it
   does, it wants two things confirmed: that you trust a source outside its own registry, and the
   plugin's capabilities (it registers a context engine). Where no terminal is attached, it refuses
   until the command carries `--force` for the first and `--accept-capabilities` for the second.

   A plugin is code that runs inside OpenClaw with OpenClaw's own rights, so the two confirmations
   are yours to give: an assistant that installs this for you should ask you first. `index.js` is
   the whole plugin. It imports Node's `crypto`, `fs` and `path` and one function of OpenClaw's
   that reads a session; it opens no connection and starts no program.

3. **Give OpenClaw two settings**, in `openclaw.json` (`openclaw config file` prints its path):

   - **The context window the model server really has**, as `contextWindow` in the model's entry
     under `models.providers`. OpenClaw asks the plugin for a clear when its own count comes near
     that number. A number above the real window means that no clear comes in time.
   - **More time for a compaction**: `agents.defaults.compaction.timeoutSeconds`. OpenClaw ends a
     compaction after 180 seconds unless told otherwise, and the request for the notes with it. A
     local model that reads a full window and writes its notes can take longer.

   [examples/openclaw-plugin/openclaw.json](https://github.com/moss-n/small-hours/blob/v0.7.0/examples/openclaw-plugin/openclaw.json)
   holds both, with a provider for llama.cpp's server and a few settings more for a job that runs
   for hours ([what each line is for](https://github.com/moss-n/small-hours/blob/v0.7.0/examples/README.md)).
   Replace the model's name, the address and the window in a copy of it. The example calls its
   provider `local` and makes its model the default for your agents: give the provider another
   name where you have one called `local`, and take the `agents.defaults.model` lines out to keep
   your default. Keep a copy of your own `openclaw.json` as it is now, which is the way back, then
   apply the example's copy:

   ```sh
   openclaw config patch --file openclaw.json --dry-run
   openclaw config patch --file openclaw.json
   ```

4. **Restart the Gateway** where a command's last line said so (`Restart the gateway to apply.`,
   `Saved for the next Gateway start.`).

## Check that it works

```sh
openclaw plugins list                                    # a line for Small Hours: enabled, this version
openclaw config get plugins.slots.contextEngine          # small-hours
openclaw plugins inspect small-hours --runtime --json    # "capabilities": one, of the kind "context-engine", with the id "small-hours"
```

Then make one clear happen. Send a session a message or two, ask OpenClaw to compact it, and read
the plugin's record:

```sh
openclaw sessions --json                 # the sessions' keys
openclaw sessions compact "<key>"        # Compacted session <key> (N → M tokens).
```

The record is `~/.openclaw/agents/<agent>/agent/small-hours/record.jsonl` (`main` is the agent
where none was made). It must now hold a `notes asked` line with `"notes": true`, and after it a
`clear` line; the `clear` line's `handoff` is the message the model is sent from now on in place of
what was cleared. It begins "Your memory was full, so everything before this message has been
CLEARED on purpose". After the session's next message, an `assembled` line follows. Besides the
messages themselves, this check costs one request to the model.

In a long session nothing needs to be asked for: the `clear` lines come by themselves, with
`"trigger": "budget"`.

## Working with it

There is nothing to start. Once the plugin is in the slot, every session that runs through the
Gateway is handled this way: you talk to OpenClaw as before, and a session goes on past the point
where the window would have been full. Three habits make a long job go better.

- **Put the job into a file, and name the file in a message of your own.** After a clear the model
  is handed what *you* wrote, word for word, and its own notes. What the *model* wrote in the chat
  is not handed over: a plan it drafted there lives on only as far as its notes hold it. So have
  it write the plan into a file first ("write the plan to PLAN.md, each step with a command that
  checks it"), then tell it to work through that file.
- **Give a long job a session of its own.** The session's first message is handed back after every
  clear as the task, whole. Your later messages follow it, the newest ones, as many as fit into
  `laterChars` characters.
- **Give each step a check.** A command that says whether a step is done is what the model comes
  back to after a clear, and what tells you afterwards whether the work is right.

OpenClaw's interface shows the session as it always does, all of it, because the plugin never
changes OpenClaw's record. The plugin adds nothing to the interface: each clear is a line in its
record (below).

In OpenClaw's chat page this has been tried with a stand-in for the model, not yet with a model. A
session started there was handled like any other. `/compact` typed into the chat was a clear by the
plugin, and the page answered `Context compacted`. A clear that came by itself in the middle of a
turn left no mark in the chat, and the turn went on. A message sent while a turn ran reached the
model with its next request, and every later clear handed it back with the others. The page's stop
button ended a turn, and the session went on with the next message. After four clears, and after a
reload, the page showed every message and every command of the session, and its context indicator
counted what the model was last sent against the line for a clear.

From the command line, a job is one turn of a session:
`openclaw agent --session-id NAME --message-file TASK.md --timeout SECONDS`. Give `--timeout` the
time the job may take: by OpenClaw's documentation, a turn started this way is ended after 600
seconds without it, while a turn started from OpenClaw's chat has 48 hours.

A job like this runs for hours, with a shell, and nobody watching. Run OpenClaw for it where a
mistake cannot reach what matters: in a container or a virtual machine that holds the workspace and
nothing else, with no credentials and no network access beyond the model server.

## What it does

Each point is a guarantee (the code does it every time) unless it says that it is a hope (the model
has to).

- **Before the first clear, the model is sent exactly what OpenClaw holds.**
- **A clear comes when OpenClaw asks for a compaction**: by itself, when its count of the
  conversation passes the window it was told less its reserve (three quarters of the window, for
  the windows tested: 65,536 and 32,768 tokens), or when its user asks for one.
- **The model is asked for its notes in a request of the plugin's own.** It carries the
  conversation as text and no tools, and asks for an answer of two fields: the notes (what is done,
  what was changed, what is left, what was found, the commands needed, what did not work), and the
  one next action. The request names that shape as a JSON schema (`response_format`). llama.cpp's
  server holds the model to it; a server that ignores the field leaves it a hope. The plugin checks
  every answer either way, and asks again where it holds no notes, up to `notesAttempts` times.
- **After the clear, one message stands for everything before it.** It holds the session's first
  message, word for word and whole; of what the user wrote after that, the newest messages, word
  for word, as many as fit into `laterChars` characters (the newest one always; where older ones do
  not fit, the message says how many are left out); the notes; and the next action. Where the clear
  came before the model had answered the user's newest message, the message says so. What came
  after the clear follows as OpenClaw holds it.
- **OpenClaw's own messages are not taken for the user's.** OpenClaw stores lines of its own under
  the user's role (its line for going on after a compaction, its word that a command has ended);
  the plugin leaves them out of what the user wrote.
- **No clear without the user's words.** Where OpenClaw's record of the session cannot be read, or
  holds no message of the user's, nothing is cleared, and OpenClaw reports a failed compaction.
- **No clear on a model server that does not answer.** A request for the notes that the server
  refuses is sent again smaller: first with every tool result cut to 2,000 characters, then with the
  task and the newest six messages alone, each cut short. If that is refused too, nothing is
  cleared. An answer that breaks off at `notesTokens` with no notes in it is asked for again from
  the next smaller form. Where OpenClaw's count is already more than one and a half times its
  line, the first request is the one with the tool results cut.
- **A clear without notes, where the model answers but writes none.** After `notesAttempts` answers
  without notes the clear goes on: the message then says that the newest work is in the files
  alone, hands back the notes of an earlier clear where there are any, and tells the model to find
  out from the files where the work stands. The same holds where OpenClaw gives the plugin no
  access to the model for a compaction.
- **A compaction that OpenClaw ends is ended.** When OpenClaw gives a compaction up (its time limit,
  or its user), the request for the notes stops with it, and nothing is cleared.
- **A restart of the Gateway loses nothing.** What the plugin knows of a session (the number of
  clears, the notes, what the user wrote up to the last clear) is in a file of the session's own.
- **OpenClaw's record of the conversation is never changed.** Only what the model is sent changes.
- **The notes' quality is a hope.** That they are asked for is the code's part; what they say, and
  whether the next action is the right one, is the model's.
- **A long output of a command is kept whole.** OpenClaw cuts what a tool hands back to a share of
  the model's window (16,000 characters for windows under 100,000 tokens) and keeps only the
  beginning. The plugin is handed every result of `exec` and `process` before that cut, in
  OpenClaw's tool-result middleware. A result longer than `longOutputs.maxChars` (12,000
  characters) is written whole to a file, and the model is handed in its place the output's first
  lines; then a line that says which lines are only in the file, where the file is, and the `read`
  call for the next of them; then the output's last lines, at most `maxChars` characters in all. An
  output of one long line is cut by characters, and the line names the command that prints the next
  piece. The path also goes into the result's details, where OpenClaw names a spilled result
  (`details.spill`), and the text ends its first part with OpenClaw's own footer, `Full output:
  PATH`. The exit code and the rest of the result are not changed. Left alone: a result of
  `maxChars` characters or fewer, any other tool, a command that is still running, and `process
  log`, which reads a whole output in pieces already. Where the file cannot be written, the result
  goes on as it came, and OpenClaw's own cut applies. That the whole is kept and named is the
  code's part; whether the model reads on is a hope.

## Settings

All five are optional. They go under `plugins.entries.small-hours.config`, for example with
`openclaw config set plugins.entries.small-hours.config.notesTokens 8192 --strict-json`, or
`openclaw config set plugins.entries.small-hours.config.longOutputs.enabled false --strict-json`.
OpenClaw refuses a setting the plugin does not know, and a value outside its range.

| Setting | Default | What it sets |
|---|---|---|
| `notesAttempts` | 3 | How many answers the model gets to give its notes before a clear goes on without them (1 to 10) |
| `notesTokens` | 4096 | The most tokens of one answer with the notes (256 to 32,768). A model that thinks before it answers spends them on its thinking too: 8,192 in the tested configuration |
| `laterChars` | 8000 | The most characters of the user's messages after the first that a clear hands over, the newest first. The first message is always handed over whole. `0` means the default |
| `record` | `small-hours/record.jsonl` in the agent's folder | The file of the record. One file for every agent, where it is set. The environment variable `SMALL_HOURS_ENGINE_RECORD` names it too; the setting wins. A file named either way also gets a `registered` line and a `long outputs` line each time the plugin is loaded |
| `longOutputs` | on | The keeping of long outputs, an object of five settings, each optional. `enabled`: `false` switches it off. `maxChars` (12000): an output longer than this is kept in a file, and the model gets at most this many characters of it (2,000 to 1,000,000; keep it below OpenClaw's own cut, 16,000 for windows under 100,000 tokens, or OpenClaw cuts what the plugin hands on). `tailChars` (3000): how many of those go to the output's last lines. `dir`: the folder of the files, `small-hours-outputs` in the system's folder for temporary files unless set. `keep` (200): how many such files are kept; the oldest are removed first |

## The record

One JSON object per line, each with the time (`t`, seconds since 1970), the plugin's name and its
version.

| Line | Means | Look for |
|---|---|---|
| `notes asked` | One request for the notes | `"answered": true` and `"notes": true` at `"attempt": 1`. `level` is 0 for the whole conversation, 1 and 2 for the smaller forms. `seconds` is how long the model took over it, which is most of what a clear costs. Where the answer held no notes, `answer_begins` shows how it began and `stop` how it ended; `error` holds a refusal |
| `clear` | A clear, with notes | `clear` is its number in the session. `trigger` says who asked: `budget` is OpenClaw by itself, `manual` its user. `tokens_by_openclaw` is OpenClaw's count before it and `budget` the line it was held against. `handoff` is the message the model is sent in place of the cleared part, whole. OpenClaw sends it the way it sends a message of the user's: in a session from its chat page, with a time stamp before it and a line about its runtime after it |
| `CLEAR WITHOUT NOTES` | A clear after `notesAttempts` answers without notes | `why`. Many of these: raise `notesTokens`, and read `answer_begins` in the `notes asked` lines before it |
| `NO CLEAR` | OpenClaw asked for a compaction and nothing was cleared | `why`: the model server did not answer, OpenClaw ended the compaction (raise `agents.defaults.compaction.timeoutSeconds`), or the session held no message of the user's (a session of OpenClaw's own, such as its background review: see "What it does not do") |
| `assembled` | A request in which the cleared part went out as the one message: the first after a clear, and the first of every later turn | `handed` messages came from OpenClaw, the first `stands_for` of them went out as the one message, `sent` went to the model |
| `registered` | The plugin was loaded. Written only to a file that `record` or the environment variable names | `mode` |
| `long outputs` | The keeping of long outputs is on, with these settings. Written only to a file that `record` or the environment variable names | `maxChars`, `tailChars`, `keep`, `dir` |
| `output kept` | A long output was kept in a file. Where neither `record` nor the environment variable names a file, these lines go to `record.jsonl` in the outputs' folder | `file`; `chars` and `lines` of the whole output; `shown_chars` of what the model was handed, and `shown_lines`, the lines shown from the top and from the end; `left_chars`, what only the file holds. No text of the output |
| `OUTPUT NOT KEPT` | A long output could not be written to its file: the model got OpenClaw's own cut | `why`, and the folder `dir` |
| `long outputs off`, `long outputs not kept` | `enabled` is `false`; or this OpenClaw offers no tool-result middleware | |
| `THE CLEARED PART WAS NOT FOUND` | The plugin did not find the place of its last clear in what OpenClaw handed over, and sent all of it | It should not appear |
| `ERROR` | A fault of the plugin's own | `where` and `error`. The turn goes on with what OpenClaw holds. It should not appear: please report it |
| No line at all | The plugin is not in use, or nothing was cleared yet | The slot (`openclaw config get plugins.slots.contextEngine`); a session that does not run through the Gateway; a conversation that never came near the window; or a plugin that is named in the slot and not installed: OpenClaw then runs the turn with its own engine, and the Gateway's log says `Context engine "small-hours" degraded to "legacy"` |

The record holds the hand-over message whole, and with it what the user wrote and the model's
notes; the state files beside it hold the same. Treat the folder like the conversation itself. The
plugin makes its folder with mode 0700 and its files with mode 0600, where the system has such
rights. The record is never trimmed; it can be moved or deleted at any time.

The files of long outputs hold what the commands printed: the plugin makes them with mode 0600, in a
folder of mode 0700, and removes the oldest beyond `keep`. They are not removed when a session ends.

## What it does not do

- **It does not work in `openclaw agent exec`.** That mode does not use a context engine.
- **It keeps the long outputs of `exec` and `process` alone.** A long result of any other tool is
  cut by OpenClaw as before: its beginning, up to 16,000 characters for a window below 100,000
  tokens.
- **It does not make the `read` call possible where OpenClaw's file tools are held to the
  workspace** (`tools.fs.workspaceOnly`, as OpenClaw's documentation describes it; not tried). The
  model can still print the file with `exec`, or `longOutputs.dir` can name a folder inside the
  workspace; keep that folder out of version control.
- **It does not turn the model's thinking off for the notes.** A plugin cannot. A model that thinks
  writes its notes more slowly than through the proxy: one and a half to three minutes for one
  clear in the tested configuration.
- **It does not carry pictures across a clear.** A picture before a clear is no longer sent after
  it, and the request for the notes holds "[a picture]" in its place. Not tested.
- **It does not serve OpenClaw's background review of a long session.** After ten of the model's
  steps in a session, OpenClaw reviews the conversation in the background, to learn skills from it
  (`skills.workshop.autonomous.mode`, `auto` unless set otherwise). The review is handed OpenClaw's
  whole record of the conversation, not what the model was last sent. Where that is more than the
  line for a clear, OpenClaw asks the plugin to compact the review's own session, which holds no
  message of the user's: nothing is cleared, and the review ends before any request to the model.
  The Gateway's log then says `skill experience review failed`, and the record holds `NO CLEAR`
  lines for a session named after the review. The session that was reviewed is not touched, and
  goes on. Seen with a stand-in for the model.
  `openclaw config set skills.workshop.autonomous.mode off` stops the reviews.
- **It has no view and no inbox of its own.** OpenClaw's interface shows the session, and a message
  reaches the model the way OpenClaw takes messages. The proxy's `small-hours watch`, `tell` and
  `sessions` have no part in it.
- **It runs no checks and sets no time limits.** Whether the work is right is for the checks in the
  task, and for you.

## How it differs from the proxy

| | The plugin | The proxy |
|---|---|---|
| Where it runs | Inside OpenClaw, in its context-engine slot | Between any agent and the model server |
| What starts a clear | OpenClaw's own count, against the window it was told | Small Hours' limit, against the model server's count |
| The notes | An answer of two fields, its shape named in `response_format` | A call of Small Hours' own tool, required, with thinking off for that request |
| What a clear hands over of the user's | Every message, word for word, up to `laterChars` | The first message, and the messages sent with `small-hours tell` |
| A long tool result | Of `exec` and `process`: the beginning and the end, the whole in a file, and the `read` call for the rest. Of other tools: OpenClaw's cut, the beginning | Small Hours' cut: the beginning and the end, and how to get the rest |
| Following and correcting a job | OpenClaw's interface | `small-hours watch` and `small-hours tell` |
| The agent's own record | Whole | Whole; the agent is not told of a clear |

## Update and remove

**Update:** get the new folder and run the install again, with `--force`, which lets OpenClaw
write over the copy it has (and, without a terminal, `--accept-capabilities` as before). OpenClaw's
`plugins update` passes over a plugin installed from a folder. The plugin's settings stay.

```sh
openclaw plugins install small-hours/openclaw-plugin --force
```

**Remove:**

```sh
openclaw plugins uninstall small-hours
```

OpenClaw removes the copied folder and the plugin's settings and sets the context-engine slot back
to its own engine (`legacy`); without a terminal it needs `--force`. Left behind are the folder
`small-hours` in each agent's folder (the record and the state files), an entry
`plugins.entries.small-hours` that holds nothing but `"enabled": false`
(`openclaw config unset plugins.entries.small-hours` removes it), and what step 3 set: putting back
the copy of `openclaw.json` you kept undoes all of that at once. What OpenClaw's own engine then
sends of a session that the plugin had cleared has not been tested: start a new session for new
work.

## How far it has been tested

- **With a model:** Qwen3.8-27B at 4-bit quantization and a window of 65,536 tokens, on llama.cpp's
  `llama-server` with `--jinja`, under OpenClaw 2026.10.10 through its Gateway, with OpenClaw's
  tools cut down to five by
  [its own settings](https://github.com/moss-n/small-hours/blob/v0.7.0/examples/openclaw-plugin/smaller-prompt.json).
  One short job, and one job of twelve steps that ran for 97 minutes to its end: every clear came
  in the middle of the work, and each time the notes came at the first request. Each job was given
  in one message. In those two jobs the plugin was loaded from a folder named in
  `plugins.load.paths`, not installed, and OpenClaw ran from the files of its own container image,
  on Linux.
- **With a stand-in for the model** (a small server that answers by a script): the install as
  above, OpenClaw with every tool it comes with, a compaction asked for by hand and clears that
  came by themselves, sessions with several messages of the user's, requests for the notes that
  were refused, answered without notes, cut off or too slow for OpenClaw's time limit, a restart
  of the Gateway, and the removal. In OpenClaw's chat page: a session's messages, `/compact` typed
  into the chat, a turn of 48 commands with four clears that came by themselves, a message sent
  while that turn ran, a turn stopped from the page, a reload of the page, and OpenClaw's
  background review of that session.
- **Long outputs, with a model:** the same model, model server and OpenClaw, with the same five
  tools and the plugin loaded from a folder, in one job of reading a repository and writing a
  report, which ran for 32 minutes to its end. Three outputs were longer than `maxChars` and kept
  whole; in two of them the model read the next piece with the `read` call it was handed, and in
  the third it did not read on.
- **Long outputs, with a stand-in for the model:** OpenClaw 2026.10.10 through its Gateway, with
  the plugin in the context-engine slot: commands whose output was longer than `maxChars`. The file
  held the whole output, and the request that reached the stand-in held the output's first lines,
  the line in the middle and its last lines in the place of OpenClaw's own cut.
- **Without OpenClaw:** `node tests/test_openclaw_plugin.mjs`, in the repository, runs the plugin's
  code against a pretend OpenClaw
  ([the checks](https://github.com/moss-n/small-hours/blob/v0.7.0/tests/test_openclaw_plugin.mjs)).
  It needs Node 20 or later and nothing else; it has been run with Node 22 on Windows and Node 24
  on Linux.
- **Not tested:** OpenClaw's chat page with a real model, and its apps; a session with several
  messages of the user's, or a message sent while a turn runs, with a real model; pictures; more
  than one agent, and sub-agents; a model server other than llama.cpp's, in
  particular one that ignores `response_format`; the providers for local model servers that
  OpenClaw comes with; any OpenClaw other than 2026.10.10; OpenClaw installed any other way than
  from its container image, and OpenClaw on macOS or Windows.

## License

MIT. See [LICENSE](https://github.com/moss-n/small-hours/blob/v0.7.0/LICENSE); a copy lies beside
this file.
