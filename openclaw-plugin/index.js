// SPDX-License-Identifier: MIT
// Copyright (c) 2026 moss-n
//
// Small Hours for OpenClaw: Small Hours' method as a context engine, a plugin for OpenClaw, and
// the whole of every long output of a command kept for the model to read.
// README.md beside this file says how to install it, what it does and how to see that it works.
//
// OpenClaw has one slot for the part that decides what the model is sent
// (plugins.slots.contextEngine). This plugin fills it with Small Hours' method:
//
//   - While the conversation fits into the model's window, nothing is changed: the model is sent
//     what OpenClaw holds.
//   - When OpenClaw finds the conversation too large (its own count, against the window it was
//     told, less its reserve), or when its user asks for a compaction, it asks its context engine
//     to compact. This engine then asks the model for its notes, in one request of its own through
//     the access OpenClaw gives an engine, with an answer of two fields asked for: the notes, and
//     the one next action.
//   - From then on the model is sent, in the place of everything before that moment, ONE message:
//     what the user wrote, word for word, the notes, and the next action. That is a clear. What
//     came after it follows as OpenClaw holds it.
//   - OpenClaw's own record of the conversation is never changed, so its interface goes on showing
//     all of it. Only what the model is sent changes.
//   - No clear without the user's words in hand, and none on a model server that does not answer:
//     the conversation then stays as it is, and OpenClaw tells its user that the compaction failed.
//
// What it needs of OpenClaw (written for and tried with 2026.10.10): its Gateway (a one-shot
// headless run loads a context engine for discovery only and never uses it), and the durable-turn
// contract, which this engine declares (without it the Gateway sets an engine aside for every
// turn).
//
// Two settings of OpenClaw's that go with it:
//   the model's contextWindow        the real window of the model server. OpenClaw asks for a clear
//                                    at that window less its reserve (at three quarters of it, for
//                                    the windows tried: 65,536 and 32,768 tokens).
//   agents.defaults.compaction.timeoutSeconds
//                                    OpenClaw ends a compaction that takes longer (180 seconds
//                                    where nothing is set), and the request for the notes with it.
//                                    A model that reads a long conversation and writes its notes
//                                    slowly needs more.
//
// Long outputs. OpenClaw cuts what a tool hands back to a share of the model's window (16,000
// characters where the window is under 100,000 tokens) and keeps only the beginning: the end of a
// long output, where errors and totals usually are, never reaches the model, and the part behind
// the cut is kept nowhere the model can read it. So this plugin also runs in OpenClaw's tool-result
// middleware, which is handed a result after the command has run and before that cut. A result of
// exec or process longer than longOutputs.maxChars is written whole to a file of its own, and the
// model is handed in its place the first lines, a line that says how much was left out, where the
// whole is and the read call for the next piece, and the last lines. The path also goes into the
// result's details (details.spill), and the text carries OpenClaw's own footer ("Full output:
// <path>"). Left alone: a shorter result, any other tool, a command that is still running, and
// process log (it reads a whole output in pieces already). The command, its exit code and the
// rest of the result are not changed; where the file cannot be written, the result goes on as it
// came and OpenClaw's own cut applies. OpenClaw lets a plugin register such middleware only where
// the plugin is enabled on purpose; being named in the context-engine slot counts.
//
// Settings (plugins.entries.small-hours.config), all optional:
//   notesAttempts   how often the model is asked for its notes before a clear goes on without (3)
//   notesTokens     the most tokens of an answer with the notes (4096)
//   laterChars      the most characters of the user's messages after the first that a clear hands
//                   over, the newest first (8000); the first message is always handed over whole
//   record          the file every request for notes and every clear is written to, one JSON
//                   object a line (default: small-hours/record.jsonl in the agent's folder). The
//                   environment variable SMALL_HOURS_ENGINE_RECORD names it too; the setting wins.
//                   It holds what the user wrote and the model's notes, so the plugin makes it,
//                   like its state files, readable by its owner alone (mode 0600, in a folder of
//                   mode 0700, where the system has such rights).
//   longOutputs     long results of exec and process, an object of these (each optional):
//                     enabled    false switches the keeping of long outputs off (true)
//                     maxChars   a result longer than this is kept in a file, and the model gets at
//                                most this many characters of it (12000; 2000 to 1000000)
//                     tailChars  how many of those go to the output's last lines (3000; at most
//                                half of what is left beside the line in the middle)
//                     dir        the folder of the files (small-hours-outputs in the system's
//                                folder for temporary files)
//                     keep       how many such files are kept; the oldest are removed first (200)
//                   An output kept gets a line in the record that `record` or the environment
//                   variable names, or, where neither names one, in record.jsonl in that folder:
//                   numbers and the file's name, no text of the output. The files hold what the
//                   commands printed, so they too are made with mode 0600, in a folder of mode 0700.
//
// Plain JavaScript: no dependency, no build step.

import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const ID = "small-hours";
const NAME = "Small Hours";
const VERSION = "0.7.0";
const STATE_FORMAT = 1;

const NOTES_ATTEMPTS = 3;
const NOTES_TOKENS = 4096;
const LATER_CHARS = 8000;
const NOTES_CUT_CHARS = 2000;     // a result of a tool in a request for the notes that had to be made smaller
const NEWEST_MESSAGES = 6;        // what the smallest form of that request keeps of the newest work
const NEWEST_CHARS = 600;
const CHARS_A_TOKEN = 3;          // a careful guess for text with many digits and signs
const COMMITS_KEPT = 64;
const HANDOFFS_KEPT = 16;         // the moments of the newest clears, by which this engine knows its own message again

// --- what the model reads ---------------------------------------------------------------------

// What the notes are to hold: word for word what Small Hours asks for everywhere.
const NOTES_HOLD =
  "what is done and how you checked it; what you changed, file by file, and whether each change is checked yet; " +
  'what is left, in the order to do it; under a heading "Found", what you took from the files you read, each ' +
  "with its file and lines, so that you need not read them again (keep what you saw apart from what you only " +
  "suppose); if you are still looking for something, where you have looked already and where to look next; " +
  "the commands you need, and for output you will need again the narrow command that brings it back; and what " +
  "did not work, so that it is not tried again.";

const STOP = "say in two or three lines what you made and how it was checked, and stop";

// The request for the notes. It differs from the one Small Hours' proxy sends in two places, both
// because of where it stands: the notes come as an answer of two fields and not as a call of a
// tool, and every message of the user's is handed over after the clear, not the first alone.
function notesAsk(leftOut) {
  return (
    "Your memory is full. After this answer it will be CLEARED: everything you know that is not in a file " +
    "will be gone, and you will go on from what the user wrote and your notes alone. What the user wrote is " +
    "handed to you again after the clear, word for word, so do not copy it into the notes." +
    (leftOut
      ? " (Of the user's messages after the first, only the newest are handed over: " + leftOut + " older " +
        (leftOut === 1 ? "one is" : "ones are") + " not, so what " + (leftOut === 1 ? "it" : "they") +
        " asked for belongs in the notes.)"
      : "") +
    " So do this one thing now, and nothing else, straight from what you have in mind, without working it out " +
    'first: answer with one JSON object that has the two fields "notes" and "next", and with nothing before or ' +
    'after it. In "notes", your notes anew, at most 70 lines: ' + NOTES_HOLD + ' In "next", one line that says ' +
    "the one thing to do next: which file, and what to write or change in it. If nothing is left to do, that " +
    'field is "nothing is left". The notes are kept for you from this answer and handed back to you after the ' +
    'clear, with the field "next" as what you do first.'
  );
}

const NOTES_AGAIN =
  'Your last answer was not that JSON object. Answer with the JSON object alone: {"notes": "...", "next": "..."}';

const NOTES_SYSTEM =
  "You are in the middle of a job, working with tools. The conversation below is your own, as it went so far: " +
  "where you called a tool, the call stands as a line of text in your message, and what the tool handed back " +
  "stands in the message after it.";

const NOTES_SCHEMA = {
  type: "json_schema",
  json_schema: {
    name: "small_hours_notes",
    strict: true,
    schema: {
      type: "object",
      properties: {
        notes: {
          type: "string",
          description:
            "The whole of your notes: what is done and how you checked it, what you changed, what is left in the " +
            "order to do it, what you found, the commands you need, what did not work.",
        },
        next: {
          type: "string",
          description:
            "One line: the one thing you do first after the clear. Which file, and what to write or change in it; " +
            "or the one command to run. If nothing is left to do: nothing is left.",
        },
      },
      required: ["notes", "next"],
      additionalProperties: false,
    },
  },
};

// OpenClaw's own line for going on after a compaction. It is stored as a message of the user's;
// it is none, so a clear does not hand it over as one.
const OPENCLAW_GOES_ON = "Continue the current task from the existing transcript, preserving completed work.";

const HANDOFF_BEGINS = "Your memory was full, so everything before this message has been CLEARED on purpose (clear number ";
const NOTHING_SAID = { first: "(OpenClaw holds no message of the user's for this session.)", later: [], leftOut: 0, count: 0 };

// The one message that stands for everything before a clear.
function handoffText(state, said) {
  const later = said.later;
  const lines = [];
  if (state.noted === state.clears && state.notes) {
    lines.push(
      HANDOFF_BEGINS +
        state.clears + " of this session). Nothing is lost: the state of the work is in the files, " +
        (later.length || said.leftOut
          ? "what the user wrote follows here, word for word"
          : "the task follows here as it was given when this session began, word for word") +
        ", and your own notes follow below it.",
    );
  } else {
    const since = state.notes ? "your notes were written (at clear number " + state.noted + ")" : "this session began";
    lines.push(
      HANDOFF_BEGINS +
        state.clears + " of this session). This time no notes could be taken from you before the clear, so what " +
        "you did since " + since + " is in the files alone.",
    );
  }
  lines.push("", "THE TASK, as it was given when this session began (its first message, word for word):", said.first, "");
  if (later.length || said.leftOut) {
    lines.push("WHAT THE USER WROTE AFTER THAT (word for word, the oldest first):");
    if (said.leftOut) {
      lines.push(
        "[" + said.leftOut + " earlier message" + (said.leftOut === 1 ? "" : "s") + " of the user's " +
          (said.leftOut === 1 ? "is" : "are") + " left out here. What " + (said.leftOut === 1 ? "it" : "they") +
          " asked for is in your notes, if you noted it.]",
      );
    }
    for (const one of later) {
      lines.push("[message " + one.number + (one.number === said.waiting ? ", the newest, not answered yet" : "") + "] " + one.text);
    }
    lines.push("");
  }
  // where the clear came before the model had answered the user's newest message
  const waiting = said.waiting
    ? "- The user's newest message (message " + said.waiting + " above) is not answered yet. Where it asks for " +
      "something else than the line above, it goes first."
    : "";
  if (state.noted === state.clears && state.notes) {
    lines.push(
      "YOUR NOTES (you wrote them just before the clear; they are in no file, they are kept for you and handed " +
        "back like this every time):",
      state.notes,
      "",
    );
    if (/^\W*nothing\s+is\s+left/i.test(state.next || "")) {
      lines.push(
        "WHAT TO DO NOW: your notes say that nothing is left to do. If that is so, start nothing new and do " +
          "not check everything once more: " + STOP + ". Only if your notes are wrong about it, and something is " +
          "still left, do that one thing.",
      );
    } else {
      lines.push(
        "WHAT TO DO NOW: " +
          (state.next ||
            "your notes name no next action. Decide the one next thing from them (which file, what to write or " +
              "change in it) and do it. If you find that nothing is left to do, " + STOP + "."),
        ...(waiting ? [waiting] : []),
        "- Do that now, from these notes.",
        "- Read when the action needs something your notes do not hold. Then read only that piece.",
        "- If you look for something and do not find it, keep in mind where you looked and where to look next: you " +
          "are asked for your notes again before the next clear, and what is not in them then is gone.",
        "- A file you wrote and a check that fails are progress.",
        "- When everything the task asks for is done, do not look for more to do: " + STOP + ".",
      );
    }
  } else {
    if (state.notes) {
      lines.push(
        "YOUR NOTES from clear number " + state.noted + " (they say where the work stood then; what you did after " +
          "that is not in them):",
        state.notes,
        "",
      );
    }
    lines.push(
      "WHAT TO DO NOW: find out from the files where the work stands: what you changed (where the work is in a git " +
        "repository, git status and git diff say it), and the check the task names, if it names one. Read only the " +
        "pieces you need, then go on with the task from there.",
      ...(waiting ? [waiting] : []),
      "- If you look for something and do not find it, keep in mind where you looked and where to look next: you " +
        "are asked for your notes again before the next clear, and what is not in them then is gone.",
      "- A file you wrote and a check that fails are progress.",
      "- When everything the task asks for is done, do not look for more to do: " + STOP + ".",
    );
  }
  return lines.join("\n");
}

// --- OpenClaw's messages ----------------------------------------------------------------------

function partsOf(message) {
  const content = message && message.content;
  if (typeof content === "string") return [{ type: "text", text: content }];
  return Array.isArray(content) ? content.filter((part) => part && typeof part === "object") : [];
}

function textOf(message) {
  const out = [];
  for (const part of partsOf(message)) {
    if (typeof part.text === "string" && (part.type === "text" || part.type === undefined)) out.push(part.text);
    else if (part.type === "image" || part.type === "image_url") out.push("[a picture]");
  }
  return out.join("\n");
}

// The one message this engine writes itself. OpenClaw hands it back with the next request of the
// same turn; it is known again by how it begins together with the moment it carries, which is the
// moment of a clear of this session. (A message of the user's that begins the same way is the
// user's: it carries another moment.)
function isHandoff(message, state) {
  if (!message || message.role !== "user" || !textOf(message).startsWith(HANDOFF_BEGINS)) return false;
  const moment = Number(message.timestamp) || 0;
  return Boolean(moment) && Array.isArray(state.handoffs) && state.handoffs.includes(moment);
}

// A message of the user's own, among what OpenClaw holds of a session. OpenClaw keeps messages of
// its own under the user's role as well (its line for going on after a compaction, its word that a
// command has ended) and marks them as its own; those are no part of what the user wrote. (The
// message of this engine's is never among what OpenClaw holds: its record is not changed.)
function isUsersOwn(message) {
  if (!message || message.role !== "user") return false;
  if (message.provenance && message.provenance.kind === "internal_system") return false;
  const text = textOf(message).trim();
  return text !== "" && !text.startsWith(OPENCLAW_GOES_ON);
}

function asJson(value) {
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function shortened(text, most) {
  if (!most || text.length <= most) return text;
  const head = Math.ceil(most * 0.6);
  const tail = most - head;
  return (
    text.slice(0, head) + "\n[... " + (text.length - most) + " characters are left out here, so that the request " +
    "for your notes fits into the window ...]\n" + text.slice(text.length - tail)
  );
}

// One message of the conversation as a request without tools can carry it: a call of a tool as a
// line of text in the model's own message, what a tool handed back as the message after it.
function rendered(message, cut) {
  if (!message || typeof message !== "object") return null;
  if (message.role === "user") {
    const text = textOf(message);
    return text ? { role: "user", content: text } : null;
  }
  if (message.role === "assistant") {
    const out = [];
    for (const part of partsOf(message)) {
      if (part.type === "text" && typeof part.text === "string" && part.text.trim()) out.push(part.text);
      else if (part.type === "toolCall") {
        out.push("[I called the tool " + part.name + " with these arguments: " + asJson(part.arguments) + "]");
      }
    }
    return out.length ? { role: "assistant", content: out.join("\n") } : null;
  }
  if (message.role === "toolResult") {
    const head =
      "[What the tool " + (message.toolName || "") + " handed back" + (message.isError ? " (an error)" : "") + ":]";
    return { role: "user", content: head + "\n" + shortened(textOf(message), cut) };
  }
  return null; // OpenClaw's own notes to itself (role "custom") are no part of the work
}

function charsOf(list) {
  let total = 0;
  for (const one of list) total += (one.content || "").length + 16;
  return total;
}

// What the request for the notes carries of the conversation. Level 0: all of it. Level 1: every
// result of a tool cut to NOTES_CUT_CHARS characters, its beginning and its end. Level 2: what
// stood first, a line in the place of what is left out, and the newest few messages, cut short.
function notesView(head, since, level) {
  if (level === 0) return [...head, ...since.map((m) => rendered(m, 0)).filter(Boolean)];
  if (level === 1) return [...head, ...since.map((m) => rendered(m, NOTES_CUT_CHARS)).filter(Boolean)];
  const all = since.map((m) => rendered(m, NEWEST_CHARS)).filter(Boolean);
  const first = head.length ? head : all.slice(0, 1);
  const rest = head.length ? all : all.slice(1);
  const newest = rest.slice(-NEWEST_MESSAGES).map((m) => ({ role: m.role, content: shortened(m.content, NEWEST_CHARS) }));
  const gone = rest.length - newest.length;
  const gap =
    gone > 0
      ? [{
          role: "user",
          content:
            "[" + gone + " earlier messages of this session are left out here, so that this request fits into the " +
            "window. What was done in them is in the files.]",
        }]
      : [];
  return [...first, ...gap, ...newest];
}

// (notes, next) out of an answer to the request for the notes, or null where it holds none.
function notesFrom(text) {
  if (typeof text !== "string") return null;
  const tries = [text.trim()];
  const open = text.indexOf("{");
  const close = text.lastIndexOf("}");
  if (open >= 0 && close > open) tries.push(text.slice(open, close + 1));
  for (const one of tries) {
    try {
      const obj = JSON.parse(one);
      if (obj && typeof obj === "object" && typeof obj.notes === "string" && obj.notes.trim() && typeof obj.next === "string") {
        return { notes: obj.notes.trim(), next: obj.next.split(/\s+/).filter(Boolean).join(" ") };
      }
    } catch {
      // not JSON: the next form, or none
    }
  }
  return null;
}

// --- what is kept of a session ----------------------------------------------------------------

const sessions = new Map();
let recordFile = process.env.SMALL_HOURS_ENGINE_RECORD || "";
let settings = {};

function record(folder, entry) {
  const file = recordFile || (folder ? path.join(folder, "record.jsonl") : "");
  if (!file) return;
  try {
    // the record holds what the user wrote and the model's notes, as the state files do: a folder
    // and a file made here are their owner's alone, where the system has such rights
    fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
    fs.appendFileSync(file, JSON.stringify({ t: Date.now() / 1000, engine: ID, version: VERSION, ...entry }) + "\n", { mode: 0o600 });
  } catch {
    // the record is not worth a failed turn
  }
}

function nameOf(params) {
  return String((params && (params.sessionId || params.sessionKey)) || "");
}

function fileOf(folder, name) {
  return path.join(folder, crypto.createHash("sha256").update(name).digest("hex").slice(0, 16) + ".json");
}

function stateOf(folder, params) {
  const name = nameOf(params);
  if (!name) return null;
  let state = sessions.get(folder + "\n" + name);
  if (state) return state;
  state = { format: STATE_FORMAT, session: name, clears: 0, notes: "", next: "", noted: 0, covered: null, commits: [] };
  if (folder) {
    try {
      const kept = JSON.parse(fs.readFileSync(fileOf(folder, name), "utf8"));
      if (kept && kept.format === STATE_FORMAT && kept.session === name) state = { ...state, ...kept };
    } catch {
      // no file yet, or one that cannot be read: the session starts with no clear behind it
    }
  }
  sessions.set(folder + "\n" + name, state);
  return state;
}

function save(folder, state) {
  if (!folder) return;
  try {
    fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
    const file = fileOf(folder, state.session);
    fs.writeFileSync(file + ".new", JSON.stringify(state), { mode: 0o600 });
    fs.renameSync(file + ".new", file);
  } catch (error) {
    record(folder, { event: "ERROR", where: "save", error: String(error) });
  }
}

// Which message a clear reaches up to, so that it is found again in what OpenClaw hands over later.
function markOf(message) {
  return {
    role: message.role || "",
    id: String(message.toolCallId || message.responseId || message.idempotencyKey || ""),
    ts: Number(message.timestamp) || 0,
  };
}

// The number of messages at the head of the list that a clear stands for (0: none of them).
function coveredCount(messages, covered) {
  if (!covered) return 0;
  let found = -1;
  for (let i = messages.length - 1; i >= 0 && found < 0; i--) {
    const m = messages[i];
    if (!m || m.role !== covered.role) continue;
    const id = String(m.toolCallId || m.responseId || m.idempotencyKey || "");
    if (covered.id ? id === covered.id : covered.ts && Number(m.timestamp) === covered.ts) found = i;
  }
  if (found < 0 && covered.at) {
    // not found by what it was called: everything written before the clear
    for (let i = messages.length - 1; i >= 0 && found < 0; i--) {
      const ts = Number(messages[i] && messages[i].timestamp) || 0;
      if (ts && ts <= covered.at) found = i;
    }
  }
  if (found < 0) return -1;
  let end = found + 1;
  // what belongs to the covered message goes with it: OpenClaw's own note after a message of the
  // user's, and a result whose call is covered
  while (end < messages.length && messages[end] && (messages[end].role === "custom" || messages[end].role === "toolResult")) end++;
  return end;
}

// What the user wrote in the covered part: the first message whole, and of the later ones the
// newest, up to the most characters a clear hands over.
function saidBy(messages, most) {
  const own = [];
  let answered = true; // whether anything of the model's follows the user's newest message
  for (const message of messages) {
    if (isUsersOwn(message)) {
      own.push(textOf(message).trim());
      answered = false;
    } else if (message && message.role === "assistant") answered = true;
  }
  const first = own.length ? own[0] : NOTHING_SAID.first;
  const later = [];
  let room = most;
  for (let i = own.length - 1; i >= 1; i--) {
    if (own[i].length > room && later.length) break;
    later.unshift({ number: i + 1, text: own[i] });
    room -= own[i].length;
    if (room <= 0) break;
  }
  return {
    first,
    later,
    leftOut: Math.max(0, own.length - 1 - later.length),
    count: own.length,
    // the number of the user's newest message, where the clear came before the model had answered it
    waiting: !answered && own.length > 1 ? own.length : 0,
  };
}

// --- the engine -------------------------------------------------------------------------------

async function storedMessages(params) {
  const sdk = await import("openclaw/plugin-sdk/session-transcript-runtime");
  const entries = await sdk.readVisibleSessionTranscriptMessageEntries({
    agentId: params.agentId || (params.sessionTarget && params.sessionTarget.agentId),
    sessionKey: params.sessionKey,
    sessionId: params.sessionId,
  });
  return (Array.isArray(entries) ? entries : []).map((entry) => entry && entry.message).filter(Boolean);
}

// What the model is sent of the history OpenClaw hands over. OpenClaw asks at the start of a turn
// with the conversation as it holds it, and then before every further request of that turn with
// what this engine answered the time before: so the answer to its own answer is that answer.
function assembled(folder, params) {
  const messages = Array.isArray(params.messages) ? params.messages : [];
  const state = stateOf(folder, params);
  if (!state || !state.clears) return { messages, cleared: false };
  const text = handoffText(state, state.said || NOTHING_SAID);
  const handoff = { role: "user", content: text, timestamp: state.clearedAt };
  if (messages.length && isHandoff(messages[0], state)) {
    if (textOf(messages[0]) === text) return { messages, cleared: true, again: true };
    // the message of an earlier clear stands first: what it stood for is cleared still, and what
    // follows it is cleared up to the newest clear, where that is found among it
    const rest = messages.slice(1);
    return { messages: [handoff, ...rest.slice(Math.max(0, coveredCount(rest, state.covered)))], cleared: true, again: true };
  }
  const end = coveredCount(messages, state.covered);
  if (end < 0) {
    record(folder, { event: "THE CLEARED PART WAS NOT FOUND", session: state.session, messages: messages.length });
    return { messages, cleared: false };
  }
  if (end === 0) return { messages, cleared: false };
  return { messages: [handoff, ...messages.slice(end)], cleared: true, handoff: text, covered: end };
}

async function clear(folder, params) {
  const state = stateOf(folder, params);
  if (!state) return { ok: false, compacted: false, reason: "small-hours: OpenClaw named no session" };
  const started = Date.now();
  const before = Number(params.currentTokenCount) || 0;
  let stored = null;
  try {
    stored = await storedMessages(params);
  } catch (error) {
    record(folder, { event: "ERROR", where: "reading the session", session: state.session, error: String(error) });
  }
  const saidNow = saidBy(stored || [], Number(settings.laterChars) || LATER_CHARS);
  if (!saidNow.count) {
    // A clear hands over what the user wrote, word for word. Where that is not in hand (the session
    // could not be read, or holds no message of the user's), there is no clear: nothing is taken
    // out of what the model is sent, and OpenClaw tells the user that the compaction failed.
    const reason = stored ? "OpenClaw's record of the session holds no message of the user's" : "OpenClaw's record of the session could not be read";
    record(folder, { event: "NO CLEAR", session: state.session, why: reason, tokens_by_openclaw: before, budget: params.tokenBudget });
    return { ok: false, compacted: false, reason: "small-hours: " + reason };
  }
  const signal = params.abortSignal;
  const llm = params.runtimeContext && params.runtimeContext.llm;
  let got = null;
  let why = "";
  let unanswered = false;
  if (llm && typeof llm.complete === "function") {
    // the conversation as the model has it now: what the last clear handed over, and everything since
    const end = Math.max(0, coveredCount(stored, state.covered));
    const head = state.clears && end > 0 ? [{ role: "user", content: handoffText(state, state.said || NOTHING_SAID) }] : [];
    const since = stored.slice(end);
    const attempts = Math.max(1, Number(settings.notesAttempts) || NOTES_ATTEMPTS);
    // The whole conversation first: OpenClaw asks at its line below the window, and this request
    // is smaller than the agent's own (it carries no tool definitions). Smaller only where the
    // conversation is far past that line already, or where the model server refuses the request
    // for its size.
    const budget = Number(params.tokenBudget) || 0;
    let level = budget && before > budget * 1.5 ? 1 : 0;
    let attempt = 0;
    while (!got && attempt < attempts) {
      const view = notesView(head, since, level);
      const ask = notesAsk(saidNow.leftOut) + (attempt > 0 ? "\n\n" + NOTES_AGAIN : "");
      const request = {
        systemPrompt: NOTES_SYSTEM,
        messages: [...view, { role: "user", content: ask }],
        purpose: "small-hours.notes",
        maxTokens: Number(settings.notesTokens) || NOTES_TOKENS,
        responseFormat: NOTES_SCHEMA,
        // OpenClaw gives a compaction a time limit and ends it through this signal: the request
        // for the notes ends with it, so that the model does not go on writing notes nobody reads
        ...(signal ? { signal } : {}),
      };
      const sent = { event: "notes asked", session: state.session, attempt: attempt + 1, level, messages: request.messages.length, chars: charsOf(request.messages) };
      const asked = Date.now();
      let answer = null;
      let failed = "";
      try {
        answer = await llm.complete(request);
        // OpenClaw hands a request the model server refused back as an answer that stopped for an
        // error, and does not say which error
        if (!answer || answer.stopReason === "error") failed = "the model server did not answer (OpenClaw names no reason)";
      } catch (error) {
        failed = String((error && error.message) || error).slice(0, 600);
      }
      if (signal && signal.aborted) {
        // OpenClaw has given this compaction up (its time limit, or the user): no clear
        const reason = "OpenClaw ended the compaction after " + Math.round((Date.now() - started) / 1000) + " s, while the model was asked for its notes";
        record(folder, { ...sent, answered: false, seconds: Math.round((Date.now() - asked) / 100) / 10, error: reason });
        record(folder, { event: "NO CLEAR", session: state.session, why: reason, tokens_by_openclaw: before, budget: params.tokenBudget });
        return { ok: false, compacted: false, reason: "small-hours: " + reason };
      }
      if (failed) {
        record(folder, { ...sent, answered: false, seconds: Math.round((Date.now() - asked) / 100) / 10, error: failed });
        why = failed;
        if (level < 2) {
          level++; // too large is the one reason a smaller request cures: the same again, smaller
          continue;
        }
        unanswered = true; // even the smallest was not answered: the model server is the trouble
        break;
      }
      attempt++;
      got = notesFrom(answer.text);
      why = got ? "" : "the answer held no notes";
      record(folder, {
        ...sent,
        answered: true,
        notes: Boolean(got),
        seconds: Math.round((Date.now() - asked) / 100) / 10,
        answer_chars: (answer.text || "").length,
        // an answer that held no notes: how it began, to see what the model wrote instead
        answer_begins: got ? undefined : (answer.text || "").slice(0, 400),
        stop: answer.stopReason,
        usage: answer.usage,
      });
      // an answer that was cut off for its length and held no notes: the next request is one size
      // smaller, which leaves the answer more room in the window
      if (!got && answer.stopReason === "length" && level < 2) level++;
    }
    if (unanswered) {
      // no clear on a model server that does not answer: nothing is taken out of what the model
      // is sent, and OpenClaw tells the user that the compaction failed
      record(folder, { event: "NO CLEAR", session: state.session, why, tokens_by_openclaw: before, budget: params.tokenBudget });
      return { ok: false, compacted: false, reason: "small-hours: the model did not answer the request for its notes" };
    }
  } else {
    why = "OpenClaw gave the engine no access to the model for this compaction";
  }
  state.clears += 1;
  if (got) {
    state.notes = got.notes;
    state.next = got.next;
    state.noted = state.clears;
  }
  state.clearedAt = Math.max(Date.now(), (state.clearedAt || 0) + 1); // a moment of its own for every clear
  state.covered = { ...markOf(stored[stored.length - 1]), at: state.clearedAt };
  state.handoffs = [...(state.handoffs || []), state.clearedAt].slice(-HANDOFFS_KEPT);
  // what the user wrote up to this clear is kept with it, so that the one message which stands
  // for the cleared part can be written again whatever OpenClaw hands over later
  state.said = saidNow;
  const said = saidNow;
  save(folder, state);
  const text = handoffText(state, said);
  const after = Math.ceil(text.length / CHARS_A_TOKEN);
  record(folder, {
    event: got ? "clear" : "CLEAR WITHOUT NOTES",
    session: state.session,
    clear: state.clears,
    why: got ? undefined : why.slice(0, 600),
    asked_by: params.compactionTarget,
    trigger: params.runtimeContext && params.runtimeContext.trigger,
    tokens_by_openclaw: before,
    budget: params.tokenBudget,
    stored_messages: stored ? stored.length : null,
    users_messages: said.count,
    users_messages_left_out: said.leftOut,
    // every stored message with the role of the user: which were taken for the user's own
    user_entries: (stored || []).filter((m) => m.role === "user").map((m) => ({
      own: isUsersOwn(m),
      chars: textOf(m).length,
      begins: textOf(m).slice(0, 60),
      fields: Object.keys(m).sort().join(","),
      marks: m.__openclaw && typeof m.__openclaw === "object" ? Object.keys(m.__openclaw).sort().join(",") : "",
      provenance: m.provenance === undefined ? undefined : asJson(m.provenance).slice(0, 160),
      display: m.display,
    })),
    notes_chars: (state.notes || "").length,
    next: state.next,
    handoff_chars: text.length,
    seconds: Math.round((Date.now() - started) / 100) / 10,
    handoff: text,
  });
  return {
    ok: true,
    compacted: true,
    // OpenClaw shows these two numbers to a user who asked for the compaction; where it gave no
    // count of its own, the first is this engine's careful guess from what OpenClaw holds
    result: {
      summary: state.notes || "",
      tokensBefore: before || Math.max(after + 1, Math.ceil(asJson(stored).length / CHARS_A_TOKEN)),
      tokensAfter: after,
    },
  };
}

function engine(folder) {
  return {
    info: {
      id: ID,
      name: NAME,
      version: VERSION,
      ownsCompaction: true,
      transcriptSemantics: {
        currentTurnFence: "before-current-turn-entry-v1",
        turnAdvancementIdempotency: "atomic-idempotent-v1",
      },
    },
    async bootstrap() {
      return { bootstrapped: false, reason: "small-hours keeps no copy of the conversation" };
    },
    async ingest() {
      return { ingested: false };
    },
    async ingestBatch() {
      return { ingestedCount: 0 };
    },
    async afterTurn() {},
    async maintain() {
      return { changed: false, bytesFreed: 0, rewrittenEntries: 0 };
    },
    async assemble(params) {
      const messages = Array.isArray(params && params.messages) ? params.messages : [];
      try {
        const out = assembled(folder, params);
        if (out.cleared && !out.again) {
          // the conversation as OpenClaw holds it came in, and the cleared part of it went out as one message
          record(folder, {
            event: "assembled",
            session: nameOf(params),
            handed: messages.length,
            stands_for: out.covered,
            sent: out.messages.length,
            handoff_chars: out.handoff.length,
            budget: params.tokenBudget,
          });
        }
        return { messages: out.messages, estimatedTokens: Math.ceil(asJson(out.messages).length / CHARS_A_TOKEN) };
      } catch (error) {
        record(folder, { event: "ERROR", where: "assemble", session: nameOf(params), error: String((error && error.stack) || error).slice(0, 1200) });
        return { messages, estimatedTokens: 0 };
      }
    },
    async compact(params) {
      try {
        return await clear(folder, params || {});
      } catch (error) {
        record(folder, { event: "ERROR", where: "compact", session: nameOf(params), error: String((error && error.stack) || error).slice(0, 1200) });
        return { ok: false, compacted: false, reason: "small-hours: " + String((error && error.message) || error) };
      }
    },
    async commitTurn(params) {
      // OpenClaw keeps the conversation; this engine keeps only which turns it has been told of,
      // so that a turn told twice is answered as told twice
      try {
        const state = stateOf(folder, params);
        const key = String((params && params.advancementKey) || "");
        if (state && key) {
          if (state.commits.includes(key)) return { status: "duplicate" };
          state.commits = [...state.commits, key].slice(-COMMITS_KEPT);
          save(folder, state);
        }
      } catch (error) {
        record(folder, { event: "ERROR", where: "commitTurn", error: String(error) });
      }
      return { status: "committed" };
    },
    async dispose() {},
  };
}

// --- long outputs, in OpenClaw's tool-result middleware ------------------------------------------

const OUTPUT_TOOLS = ["exec", "process"];
const OUTPUT_MAX_CHARS = 12000;
const OUTPUT_TAIL_CHARS = 3000;
const OUTPUT_KEEP = 200;
const OUTPUT_NOTE_ROOM = 900;     // what the line in the middle may take of maxChars

function outputSettings(raw) {
  const c = raw && typeof raw === "object" ? raw : {};
  const int = (v, d, lo, hi) => (Number.isInteger(v) && v >= lo && v <= hi ? v : d);
  const maxChars = int(c.maxChars, OUTPUT_MAX_CHARS, 2000, 1000000);
  const tailChars = Math.min(int(c.tailChars, OUTPUT_TAIL_CHARS, 0, 1000000), Math.floor((maxChars - OUTPUT_NOTE_ROOM) / 2));
  const dir = typeof c.dir === "string" && c.dir.trim() ? c.dir.trim() : path.join(os.tmpdir(), "small-hours-outputs");
  return { enabled: c.enabled !== false, maxChars, tailChars, dir, keep: int(c.keep, OUTPUT_KEEP, 1, 100000) };
}

function outputName(value) {
  return String(value || "call").replace(/[^A-Za-z0-9_-]+/g, "_").slice(0, 40) || "call";
}

function keepOutputFile(text, toolCallId, cfg) {
  fs.mkdirSync(cfg.dir, { recursive: true, mode: 0o700 });
  const base = "out-" + Date.now().toString(36) + "-" + outputName(toolCallId);
  let file = path.join(cfg.dir, base + ".txt");
  for (let n = 2; fs.existsSync(file); n += 1) file = path.join(cfg.dir, base + "-" + n + ".txt");
  fs.writeFileSync(file, text, { mode: 0o600, flag: "wx" });
  pruneOutputs(cfg, file);
  return file;
}

function pruneOutputs(cfg, keepFile) {
  try {
    const files = fs
      .readdirSync(cfg.dir)
      .filter((name) => /^out-[A-Za-z0-9_-]+\.txt$/.test(name))
      .map((name) => {
        const full = path.join(cfg.dir, name);
        return { full, name, mtime: fs.statSync(full).mtimeMs };
      })
      .sort((a, b) => a.mtime - b.mtime || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (let i = 0; i < files.length - cfg.keep; i += 1) {
      if (files[i].full !== keepFile) fs.unlinkSync(files[i].full);
    }
  } catch {
    // the folder is only tidied when it can be
  }
}

// The text in the model's place: the first lines, the line in the middle, the last lines.
function outputInPlace(text, file, cfg) {
  const lines = text.split("\n");
  if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
  const n = lines.length;
  const headRoom = cfg.maxChars - cfg.tailChars - OUTPUT_NOTE_ROOM;
  let a = 0;
  let used = 0;
  while (a < n && used + lines[a].length + 1 <= headRoom) {
    used += lines[a].length + 1;
    a += 1;
  }
  let b = n;
  let tailUsed = 0;
  while (b > a && tailUsed + lines[b - 1].length + 1 <= cfg.tailChars) {
    tailUsed += lines[b - 1].length + 1;
    b -= 1;
  }
  const footer = "Full output: " + file;
  if (a === 0 || b <= a) {
    // one line, or a few, longer than the room: cut by characters
    const head = text.slice(0, headRoom);
    const tail = cfg.tailChars > 0 ? text.slice(-cfg.tailChars) : "";
    const from = head.length + 1;
    const left = text.length - head.length - tail.length;
    const piece = Math.max(1000, Math.floor(cfg.maxChars * 0.8));
    const middle =
      "[" + footer + "\nThis output is " + text.length + " characters long in " + n + (n === 1 ? " line" : " lines") +
      "; only its first " + head.length + " and its last " + tail.length + " characters are shown here, and the " + left +
      " characters between them are only in that file. The next piece: exec tail -c +" + from + " '" + file + "' | head -c " +
      piece + " (" + NAME + " kept it; OpenClaw's own cut was not used)]";
    return { text: head + "\n\n" + middle + "\n\n" + tail, lines: n, shownLines: null, leftChars: left };
  }
  const hidden = lines.slice(a, b);
  const hiddenChars = hidden.reduce((sum, line) => sum + line.length + 1, 0);
  const average = Math.max(1, hiddenChars / hidden.length);
  const limit = Math.max(10, Math.min(2000, hidden.length, Math.floor((cfg.maxChars * 0.8) / average)));
  const middle =
    "[" + footer + "\nThis output has " + n + " lines (" + text.length + " characters); lines 1 to " + a +
    (b < n ? " and " + (b + 1) + " to " + n : "") + " are shown here, and lines " + (a + 1) + " to " + b + " (" + hiddenChars +
    " characters) are only in that file. The next piece: read " + file + " with offset " + (a + 1) + " and limit " + limit +
    ". (" + NAME + " kept it; OpenClaw's own cut was not used.)]";
  const head = lines.slice(0, a).join("\n");
  const tail = lines.slice(b).join("\n");
  return { text: head + "\n\n" + middle + (tail ? "\n\n" + tail : ""), lines: n, shownLines: [a, n - b], leftChars: hiddenChars };
}

function keepOutput(event, ctx, cfg) {
  const result = event && event.result;
  if (!result || !Array.isArray(result.content)) return undefined;
  const details = result.details && typeof result.details === "object" ? result.details : {};
  if (details.status === "running") return undefined;
  if (event.toolName === "process" && event.args && event.args.action === "log") return undefined;
  const isText = (block) => block && block.type === "text" && typeof block.text === "string";
  const textBlocks = result.content.filter(isText);
  if (textBlocks.length === 0) return undefined;
  const text = textBlocks.map((block) => block.text).join("\n");
  if (text.length <= cfg.maxChars) return undefined;
  let file;
  try {
    file = keepOutputFile(text, event.toolCallId, cfg);
  } catch (error) {
    record(cfg.dir, {
      event: "OUTPUT NOT KEPT",
      session: nameOf(ctx),
      tool: event.toolName,
      chars: text.length,
      why: String((error && (error.code || error.name)) || "error"),
    });
    return undefined;
  }
  const shown = outputInPlace(text, file, cfg);
  record(cfg.dir, {
    event: "output kept",
    session: nameOf(ctx),
    tool: event.toolName,
    toolCallId: String(event.toolCallId || ""),
    file,
    chars: text.length,
    lines: shown.lines,
    shown_chars: shown.text.length,
    shown_lines: shown.shownLines,
    left_chars: shown.leftChars,
  });
  return {
    result: {
      ...result,
      content: [{ type: "text", text: shown.text }, ...result.content.filter((block) => !isText(block))],
      details: { ...details, spill: { path: file, chars: text.length, truncated: details.truncated === true } },
    },
  };
}

export default function register(api) {
  settings = (api && api.pluginConfig) || {};
  if (settings.record) recordFile = String(settings.record);
  // what is kept of a session lies in the folder of the agent it belongs to
  api.registerContextEngine(ID, (ctx) => engine(ctx && ctx.agentDir ? path.join(ctx.agentDir, "small-hours") : ""));
  record("", { event: "registered", mode: api && api.registrationMode });
  // the whole of a long output, for the model to read on (see "Long outputs" at the top)
  const outputs = outputSettings(settings.longOutputs);
  if (!outputs.enabled) {
    record("", { event: "long outputs off" });
  } else if (typeof api.registerAgentToolResultMiddleware !== "function") {
    record("", { event: "long outputs not kept", why: "this OpenClaw offers no tool-result middleware" });
  } else {
    api.registerAgentToolResultMiddleware(
      async (event, ctx) => {
        try {
          return keepOutput(event, ctx, outputs);
        } catch (error) {
          record(outputs.dir, { event: "ERROR", where: "long output", session: nameOf(ctx), error: String((error && error.stack) || error).slice(0, 1200) });
          return undefined;
        }
      },
      { runtimes: ["openclaw"], matcher: OUTPUT_TOOLS },
    );
    record("", { event: "long outputs", maxChars: outputs.maxChars, tailChars: outputs.tailChars, keep: outputs.keep, dir: outputs.dir });
  }
}
