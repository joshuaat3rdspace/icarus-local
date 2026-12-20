// Pinned Linq 2.8.1 verifies the original signed WSS payload before its JSON
// output path. Nothing from its logger (including the session secret) escapes.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { createHash } from "node:crypto";

const bin = path.resolve("node_modules/@linqapp/cli");
const hash = f => createHash("sha256").update(fs.readFileSync(path.join(bin, f))).digest("hex");
if (process.stdout.isTTY || process.stdin.isTTY ||
    JSON.parse(fs.readFileSync(path.join(bin, "package.json"))).version !== "2.8.1" ||
    hash("dist/commands/webhooks/listen.js") !== "a6f95759ea450158b4bb132224ca0efb33f6b0673b2fa80e60a441bc70777e97") process.exit(72);
const token = fs.readFileSync(0, "utf8");
if (!/^[!-~]{1,4096}$/.test(token)) process.exit(73);
const Command = (await import(pathToFileURL(path.join(bin, "dist/commands/webhooks/listen.js")))).default;
let ready = false;
function event(data) {
  const out = JSON.stringify(data);
  if (Buffer.byteLength(out, "utf8") < 65536) process.stdout.write(out + "\n");
}
class PrivateListener extends Command {
  log(s) {
    if (typeof s !== "string") return;
    if (s.startsWith("Listening for events...") || s === "Reconnected to relay") {
      ready = true;
      event({notice:"ready"});
    } else if (s.startsWith("Disconnected.") || s.startsWith("Reconnect failed:")) {
      ready = false;
      event({notice:"offline"});
    } else if (s.startsWith("Warning: Failed to update webhook target")) {
      ready = false;
      event({notice:"resubscribe"});
    } else if (ready && s.startsWith("{") && s.length <= 65536) {
      const data = JSON.parse(s);
      if (data.event_type === "message.received") event({received:data});
    }
  }
  logToStderr() {}
}
try {
  // In-memory oclif arguments, never OS process arguments or environment.
  await PrivateListener.run(["--json", "--events", "message.received", "--token", token], bin);
} catch {
  process.exitCode = 74;
}
