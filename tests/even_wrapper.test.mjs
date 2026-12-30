import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { appendFileSync, mkdtempSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { evenProgram, saved } from "../lib/even_wrapper.mjs";

const WRAPPER = fileURLToPath(new URL("../lib/even_wrapper.mjs", import.meta.url));
const say = (text, extra) => JSON.stringify({ type: "assistant", message: { content: [{ type: "text", text }] }, ...extra });
const ask = (text) => JSON.stringify({ type: "user", message: { content: text } });

test("a reply counts as saved only when it follows the last message to Claude", () => {
  assert.equal(saved([ask("hi"), say("Done.")], "Done."), true);
  assert.equal(saved([ask("a"), say("Done."), ask("b")], "Done."), false); // the same words, one turn earlier
  assert.equal(saved([ask("Reply with Done."), ""], "Done."), false);
  assert.equal(saved([ask("a"), say("Done.", { isSidechain: true })], "Done."), false); // a subagent's
  assert.equal(saved(['cut off"}', ask("a"), say("Done.\n"), '{"type":"system"}', '{"half'], "Done."), true);
});

test("Even is found on PATH, or named as missing", () => {
  assert.throws(() => evenProgram("/nonexistent"), /not on PATH/);
});

async function even(t, reply = () => [200, "{}"]) {
  const got = [];
  const server = createServer(async (req, res) => {
    let body = ""; for await (const c of req) body += c;
    const event = JSON.parse(body);
    got.push({ name: event.hook_event_name, at: Date.now(), auth: req.headers.authorization });
    const [status, text] = reply(event); res.writeHead(status).end(text);
  }).listen(0, "127.0.0.1");
  await new Promise((r) => server.once("listening", r));
  t.after(() => server.close());
  const url = `http://127.0.0.1:${server.address().port}/hook/test-${process.pid}-${Math.random()}`;
  const hook = (event) => new Promise((resolve) => {
    const child = spawn(process.execPath, [WRAPPER, "_claude-hook"], { env: { ...process.env, EVEN_TERMINAL_CLAUDE_HOOK: url, EVEN_TERMINAL_CLAUDE_TOKEN: "tok" }, stdio: ["pipe", "pipe", "ignore"] });
    let out = ""; child.stdout.on("data", (d) => { out += d; });
    child.on("close", (code) => resolve({ code, out, at: Date.now() }));
    child.stdin.end(JSON.stringify(event));
  });
  return { got, hook };
}

test("Stop ends at once, reaches Even once the reply is saved, and the next turn waits for that", async (t) => {
  const { got, hook } = await even(t);
  const path = join(mkdtempSync(join(tmpdir(), "even-")), "t.jsonl");
  writeFileSync(path, `${ask("hi")}\n`);
  const stop = await hook({ hook_event_name: "Stop", transcript_path: path, last_assistant_message: "Hello" });
  assert.deepEqual([stop.code, stop.out], [0, "{}"]);
  assert.equal(got.length, 0); // Claude has not saved the reply yet
  const next = hook({ hook_event_name: "UserPromptSubmit" });
  await new Promise((r) => setTimeout(r, 400));
  assert.equal(got.length, 0);
  appendFileSync(path, `${say("Hello")}\n`);
  await next;
  assert.deepEqual(got.map((g) => g.name), ["Stop", "UserPromptSubmit"]);
  assert.equal(got[0].auth, "Bearer tok");
});

test("a reply that never gets saved doesn't hold the turn open", async (t) => {
  const { got, hook } = await even(t);
  await hook({ hook_event_name: "Stop", transcript_path: "/nonexistent", last_assistant_message: "x" });
  await hook({ hook_event_name: "UserPromptSubmit" });
  assert.deepEqual(got.map((g) => g.name), ["Stop", "UserPromptSubmit"]);
});

test("Even's decision goes back to Claude, and a refusal by Even is an error", async (t) => {
  const { hook } = await even(t, (e) => e.hook_event_name === "PermissionRequest" ? [200, '{"allow":1}'] : [409, "no"]);
  assert.equal((await hook({ hook_event_name: "PermissionRequest" })).out, '{"allow":1}');
  assert.notEqual((await hook({ hook_event_name: "PreToolUse" })).code, 0);
});
