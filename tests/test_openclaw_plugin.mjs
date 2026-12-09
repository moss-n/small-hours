// SPDX-License-Identifier: MIT
// Copyright (c) 2026 moss-n
// The licence is in the file LICENSE, one folder up.
//
// The OpenClaw plugin (openclaw-plugin/index.js, one folder up): what its code holds to. No
// OpenClaw, no model, no network, and nothing needed but Node 20 or later.
//
//   node tests/test_openclaw_plugin.mjs            the plugin in ../openclaw-plugin
//   node tests/test_openclaw_plugin.mjs FOLDER     another copy of it
//   node tests/test_openclaw_plugin.mjs --pins     also prints the fingerprints of the texts the model reads
//
// A pretend runtime stands in for OpenClaw's Gateway. It registers the plugin the way OpenClaw
// does, hands its context engine conversations in OpenClaw's message shapes, answers the one call
// the plugin makes into OpenClaw's plugin SDK (reading a session's stored messages), and plays the
// model for the request for the notes. So these checks say what the plugin does with what it is
// handed. They do not say that OpenClaw hands it that: the plugin's README says which version of
// OpenClaw it was tried with.
//
// The texts the model reads (the request for the notes, the message that stands for a cleared
// conversation, the lines that mark what was cut) are part of the method, so each is held by a
// fingerprint below: after a change made on purpose, run with --pins and replace PINS.
//
// Every file goes into one temporary folder, which is removed when every check passes and kept, with
// its path printed, when one does not. Exit code 0 when every check comes out as expected.

import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ARGS = process.argv.slice(2);
const PRINT_PINS = ARGS.includes("--pins");
const PLUGIN = path.resolve(ARGS.find((arg) => !arg.startsWith("--")) || path.join(HERE, "..", "openclaw-plugin"));
const ROOT = fs.mkdtempSync(path.join(os.tmpdir(), "small-hours-plugin-tests-"));
const COPY = path.join(ROOT, "plugin");
const FAILED = [];
let checks = 0;

// SHA-256 of each text the model reads, for the made-up conversations below.
const PINS = {
  handoff_no_next_action: "762549c833b77b416ef4fc16357ef6bb4f9b2c271564e0b253afa7004f4b3edd",
  handoff_nothing_left: "646a08d391cbb75f6a862decb093e966cab7525a2d80f320b0f76010f4748709",
  handoff_one_left_out: "40b6689467d9a76744128125375b26b0d5d0e265a34dbcc49a7ae1953f64a250",
  handoff_with_later_messages: "a1467907295b2e4e7de8566c63b913a02875ee5307ce82ae203c97e6adf77843",
  handoff_with_notes: "c9e68b9bb1918dc56d1d5f73bc7711b5d13d4a3cccb4b5c21696023ce7b9f107",
  handoff_without_notes: "a4009bea9cafa95f1eae2c1f5643ec9417ea9ad3b562f83a1119381af72efeb4",
  handoff_without_notes_after_notes: "c287787d75f3d9ae04cd9364453e4685505a67367e46d76fe7c04ecbb08b709c",
  notes_ask: "044ba64d52e226ea6a03b08b3f7f4b0bdd72387d44b665f26404319b6f43f54a",
  notes_ask_again: "deff16809104456e8243f83785580befa1a7f19f44b62e3dd431d7e8ea3bca25",
  notes_ask_one_left_out: "dab6433aecd482b76f49f06f3e27205fb596f04a1944a6f995de2e2fc6361cb9",
  notes_ask_two_left_out: "d682e7bfe3eba7a65c85810ad9b729e761e0805b73d3f7a1e76e50f5a9f364ce",
  notes_left_out_line: "667c48a695cd9d5abd9d37e9ed7a84c8f6f12ac3cf8f9805c0b8ac94c448b81d",
  notes_result_cut: "4905e9a234432d9bb8961cb5c8290d8c421853bab8b2ab8bf6b859e7fc2bac89",
  notes_shape: "7c129c7ebeceecd797f93edf431491536712e8406b9979c4bbf4a947d5253bca",
  notes_system: "b7f429d8d6d6233913fff0bcb826704073b9decd93d1497a78f78dc37f7ed7f8",
};

function check(name, ok, detail) {
  checks += 1;
  let shown = "";
  if (!ok) {
    FAILED.push(name);
    if (detail !== undefined) {
      let text;
      try {
        text = typeof detail === "string" ? detail : JSON.stringify(detail);
      } catch {
        text = String(detail);
      }
      shown = "   " + String(text).slice(0, 600);
    }
  }
  console.log((ok ? "ok   " : "FAIL ") + "  " + name + shown);
}

const sha = (text) => crypto.createHash("sha256").update(String(text), "utf8").digest("hex");
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const texts = {}; // name -> a text the model reads, as the plugin wrote it

// ---- the pretend OpenClaw ------------------------------------------------------------------------
// What the plugin's one import from OpenClaw's SDK resolves to here: a session's stored messages,
// from a table these checks fill.
const world = (globalThis.__smallHoursPretendOpenClaw = { sessions: new Map(), asked: [], unreadable: false });
const PRETEND_SDK = `export async function readVisibleSessionTranscriptMessageEntries(params) {
  const world = globalThis.__smallHoursPretendOpenClaw;
  world.asked.push(params);
  if (world.unreadable) throw new Error("the pretend store cannot be read");
  return (world.sessions.get(params.sessionId) || []).map((message) => ({ message }));
}
`;

fs.mkdirSync(COPY, { recursive: true });
for (const name of ["index.js", "openclaw.plugin.json", "package.json"]) fs.copyFileSync(path.join(PLUGIN, name), path.join(COPY, name));
const pretendSdk = path.join(COPY, "node_modules", "openclaw");
fs.mkdirSync(pretendSdk, { recursive: true });
fs.writeFileSync(
  path.join(pretendSdk, "package.json"),
  JSON.stringify({
    name: "openclaw",
    version: "0.0.0",
    type: "module",
    exports: { "./plugin-sdk/session-transcript-runtime": "./session-transcript-runtime.js" },
  }),
);
fs.writeFileSync(path.join(pretendSdk, "session-transcript-runtime.js"), PRETEND_SDK);

// Loads the plugin afresh (nothing kept in memory from an earlier load) and registers it as
// OpenClaw does. AGENT names the agent's folder, in which the plugin keeps its state.
let loads = 0;
async function load({ config, env, agent = "agent" } = {}) {
  if (env === undefined) delete process.env.SMALL_HOURS_ENGINE_RECORD;
  else process.env.SMALL_HOURS_ENGINE_RECORD = env;
  loads += 1;
  const module = await import(pathToFileURL(path.join(COPY, "index.js")).href + "?load=" + loads);
  const registered = [];
  module.default({
    pluginConfig: config,
    registrationMode: "full",
    registerContextEngine: (id, factory) => registered.push({ id, factory }),
  });
  const agentDir = path.join(ROOT, agent);
  const engine = registered.length ? registered[0].factory({ agentDir }) : null;
  return { registered, engine, agentDir, folder: path.join(agentDir, "small-hours") };
}

function linesOf(file) {
  try {
    return fs
      .readFileSync(file, "utf8")
      .split("\n")
      .filter(Boolean)
      .map((line) => JSON.parse(line));
  } catch {
    return [];
  }
}
const recordOf = (loaded) => linesOf(path.join(loaded.folder, "record.jsonl"));
const eventsOf = (loaded, session) => recordOf(loaded).filter((line) => line.session === session);

// A conversation in the shapes OpenClaw keeps one in. The made-up conversation began an hour ago,
// so every stored message is older than any clear these checks make.
let moment = Date.now() - 3600 * 1000;
const at = () => (moment += 1000);
const user = (text, more = {}) => ({ role: "user", content: [{ type: "text", text }], timestamp: at(), ...more });
const said = (text, id) => ({ role: "assistant", content: [{ type: "text", text }], responseId: id, timestamp: at() });
const called = (name, args, id, text) => ({
  role: "assistant",
  content: [...(text ? [{ type: "text", text }] : []), { type: "toolCall", id: "call-" + id, name, arguments: args }],
  responseId: id,
  timestamp: at(),
});
const handed = (name, id, text, isError = false) => ({
  role: "toolResult",
  toolName: name,
  toolCallId: "call-" + id,
  content: [{ type: "text", text }],
  isError,
  timestamp: at(),
});
const ownNote = () => ({ role: "custom", customType: "runtime-context", timestamp: at() }); // a note of OpenClaw's to itself

// The model, for the request for the notes: it answers from a list, the last answer for ever.
function model(...answers) {
  const calls = [];
  return {
    calls,
    llm: {
      async complete(request) {
        calls.push(request);
        const answer = answers.length > 1 ? answers.shift() : answers[0];
        return typeof answer === "function" ? answer(request) : answer;
      },
    },
  };
}
const notesAnswer = (notes, next) => ({ text: JSON.stringify({ notes, next }), stopReason: "stop", usage: { input: 10, output: 5 } });
const wordsAnswer = (text, stopReason = "stop") => ({ text, stopReason });
const REFUSED = { text: "", stopReason: "error" };

// What OpenClaw hands compact() when its own count is over its line.
const overTheLine = (session, llm, more = {}) => ({
  sessionId: session,
  sessionKey: "agent:main:explicit:" + session,
  currentTokenCount: 50651,
  tokenBudget: 49152,
  compactionTarget: "budget",
  runtimeContext: llm ? { llm, trigger: "budget" } : { trigger: "budget" },
  ...more,
});
const askOf = (request) => request.messages[request.messages.length - 1].content;

const TASK =
  "Write unit tests for the parser in src/parser.py.\n\n1. Read the file in pieces.\n2. Write tests/test_parser.py.\n" +
  "Check: python -m pytest tests -q";
const NOTES = "Done: read src/parser.py (lines 1-2), it splits on spaces.\nLeft: write tests/test_parser.py.";
const NEXT = "Write tests/test_parser.py: one test for parse()";
const BEGINS = "Your memory was full, so everything before this message has been CLEARED on purpose (clear number ";
const GOES_ON =
  "Continue the current task from the existing transcript, preserving completed work. If an action was interrupted, " +
  "inspect its state before deciding whether to retry it. Do not restart the task or repeat completed actions.";

// ---- what the folder holds -----------------------------------------------------------------------
const manifest = JSON.parse(fs.readFileSync(path.join(COPY, "openclaw.plugin.json"), "utf8"));
const packageJson = JSON.parse(fs.readFileSync(path.join(COPY, "package.json"), "utf8"));
const source = fs.readFileSync(path.join(COPY, "index.js"), "utf8");
const imports = [...source.matchAll(/^import .* from "([^"]+)";$/gm)].map((m) => m[1]);
const importLines = source.split("\n").filter((line) => /^\s*import\b(?!\s*\()/.test(line));
const lateImports = [...source.matchAll(/\bimport\("([^"]+)"\)/g)].map((m) => m[1]);
const lateImportCalls = (source.match(/\bimport\s*\(/g) || []).length;
check(
  "the plugin is plain JavaScript with no dependency: it imports Node's crypto, fs and path and nothing else, from OpenClaw " +
    "the one call that reads a session, and it holds no call that opens a connection, starts a program or runs a text as code",
  same([...imports].sort(), ["node:crypto", "node:fs", "node:path"]) &&
    importLines.length === imports.length &&
    same(lateImports, ["openclaw/plugin-sdk/session-transcript-runtime"]) &&
    lateImportCalls === lateImports.length &&
    !/\bfetch\s*\(|\bWebSocket\b|\brequire\s*\(|\beval\s*\(|\bnew Function\b|\bprocess\.binding\b/.test(source) &&
    !packageJson.dependencies &&
    !packageJson.scripts,
  { imports, importLines, lateImports, lateImportCalls },
);
check(
  "the manifest names a context engine with the id small-hours, and the package names index.js as what OpenClaw loads",
  manifest.id === "small-hours" &&
    manifest.kind === "context-engine" &&
    same(packageJson.openclaw && packageJson.openclaw.extensions, ["./index.js"]) &&
    packageJson.type === "module" &&
    packageJson.license === "MIT",
  { manifest: manifest.id, kind: manifest.kind, openclaw: packageJson.openclaw },
);
// The engine's id, declared in the manifest as later versions of OpenClaw read it, and the version
// of OpenClaw the plugin was written for, in each place OpenClaw and its registry read one.
const written = (packageJson.openclaw && packageJson.openclaw.install && packageJson.openclaw.install.minHostVersion) || "";
const compat = (packageJson.openclaw && packageJson.openclaw.compat) || {};
const build = (packageJson.openclaw && packageJson.openclaw.build) || {};
check(
  "the manifest declares the engine's id, and the package names one version of OpenClaw as the oldest it works with and " +
    "the one it was written against",
  same(manifest.contextEngineIds, [manifest.id]) &&
    /^>=\d{4}\.\d+\.\d+$/.test(written) &&
    compat.pluginApi === written &&
    compat.minGatewayVersion === written.slice(2) &&
    build.openclawVersion === written.slice(2) &&
    build.pluginSdkVersion === written.slice(2),
  { contextEngineIds: manifest.contextEngineIds, openclaw: packageJson.openclaw },
);

// ---- registration --------------------------------------------------------------------------------
const first = await load();
const { engine } = first;
check(
  "it registers one context engine, under the manifest's id, and the engine carries the version of the manifest and the package",
  first.registered.length === 1 &&
    first.registered[0].id === manifest.id &&
    engine.info.id === manifest.id &&
    engine.info.version === manifest.version &&
    engine.info.version === packageJson.version,
  { registered: first.registered.map((r) => r.id), info: engine && engine.info, manifest: manifest.version, package: packageJson.version },
);
check(
  "it tells OpenClaw that it owns compaction and declares the durable-turn contract, both halves",
  engine.info.ownsCompaction === true &&
    same(engine.info.transcriptSemantics, {
      currentTurnFence: "before-current-turn-entry-v1",
      turnAdvancementIdempotency: "atomic-idempotent-v1",
    }) &&
    typeof engine.commitTurn === "function",
  engine.info,
);
check(
  "the parts of OpenClaw's interface it has no use for answer that nothing was done",
  same(await engine.bootstrap({}), { bootstrapped: false, reason: "small-hours keeps no copy of the conversation" }) &&
    same(await engine.ingest({}), { ingested: false }) &&
    same(await engine.ingestBatch({}), { ingestedCount: 0 }) &&
    same(await engine.maintain({}), { changed: false, bytesFreed: 0, rewrittenEntries: 0 }) &&
    (await engine.afterTurn({})) === undefined &&
    (await engine.dispose()) === undefined,
);

// ---- before a clear: nothing is changed -----------------------------------------------------------
const s1 = [
  user(TASK),
  ownNote(),
  called("read", { path: "src/parser.py", offset: 1, limit: 200 }, "r1", "I will read the parser first."),
  handed("read", "r1", "def parse(text):\n    return text.split()\n"),
  called("exec", { command: "python -m pytest tests -q" }, "r2"),
  handed("exec", "r2", "no tests ran", true),
  said("The parser is read. Next I write the tests.", "r3"),
];
world.sessions.set("s1", s1);
let out = await engine.assemble({ sessionId: "s1", messages: s1, tokenBudget: 49152 });
check(
  "while there has been no clear, the model is sent what OpenClaw holds, unchanged",
  out.messages === s1 && Number.isInteger(out.estimatedTokens) && out.estimatedTokens > 0 && recordOf(first).length === 0,
  { estimatedTokens: out.estimatedTokens, record: recordOf(first) },
);

// ---- a clear with notes --------------------------------------------------------------------------
let m = model(notesAnswer(NOTES, "Write   tests/test_parser.py:\n one test for parse()"));
let done = await engine.compact(overTheLine("s1", m.llm));
let request = m.calls[0] || { messages: [{}] };
check(
  "asked to compact, it reads the session from OpenClaw's store and asks the model for its notes once",
  m.calls.length === 1 && world.asked.length === 1 && world.asked[0].sessionId === "s1" && world.asked[0].sessionKey === "agent:main:explicit:s1",
  { calls: m.calls.length, asked: world.asked },
);
check(
  "the request for the notes carries the conversation as text: a call of a tool as a line in the model's own message, " +
    "what a tool handed back as the message after it, and OpenClaw's notes to itself left out",
  same(request.messages.slice(0, -1), [
    { role: "user", content: TASK },
    {
      role: "assistant",
      content:
        'I will read the parser first.\n[I called the tool read with these arguments: {"path":"src/parser.py","offset":1,"limit":200}]',
    },
    { role: "user", content: "[What the tool read handed back:]\ndef parse(text):\n    return text.split()\n" },
    { role: "assistant", content: '[I called the tool exec with these arguments: {"command":"python -m pytest tests -q"}]' },
    { role: "user", content: "[What the tool exec handed back (an error):]\nno tests ran" },
    { role: "assistant", content: "The parser is read. Next I write the tests." },
  ]),
  request.messages.slice(0, -1),
);
texts.notes_system = request.systemPrompt;
texts.notes_ask = askOf(request);
texts.notes_shape = JSON.stringify(request.responseFormat);
check(
  "that request asks for an answer of two required fields, notes and next, allows it 4,096 tokens, and names its purpose",
  request.purpose === "small-hours.notes" &&
    request.maxTokens === 4096 &&
    request.responseFormat &&
    request.responseFormat.type === "json_schema" &&
    request.responseFormat.json_schema.name === "small_hours_notes" &&
    request.responseFormat.json_schema.strict === true &&
    same(request.responseFormat.json_schema.schema.required, ["notes", "next"]) &&
    request.responseFormat.json_schema.schema.additionalProperties === false &&
    typeof request.systemPrompt === "string" &&
    request.messages[request.messages.length - 1].role === "user" &&
    askOf(request).startsWith("Your memory is full.") &&
    !("signal" in request),
  { purpose: request.purpose, maxTokens: request.maxTokens, responseFormat: request.responseFormat },
);
check(
  "it answers OpenClaw that it compacted, with the notes as the summary and OpenClaw's own count as the size before",
  done.ok === true &&
    done.compacted === true &&
    done.result.summary === NOTES &&
    done.result.tokensBefore === 50651 &&
    done.result.tokensAfter > 0 &&
    done.result.tokensAfter < done.result.tokensBefore,
  done,
);
const stateFile = path.join(first.folder, sha("s1").slice(0, 16) + ".json");
let state = {};
try {
  state = JSON.parse(fs.readFileSync(stateFile, "utf8"));
} catch {
  // the check below says so
}
check(
  "what it keeps of the session is one file in the agent's folder: the number of clears, the notes, the next action " +
    "(in one line), and which stored message the clear reaches up to",
  state.session === "s1" &&
    state.clears === 1 &&
    state.noted === 1 &&
    state.notes === NOTES &&
    state.next === NEXT &&
    state.covered &&
    state.covered.role === "assistant" &&
    state.covered.id === "r3" &&
    same(fs.readdirSync(first.folder).sort(), [path.basename(stateFile), "record.jsonl"].sort()),
  { state, files: fs.existsSync(first.folder) ? fs.readdirSync(first.folder) : null },
);
let events = eventsOf(first, "s1");
check(
  "its record has a line for the request for the notes and a line for the clear, with the notes' size and the message " +
    "that took the history's place",
  same(events.map((e) => e.event), ["notes asked", "clear"]) &&
    events[0].attempt === 1 &&
    events[0].level === 0 &&
    events[0].answered === true &&
    events[0].notes === true &&
    events[1].clear === 1 &&
    events[1].asked_by === "budget" &&
    events[1].tokens_by_openclaw === 50651 &&
    events[1].budget === 49152 &&
    events[1].stored_messages === 7 &&
    events[1].users_messages === 1 &&
    events[1].notes_chars === NOTES.length &&
    events[1].next === NEXT &&
    typeof events[1].handoff === "string" &&
    events.every((e) => e.engine === "small-hours" && e.version === manifest.version && typeof e.t === "number"),
  events.map((e) => ({ ...e, handoff: undefined })),
);

// ---- after the clear: one message in the place of the history -------------------------------------
const s1After = [
  user(GOES_ON), // OpenClaw's own line for going on after a compaction
  called("write", { path: "tests/test_parser.py", content: "def test_parse(): ..." }, "r4"),
  handed("write", "r4", "written"),
];
s1.push(...s1After);
out = await engine.assemble({ sessionId: "s1", messages: s1, tokenBudget: 49152 });
const handoff = out.messages[0] || {};
texts.handoff_with_notes = handoff.content;
check(
  "from then on the model is sent ONE message in the place of everything up to the clear, and what came after it as " +
    "OpenClaw holds it",
  out.messages.length === 4 &&
    handoff.role === "user" &&
    typeof handoff.content === "string" &&
    out.messages[1] === s1After[0] &&
    out.messages[2] === s1After[1] &&
    out.messages[3] === s1After[2] &&
    handoff.timestamp === state.clearedAt,
  { length: out.messages.length, roles: out.messages.map((message) => message.role) },
);
check(
  "that message holds the task word for word, the notes, and the next action as what to do now",
  String(handoff.content).startsWith(BEGINS + "1 of this session). Nothing is lost: the state of the work is in the files, the task follows here") &&
    String(handoff.content).includes(
      "\n\nTHE TASK, as it was given when this session began (its first message, word for word):\n" + TASK + "\n\nYOUR NOTES (",
    ) &&
    String(handoff.content).includes("\n" + NOTES + "\n\nWHAT TO DO NOW: " + NEXT + "\n- Do that now, from these notes.\n") &&
    !String(handoff.content).includes("WHAT THE USER WROTE AFTER THAT") &&
    handoff.content === events[1].handoff,
  handoff.content,
);
events = eventsOf(first, "s1");
check(
  "the record says once what went out in the history's place",
  events.length === 3 && events[2].event === "assembled" && events[2].handed === 10 && events[2].stands_for === 7 && events[2].sent === 4,
  events.slice(2),
);
const again = await engine.assemble({ sessionId: "s1", messages: out.messages, tokenBudget: 49152 });
check(
  "handed its own answer back before a further request of the same turn, it answers the same, and writes no further line",
  again.messages === out.messages && eventsOf(first, "s1").length === 3,
  { same: again.messages === out.messages, events: eventsOf(first, "s1").length },
);
check(
  "OpenClaw's own record of the conversation was not touched: the stored messages are the ones that were put there",
  world.sessions.get("s1") === s1 && s1.length === 10 && s1[0].content[0].text === TASK,
);

// ---- a second clear -------------------------------------------------------------------------------
const NOTES_2 = "Done: tests/test_parser.py written (1 test, passes).\nLeft: nothing.";
m = model(notesAnswer(NOTES_2, "nothing is left"));
done = await engine.compact(overTheLine("s1", m.llm, { currentTokenCount: 0, tokenBudget: 0 }));
request = m.calls[0] || { messages: [{}] };
check(
  "at the next clear the request for the notes begins with the message of the clear before it, and holds what came since",
  done.ok === true &&
    request.messages.length === 5 &&
    request.messages[0].role === "user" &&
    request.messages[0].content === handoff.content &&
    request.messages[1].content === GOES_ON &&
    request.messages[2].content === '[I called the tool write with these arguments: {"path":"tests/test_parser.py","content":"def test_parse(): ..."}]' &&
    request.messages[3].content === "[What the tool write handed back:]\nwritten",
  request.messages.map((message) => String(message.content).slice(0, 80)),
);
check(
  "where OpenClaw gives no count of its own (a compaction its user asked for), the size before is the engine's own guess, " +
    "and larger than the size after",
  done.result.tokensBefore > done.result.tokensAfter && done.result.tokensAfter > 0,
  done.result,
);
const s1Later = [called("exec", { command: "python -m pytest tests -q" }, "r5"), handed("exec", "r5", "1 passed")];
s1.push(...s1Later);
const second = await engine.assemble({ sessionId: "s1", messages: s1, tokenBudget: 49152 });
texts.handoff_nothing_left = second.messages[0] && second.messages[0].content;
check(
  "after it the one message is that of the second clear, and notes that say nothing is left turn into the word to stop",
  second.messages.length === 3 &&
    String(second.messages[0].content).startsWith(BEGINS + "2 of this session).") &&
    String(second.messages[0].content).includes(NOTES_2) &&
    !String(second.messages[0].content).includes(NOTES) &&
    String(second.messages[0].content).includes(
      "WHAT TO DO NOW: your notes say that nothing is left to do. If that is so, start nothing new and do not check everything once more: " +
        "say in two or three lines what you made and how it was checked, and stop.",
    ) &&
    second.messages[1] === s1Later[0] &&
    second.messages[2] === s1Later[1],
  second.messages.map((message) => String(message.content || message.role).slice(0, 120)),
);
// what OpenClaw hands over inside a turn that began before the second clear: the first clear's message, then the rest
const inTurn = await engine.assemble({ sessionId: "s1", messages: [handoff, ...s1After, ...s1Later], tokenBudget: 49152 });
check(
  "handed the message of the EARLIER clear with what followed it, it puts the newest clear's message first and drops what " +
    "that clear stands for",
  inTurn.messages.length === 3 &&
    inTurn.messages[0].content === second.messages[0].content &&
    inTurn.messages[1] === s1Later[0] &&
    inTurn.messages[2] === s1Later[1],
  inTurn.messages.map((message) => String(message.content || message.role).slice(0, 80)),
);

// ---- a clear without notes, after one with notes ---------------------------------------------------
s1.push(said("All done.", "r6"));
m = model(wordsAnswer("I would rather go on working."));
done = await engine.compact(overTheLine("s1", m.llm));
const third = await engine.assemble({ sessionId: "s1", messages: s1, tokenBudget: 49152 });
texts.notes_ask_again = m.calls[1] ? askOf(m.calls[1]) : undefined;
texts.handoff_without_notes_after_notes = third.messages[0] && third.messages[0].content;
const without = eventsOf(first, "s1").filter((e) => e.event === "CLEAR WITHOUT NOTES").pop() || {};
check(
  "a model that never answers with its notes is asked three times, the second and third time with the word that its last " +
    "answer was not the JSON object",
  m.calls.length === 3 &&
    askOf(m.calls[0]) === texts.notes_ask &&
    askOf(m.calls[1]) === texts.notes_ask + '\n\nYour last answer was not that JSON object. Answer with the JSON object alone: {"notes": "...", "next": "..."}' &&
    askOf(m.calls[2]) === askOf(m.calls[1]),
  m.calls.map((call) => askOf(call).slice(-120)),
);
check(
  "then it clears WITHOUT new notes and says so, in its record and to the model, which gets the notes of the clear before " +
    "with their number (OpenClaw is handed those as the summary)",
  done.ok === true &&
    done.compacted === true &&
    done.result.summary === NOTES_2 &&
    without.why === "the answer held no notes" &&
    without.clear === 3 &&
    third.messages.length === 1 &&
    String(third.messages[0].content).startsWith(
      BEGINS + "3 of this session). This time no notes could be taken from you before the clear, so what you did since your notes were written (at clear number 2) is in the files alone.",
    ) &&
    String(third.messages[0].content).includes("YOUR NOTES from clear number 2 (they say where the work stood then; what you did after that is not in them):\n" + NOTES_2) &&
    String(third.messages[0].content).includes("WHAT TO DO NOW: find out from the files where the work stands:"),
  { done, without: { ...without, handoff: undefined }, message: third.messages[0] && third.messages[0].content },
);

// ---- what is kept survives a restart ---------------------------------------------------------------
const restarted = await load();
const afterRestart = await restarted.engine.assemble({ sessionId: "s1", messages: s1, tokenBudget: 49152 });
check(
  "loaded afresh (a restart of OpenClaw), it finds the session's clears again in its file and sends the same one message",
  afterRestart.messages.length === 1 && afterRestart.messages[0].content === third.messages[0].content,
  afterRestart.messages.map((message) => String(message.content || message.role).slice(0, 80)),
);

// ---- sessions are OpenClaw's -----------------------------------------------------------------------
const s2 = [user(TASK), said("I begin.", "q1")];
world.sessions.set("s2", s2);
out = await restarted.engine.assemble({ sessionId: "s2", messages: s2, tokenBudget: 49152 });
check(
  "a second session that begins with the same words is another session: nothing of the first one's clears reaches it",
  out.messages === s2,
  out.messages.map((message) => message.role),
);
check(
  "a turn it is told of twice is answered as told twice, per session",
  same(await restarted.engine.commitTurn({ sessionId: "s2", advancementKey: "turn-1" }), { status: "committed" }) &&
    same(await restarted.engine.commitTurn({ sessionId: "s2", advancementKey: "turn-1" }), { status: "duplicate" }) &&
    same(await restarted.engine.commitTurn({ sessionId: "s2", advancementKey: "turn-2" }), { status: "committed" }) &&
    same(await restarted.engine.commitTurn({ sessionId: "s1", advancementKey: "turn-1" }), { status: "committed" }),
);

// ---- what the user wrote later ---------------------------------------------------------------------
const M2 = "Also cover empty input: parse('') must give an empty list.";
const M3 = "And name the test file tests/test_parse.py, not tests/test_parser.py.";
const chat = [user(TASK), said("I read the parser.", "c1"), user(M2), said("Noted, I add that case.", "c2"), user(M3)];
world.sessions.set("chat", chat);
m = model(notesAnswer(NOTES, NEXT));
done = await engine.compact(overTheLine("chat", m.llm));
out = await engine.assemble({ sessionId: "chat", messages: chat, tokenBudget: 49152 });
texts.handoff_with_later_messages = out.messages[0] && out.messages[0].content;
check(
  "every message of the user's is handed over after a clear, word for word and numbered, and one the model had not answered " +
    "yet is marked as going first",
  done.ok === true &&
    out.messages.length === 1 &&
    askOf(m.calls[0]) === texts.notes_ask &&
    String(out.messages[0].content).includes("what the user wrote follows here, word for word, and your own notes follow below it.") &&
    String(out.messages[0].content).includes(
      "WHAT THE USER WROTE AFTER THAT (word for word, the oldest first):\n[message 2] " + M2 + "\n[message 3, the newest, not answered yet] " + M3 + "\n\nYOUR NOTES (",
    ) &&
    String(out.messages[0].content).includes(
      "WHAT TO DO NOW: " + NEXT + "\n- The user's newest message (message 3 above) is not answered yet. Where it asks for something else than the line above, it goes first.\n- Do that now, from these notes.",
    ),
  out.messages[0] && out.messages[0].content,
);
check(
  "where the clear reaches up to a message of the user's, which carries no name, it is found again by its moment",
  eventsOf(first, "chat").some((e) => e.event === "assembled" && e.stands_for === 5 && e.sent === 1),
  eventsOf(first, "chat").map((e) => e.event),
);

const narrow = await load({ config: { laterChars: 10, notesTokens: 8192, notesAttempts: 1 }, agent: "narrow" });
const M4 = "One more thing: keep each test under ten lines.";
const chat2 = [user(TASK), said("a", "d1"), user(M2), said("b", "d2"), user(M3), said("c", "d3")];
world.sessions.set("chat2", chat2);
m = model(notesAnswer(NOTES, NEXT));
await narrow.engine.compact(overTheLine("chat2", m.llm));
out = await narrow.engine.assemble({ sessionId: "chat2", messages: chat2, tokenBudget: 49152 });
texts.notes_ask_one_left_out = askOf(m.calls[0] || { messages: [{}] });
texts.handoff_one_left_out = out.messages[0] && out.messages[0].content;
check(
  "with room for fewer of the later messages (the setting laterChars), the newest is handed over whatever its length, the " +
    "older one is named as left out, and the request for the notes says that it belongs in the notes",
  String(texts.notes_ask_one_left_out).includes(
    " (Of the user's messages after the first, only the newest are handed over: 1 older one is not, so what it asked for belongs in the notes.)",
  ) &&
    String(out.messages[0].content).includes(
      "WHAT THE USER WROTE AFTER THAT (word for word, the oldest first):\n[1 earlier message of the user's is left out here. What it asked for is in your notes, if you noted it.]\n[message 3] " + M3 + "\n\n",
    ) &&
    !String(out.messages[0].content).includes(M2) &&
    !String(out.messages[0].content).includes("not answered yet") &&
    m.calls[0].maxTokens === 8192,
  { ask: texts.notes_ask_one_left_out, message: out.messages[0] && out.messages[0].content, maxTokens: m.calls[0] && m.calls[0].maxTokens },
);
const chat3 = [...chat2, user(M4), said("d", "d4")];
world.sessions.set("chat3", chat3);
m = model(wordsAnswer("no notes from me"));
done = await narrow.engine.compact(overTheLine("chat3", m.llm));
out = await narrow.engine.assemble({ sessionId: "chat3", messages: chat3, tokenBudget: 49152 });
texts.notes_ask_two_left_out = askOf(m.calls[0] || { messages: [{}] });
texts.handoff_without_notes = out.messages[0] && out.messages[0].content;
check(
  "the setting notesAttempts is how often the model is asked (here once), and a first clear without notes tells the model " +
    "that what it did is in the files alone",
  m.calls.length === 1 &&
    done.ok === true &&
    String(texts.notes_ask_two_left_out).includes("2 older ones are not, so what they asked for belongs in the notes.)") &&
    String(out.messages[0].content).startsWith(
      BEGINS + "1 of this session). This time no notes could be taken from you before the clear, so what you did since this session began is in the files alone.",
    ) &&
    String(out.messages[0].content).includes("[2 earlier messages of the user's are left out here. What they asked for is in your notes, if you noted it.]\n[message 4] " + M4) &&
    !String(out.messages[0].content).includes("YOUR NOTES"),
  { calls: m.calls.length, message: out.messages[0] && out.messages[0].content },
);

// ---- OpenClaw's own messages under the user's role --------------------------------------------------
const woken = [
  user(TASK),
  called("exec", { command: "sleep 30 && echo done", background: true }, "w1"),
  handed("exec", "w1", "Command still running (session calm-reef, pid 83)."),
  said("I wait for the command.", "w2"),
  user("Exec completed (calm-reef, code 0) :: done", { provenance: { kind: "internal_system" } }),
  said("The command has ended.", "w3"),
  user(GOES_ON),
  said("I go on.", "w4"),
];
world.sessions.set("woken", woken);
m = model(notesAnswer(NOTES, ""));
await engine.compact(overTheLine("woken", m.llm));
out = await engine.assemble({ sessionId: "woken", messages: woken, tokenBudget: 49152 });
texts.handoff_no_next_action = out.messages[0] && out.messages[0].content;
events = eventsOf(first, "woken");
const clearLine = events.find((e) => e.event === "clear") || {};
check(
  "messages OpenClaw keeps under the user's role but marks as its own (a command has ended; its line for going on) are not " +
    "handed over as something the user wrote",
  clearLine.users_messages === 1 &&
    same((clearLine.user_entries || []).map((entry) => entry.own), [true, false, false]) &&
    !String(out.messages[0].content).includes("WHAT THE USER WROTE AFTER THAT") &&
    !String(out.messages[0].content).includes("Exec completed") &&
    String(out.messages[0].content).includes("the task follows here as it was given when this session began, word for word"),
  { clearLine: { ...clearLine, handoff: undefined }, message: out.messages[0] && out.messages[0].content },
);
check(
  "notes that name no next action tell the model to decide the one next thing from them",
  String(out.messages[0].content).includes(
    "WHAT TO DO NOW: your notes name no next action. Decide the one next thing from them (which file, what to write or change in it) and do it.",
  ),
  out.messages[0] && out.messages[0].content,
);

// ---- when the notes do not come at once -------------------------------------------------------------
const late = [user(TASK), said("Working.", "l1")];
world.sessions.set("late", late);
m = model(wordsAnswer("Let me think about that."), wordsAnswer('{"notes": "no next field"}'), wordsAnswer('Here they are:\n{"notes": "N", "next": "do X"}\nThat is all.'));
done = await engine.compact(overTheLine("late", m.llm));
events = eventsOf(first, "late");
check(
  "an answer that is no JSON, or lacks a field, is asked for again; one that holds the object among other words is taken",
  m.calls.length === 3 &&
    done.ok === true &&
    done.result.summary === "N" &&
    same(events.map((e) => [e.event, e.attempt, e.notes]), [
      ["notes asked", 1, false],
      ["notes asked", 2, false],
      ["notes asked", 3, true],
      ["clear", undefined, undefined],
    ]) &&
    events[0].answer_begins === "Let me think about that.",
  events.map((e) => [e.event, e.attempt, e.notes, e.answer_begins]),
);

// A long conversation: twelve commands, each with 5,000 characters handed back.
function longConversation() {
  const list = [user(TASK)];
  for (let i = 1; i <= 12; i++) {
    list.push(called("exec", { command: "step " + i }, "x" + i));
    list.push(handed("exec", "x" + i, ("output of step " + i + "\n").repeat(400).slice(0, 5000)));
  }
  return list;
}
const sizeOf = (call) => call.messages.reduce((total, message) => total + message.content.length, 0);

const refusedOnce = longConversation();
world.sessions.set("refused-once", refusedOnce);
m = model(REFUSED, notesAnswer(NOTES, NEXT));
done = await engine.compact(overTheLine("refused-once", m.llm));
texts.notes_result_cut = m.calls[1] ? m.calls[1].messages[2].content : undefined;
events = eventsOf(first, "refused-once");
check(
  "a request for the notes that the model server refuses is sent again smaller: every result of a tool cut to 2,000 " +
    "characters, its beginning and its end, with a line that says how much is left out",
  m.calls.length === 2 &&
    done.ok === true &&
    done.result.summary === NOTES &&
    m.calls[0].messages.length === 26 &&
    m.calls[1].messages.length === 26 &&
    sizeOf(m.calls[1]) < sizeOf(m.calls[0]) / 2 &&
    String(texts.notes_result_cut).includes("\n[... 3000 characters are left out here, so that the request for your notes fits into the window ...]\n") &&
    same(events.map((e) => [e.event, e.level, e.answered]), [
      ["notes asked", 0, false],
      ["notes asked", 1, true],
      ["clear", undefined, undefined],
    ]) &&
    events[0].error === "the model server did not answer (OpenClaw names no reason)",
  { calls: m.calls.map(sizeOf), events: events.map((e) => [e.event, e.level, e.answered, e.error]) },
);

const refusedAlways = longConversation();
world.sessions.set("refused-always", refusedAlways);
m = model(REFUSED);
done = await engine.compact(overTheLine("refused-always", m.llm));
out = await engine.assemble({ sessionId: "refused-always", messages: refusedAlways, tokenBudget: 49152 });
texts.notes_left_out_line = m.calls[2] ? m.calls[2].messages[1].content : undefined;
events = eventsOf(first, "refused-always");
check(
  "a model server that answers no request for the notes, down to the smallest (the task, a line for what is left out, the " +
    "newest six messages), gets NO clear: OpenClaw is told that nothing was compacted, and the conversation stays as it is",
  m.calls.length === 3 &&
    done.ok === false &&
    done.compacted === false &&
    done.reason === "small-hours: the model did not answer the request for its notes" &&
    m.calls[2].messages.length === 9 &&
    m.calls[2].messages[0].content === TASK &&
    texts.notes_left_out_line ===
      "[18 earlier messages of this session are left out here, so that this request fits into the window. What was done in them is in the files.]" &&
    same(events.map((e) => [e.event, e.level]), [
      ["notes asked", 0],
      ["notes asked", 1],
      ["notes asked", 2],
      ["NO CLEAR", undefined],
    ]) &&
    out.messages === refusedAlways &&
    !fs.existsSync(path.join(first.folder, sha("refused-always").slice(0, 16) + ".json")),
  { done, calls: m.calls.map((call) => call.messages.length), events: events.map((e) => [e.event, e.level]), line: texts.notes_left_out_line },
);

const thrown = longConversation();
world.sessions.set("thrown", thrown);
m = model(() => {
  throw new Error("the request is too large for the window");
}, notesAnswer(NOTES, NEXT));
done = await engine.compact(overTheLine("thrown", m.llm));
events = eventsOf(first, "thrown");
check(
  "a refusal that reaches the plugin as an error is handled the same way, and the record keeps its words",
  m.calls.length === 2 && done.ok === true && events[0].error === "the request is too large for the window" && events[1].level === 1,
  events.map((e) => [e.event, e.level, e.error]),
);

const cutOff = longConversation();
world.sessions.set("cut-off", cutOff);
m = model(wordsAnswer('{"notes": "Done: steps 1 to 9. Left: ste', "length"), notesAnswer(NOTES, NEXT));
done = await engine.compact(overTheLine("cut-off", m.llm));
events = eventsOf(first, "cut-off");
check(
  "an answer for the notes that breaks off at its length limit is asked for again from the next smaller view, which leaves " +
    "the answer more room",
  m.calls.length === 2 &&
    done.ok === true &&
    same(events.map((e) => [e.event, e.attempt, e.level, e.stop]), [
      ["notes asked", 1, 0, "length"],
      ["notes asked", 2, 1, "stop"],
      ["clear", undefined, undefined, undefined],
    ]),
  events.map((e) => [e.event, e.attempt, e.level, e.stop]),
);

const farPast = longConversation();
world.sessions.set("far-past", farPast);
m = model(notesAnswer(NOTES, NEXT));
await engine.compact(overTheLine("far-past", m.llm, { currentTokenCount: 80000 }));
check(
  "where OpenClaw's count is far past its line already (more than one and a half times), the first request for the notes " +
    "is the smaller one",
  m.calls.length === 1 && eventsOf(first, "far-past")[0].level === 1 && m.calls[0].messages[2].content === texts.notes_result_cut,
  eventsOf(first, "far-past").map((e) => [e.event, e.level]),
);

// ---- when there is no clear ------------------------------------------------------------------------
const controller = new AbortController();
const ended = [user(TASK), said("Working.", "e1")];
world.sessions.set("ended", ended);
m = model((request) => {
  controller.abort();
  throw new Error("This operation was aborted");
});
done = await engine.compact(overTheLine("ended", m.llm, { abortSignal: controller.signal }));
events = eventsOf(first, "ended");
check(
  "the request for the notes carries OpenClaw's signal for ending a compaction, and when OpenClaw ends it there is no " +
    "clear and no second request",
  m.calls.length === 1 &&
    m.calls[0].signal === controller.signal &&
    done.ok === false &&
    done.compacted === false &&
    /^small-hours: OpenClaw ended the compaction after \d+ s, while the model was asked for its notes$/.test(done.reason) &&
    same(events.map((e) => e.event), ["notes asked", "NO CLEAR"]),
  { done, events: events.map((e) => e.event) },
);

world.sessions.set("nobody", [said("Hello.", "n1")]);
m = model(notesAnswer(NOTES, NEXT));
done = await engine.compact(overTheLine("nobody", m.llm));
world.unreadable = true;
world.sessions.set("unreadable", [user(TASK)]);
const unreadable = await engine.compact(overTheLine("unreadable", m.llm));
world.unreadable = false;
check(
  "no clear without the user's words in hand: a session with no message of the user's, or one that cannot be read, is " +
    "left as it is, and the model is not asked",
  m.calls.length === 0 &&
    same(done, { ok: false, compacted: false, reason: "small-hours: OpenClaw's record of the session holds no message of the user's" }) &&
    same(unreadable, { ok: false, compacted: false, reason: "small-hours: OpenClaw's record of the session could not be read" }) &&
    same(eventsOf(first, "nobody").map((e) => e.event), ["NO CLEAR"]) &&
    same(eventsOf(first, "unreadable").map((e) => e.event), ["ERROR", "NO CLEAR"]),
  { done, unreadable },
);
check(
  "asked to compact with no session named, it answers that nothing was compacted",
  same(await engine.compact({}), { ok: false, compacted: false, reason: "small-hours: OpenClaw named no session" }),
);

const noModel = [user(TASK), said("Working.", "o1")];
world.sessions.set("no-model", noModel);
done = await engine.compact(overTheLine("no-model", null));
events = eventsOf(first, "no-model");
check(
  "where OpenClaw gives it no access to the model, it clears without notes and its record says why",
  done.ok === true &&
    done.result.summary === "" &&
    same(events.map((e) => e.event), ["CLEAR WITHOUT NOTES"]) &&
    events[0].why === "OpenClaw gave the engine no access to the model for this compaction",
  events,
);

// ---- where the record goes -------------------------------------------------------------------------
const byEnv = path.join(ROOT, "by-env.jsonl");
const bySetting = path.join(ROOT, "by-setting", "record.jsonl");
const fromEnv = await load({ env: byEnv, agent: "env" });
world.sessions.set("env", [user(TASK), said("Working.", "v1")]);
await fromEnv.engine.compact(overTheLine("env", model(notesAnswer(NOTES, NEXT)).llm));
const fromSetting = await load({ env: byEnv, config: { record: bySetting }, agent: "setting" });
world.sessions.set("setting", [user(TASK), said("Working.", "v2")]);
await fromSetting.engine.compact(overTheLine("setting", model(notesAnswer(NOTES, NEXT)).llm));
check(
  "the record goes to the file SMALL_HOURS_ENGINE_RECORD names, or to the file the setting record names, which wins; such a " +
    "file also gets a line when the plugin is registered",
  same(linesOf(byEnv).map((e) => e.event), ["registered", "notes asked", "clear"]) &&
    same(linesOf(bySetting).map((e) => e.event), ["registered", "notes asked", "clear"]) &&
    linesOf(bySetting)[0].mode === "full" &&
    recordOf(fromEnv).length === 0 &&
    recordOf(fromSetting).length === 0,
  { byEnv: linesOf(byEnv).map((e) => e.event), bySetting: linesOf(bySetting).map((e) => e.event) },
);
delete process.env.SMALL_HOURS_ENGINE_RECORD;

// ---- who can read what it keeps --------------------------------------------------------------------
// The record and the state files hold what the user wrote and the model's notes. Where the system
// has such rights (not on Windows), a folder and a file the plugin makes are their owner's alone.
if (process.platform === "win32") {
  console.log("not run  the rights of the plugin's files: Windows keeps none of this kind");
} else {
  const rights = (file) => (fs.statSync(file).mode & 0o777).toString(8);
  const kept = Object.fromEntries(
    [
      first.folder,
      ...fs.readdirSync(first.folder).map((name) => path.join(first.folder, name)),
      path.dirname(bySetting),
      bySetting,
      byEnv,
    ].map((file) => [path.relative(ROOT, file), rights(file)]),
  );
  const stateFiles = Object.keys(kept).filter((name) => /[0-9a-f]{16}\.json$/.test(name));
  check(
    "what it keeps is its owner's alone: the record and every state file with mode 600, the folders it makes with mode 700",
    stateFiles.length > 0 &&
      kept[path.relative(ROOT, path.join(first.folder, "record.jsonl"))] === "600" &&
      Object.entries(kept).every(([name, mode]) => mode === (/\.jsonl?$/.test(name) ? "600" : "700")),
    kept,
  );
}

// ---- the texts the model reads ---------------------------------------------------------------------
const fingerprints = Object.fromEntries(
  Object.keys(texts)
    .sort()
    .map((name) => [name, typeof texts[name] === "string" ? sha(texts[name]) : "missing"]),
);
if (PRINT_PINS) {
  console.log("\nconst PINS = {");
  for (const name of Object.keys(fingerprints)) console.log("  " + name + ': "' + fingerprints[name] + '",');
  console.log("};\n");
}
for (const name of Object.keys(PINS).sort()) {
  check("the text the model reads is the one held here, byte for byte: " + name, fingerprints[name] === PINS[name], fingerprints[name]);
}
check(
  "every text of the plugin's that these checks collect is held by a fingerprint",
  Object.keys(fingerprints).length > 0 && same(Object.keys(fingerprints), Object.keys(PINS).sort()),
  Object.keys(fingerprints).filter((name) => !(name in PINS)),
);

console.log();
console.log(FAILED.length ? "NOT as expected: " + FAILED.length + " of " + checks + " check(s)" : "all " + checks + " as expected");
if (FAILED.length) {
  console.log("The files of this run are kept for a look: " + ROOT);
} else {
  fs.rmSync(ROOT, { recursive: true, force: true });
}
process.exit(FAILED.length ? 1 : 0);
