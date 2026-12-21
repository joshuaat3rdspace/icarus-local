// Pinned Linq 2.8.1 verifies the original signed WSS payload before its JSON
// output path. Only a digest of the subscription binding crosses the pipe.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { createHash } from "node:crypto";

const bin = path.resolve("node_modules/@linqapp/cli");
const hash = f => createHash("sha256").update(fs.readFileSync(path.join(bin, f))).digest("hex");
if (process.stdout.isTTY || process.stdin.isTTY ||
    JSON.parse(fs.readFileSync(path.join(bin, "package.json"))).version !== "2.8.1" ||
    hash("dist/commands/webhooks/listen.js") !== "a6f95759ea450158b4bb132224ca0efb33f6b0673b2fa80e60a441bc70777e97") process.exit(72);
let token;
try {
    token = fs.readFileSync(0, "utf8");
} catch {
    process.exit(73);
}
if (!/^[!-~]{1,4096}$/.test(token)) process.exit(73);
const owner = process.ppid;
if (owner <= 1 || (process.env.ICARUS_RELAY_PARENT && process.env.ICARUS_RELAY_PARENT !== String(owner))) process.exit(75);
const Command = (await import(pathToFileURL(path.join(bin, "dist/commands/webhooks/listen.js")))).default;
const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i;
const signed = /^https:\/\/webhook\.linqapp\.com\/relay\/[A-Za-z0-9_.=~%+-]{1,255}\?format=signed$/;
let stopping = false;
function detach() {
  if (stopping) return;
  stopping = true;
  // Give the pinned CLI a chance to unregister its own relay. If cleanup
  // stalls in a network outage the orphan must still exit.
  setTimeout(() => process.exit(75), 15000).unref();
  process.kill(process.pid, "SIGTERM");
}
// Some Node builds snapshot process.ppid. Signal 0 checks liveness without
// delivering a signal to the parent, even while a quiet socket has no traffic.
setInterval(() => {
  try { process.kill(owner, 0); }
  catch (error) { if (error.code === "ESRCH") detach(); }
}, 2000).unref();
process.stdout.on("error", detach);
function event(data) {
  if (stopping) return;
  const out = JSON.stringify(data);
  if (Buffer.byteLength(out, "utf8") < 65536) process.stdout.write(out + "\n");
}
class PrivateListener extends Command {
  bindRelay(url) {
    const id = this.webhookId;
    if (this.failed || !this.client || typeof id !== "string" || !uuid.test(id) ||
        typeof url !== "string" || !signed.test(url) ||
        typeof this.signingSecret !== "string" || !this.signingSecret.trim()) {
      this.rejectRelay();
      return;
    }
    this.attaching = true;
    event({binding:createHash("sha256").update(id + "\n" + url).digest("hex")});
  }
  rejectRelay() {
    this.ready = this.attaching = false;
    if (!this.failed) event({notice:"resubscribe"});
    this.failed = true;
  }
  async createWebhook(url, events) {
    if (!Array.isArray(events) || events.length !== 1 || events[0] !== "message.received" ||
        typeof url !== "string" || !signed.test(url)) return this.rejectRelay();
    await super.createWebhook(url, events);
    this.bindRelay(url);
  }
  async updateWebhookTarget(url) {
    this.ready = this.attaching = false;
    if (this.failed || typeof url !== "string" || !signed.test(url)) return this.rejectRelay();
    // The pinned SDK swallows update errors and reports them via log().
    await super.updateWebhookTarget(url);
    if (!this.failed) this.bindRelay(url);
  }
  setupMessageHandler(...args) {
    if (this.failed || !this.attaching || this.ws?.readyState !== 1) return this.rejectRelay();
    this.attaching = false;
    super.setupMessageHandler(...args);
    this.ready = true;
    event({notice:"ready"});
  }
  log(s) {
    if (typeof s !== "string") return;
    if (s.startsWith("Disconnected.") || s.startsWith("Reconnect failed:")) {
      this.ready = this.attaching = false;
      event({notice:"offline"});
    } else if (s.startsWith("Warning: Failed to update webhook target")) {
      this.rejectRelay();
    } else if (this.ready && s.startsWith("{") && s.length <= 65536) {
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
