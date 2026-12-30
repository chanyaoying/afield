// Starts Even Terminal's own wrapper (`even-terminal <args>`), and answers its Claude hooks itself.
//
// Even 0.20 registers `node <argv[1]> _claude-hook` for nine hook events. Started through this file,
// argv[1] is this file, so two things get better without touching Even's package:
// - Speed: Even's hook loads the whole program (0.7 s per hook, twice per tool call); this one doesn't.
// - Order: Claude Code writes a turn's last message to the transcript only after the Stop hook ends,
//   but Even reads the transcript during that hook. The glasses then miss the reply, and get it at
//   the start of the next turn. Here the Stop hook ends at once, and Even is told once the reply is there.
// contract: EVEN-6
import { spawn } from "node:child_process";
import { accessSync, closeSync, constants, existsSync, fstatSync, openSync, readSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SAVE_MS = 3000; // how long the last message may take to reach the transcript
const TAIL = 256 * 1024;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Even Terminal's program: what `even-terminal` on PATH points to. */
export function evenProgram(path = process.env.PATH ?? "") {
  for (const dir of path.split(delimiter)) {
    const file = join(dir || ".", "even-terminal");
    try { accessSync(file, constants.X_OK); return realpathSync(file); } catch { /* next folder */ }
  }
  throw new Error("even-terminal is not on PATH");
}

/** Whether the turn's last message is in the transcript: assistant text after the last user line. */
export function saved(lines, message) {
  for (const line of lines.toReversed()) {
    let entry;
    try { entry = JSON.parse(line); } catch { continue; } // cut off at the start, or still being written
    if (entry.isSidechain) continue;
    if (entry.type === "user") return false;
    const content = entry.type === "assistant" ? entry.message?.content : null;
    if (Array.isArray(content) && content.some((b) => b?.type === "text" && b.text?.trim() === message.trim())) return true;
  }
  return false;
}

function lastLines(path, bytes) {
  const fd = openSync(path, "r");
  try {
    const size = fstatSync(fd).size;
    const buffer = Buffer.alloc(Math.min(size, bytes));
    const count = readSync(fd, buffer, 0, buffer.length, size - buffer.length);
    return buffer.toString("utf8", 0, count).split("\n");
  } finally { closeSync(fd); }
}

async function tellEven(body, wait) {
  const response = await fetch(process.env.EVEN_TERMINAL_CLAUDE_HOOK, {
    method: "POST", body, redirect: "error",
    headers: { Authorization: `Bearer ${process.env.EVEN_TERMINAL_CLAUDE_TOKEN}`, "Content-Type": "application/json" },
    ...(wait ? {} : { signal: AbortSignal.timeout(10_000) }), // a permission waits for you, like in Even's hook
  });
  if (!response.ok) throw new Error(`Claude hook rejected: ${await response.text()}`);
  return response.text();
}

/** The file that says "a finished turn is still being reported" for this wrapped session. */
const marker = () => join(tmpdir(), `afield-even-stop-${new URL(process.env.EVEN_TERMINAL_CLAUDE_HOOK).pathname.split("/").pop()}`);

async function hook() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const body = Buffer.concat(chunks);
  const event = JSON.parse(body.toString("utf8"));
  const name = event.hook_event_name;
  if (name === "Stop" && event.last_assistant_message && event.transcript_path) {
    writeFileSync(marker(), "", { mode: 0o600 });
    const child = spawn(process.execPath, [fileURLToPath(import.meta.url), "_afield-stop"],
      { detached: true, stdio: ["pipe", "ignore", "ignore"] });
    await new Promise((resolve, reject) => { child.on("error", reject); child.stdin.end(body, resolve); });
    child.unref();
    process.stdout.write("{}");
    return;
  }
  // The next turn must not start on the glasses before the last one has ended there.
  if (name === "UserPromptSubmit" || name === "SessionEnd") {
    for (const end = Date.now() + SAVE_MS + 1000; existsSync(marker()) && Date.now() < end;) await sleep(20);
  }
  process.stdout.write(await tellEven(body, name === "PermissionRequest"));
}

async function reportStop() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const body = Buffer.concat(chunks);
  try {
    const { transcript_path: path, last_assistant_message: message } = JSON.parse(body.toString("utf8"));
    const bytes = TAIL + Buffer.byteLength(message) * 2;
    for (const end = Date.now() + SAVE_MS; Date.now() < end; await sleep(25)) {
      try { if (saved(lastLines(path, bytes), message)) break; } catch { /* not there yet */ }
    }
    await tellEven(body);
  } finally { rmSync(marker(), { force: true }); }
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv[2] === "_claude-hook") await hook();
  else if (process.argv[2] === "_afield-stop") await reportStop();
  else await import(pathToFileURL(evenProgram()).href);
}
