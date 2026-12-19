// Replays real command output (captured beforehand into a JSON file) as a typed terminal session and records it.
// JSON: [{"title": "...", "steps": [{"cmd": "kubectl get pods -n roados", "out": "<captured stdout>"}, ...]}, ...]
// Usage (repo root): node docs/demo/record_terminal.mjs <sessions.json> <outDir>
import { createRequire } from "node:module";
import { mkdirSync, writeFileSync, rmSync, readFileSync } from "node:fs";
import { resolve, join } from "node:path";

const require = createRequire(resolve("apps/web/package.json"));
const { chromium } = require("@playwright/test");

const sessions = JSON.parse(readFileSync(process.argv[2], "utf-8"));
const OUT = resolve(process.argv[3] ?? "demo-out/clips");

const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
  html,body{margin:0;width:1920px;height:1080px;background:#0b1220;font-family:"Segoe UI",system-ui,sans-serif}
  .win{position:absolute;left:80px;top:70px;right:80px;bottom:70px;background:#0d1117;border:1px solid #2a3a5c;border-radius:16px;
    box-shadow:0 30px 80px rgba(0,0,0,.5);overflow:hidden}
  .bar{height:52px;background:#161b22;display:flex;align-items:center;gap:10px;padding:0 20px;border-bottom:1px solid #2a3a5c}
  .dot{width:15px;height:15px;border-radius:50%}
  .ttl{color:#93a4c7;font-size:20px;margin-left:16px}
  pre{margin:0;padding:22px 28px;color:#d6deeb;font:21px/1.42 "Cascadia Mono","Consolas",monospace;white-space:pre;height:calc(100% - 52px);
    box-sizing:border-box;overflow:hidden}
  .p{color:#22c3a6}.c{color:#ffffff}.o{color:#c3cee3}.cur{background:#d6deeb;color:#0d1117}
</style></head><body><div class="win"><div class="bar"><span class="dot" style="background:#ff5f57"></span>
<span class="dot" style="background:#febc2e"></span><span class="dot" style="background:#28c840"></span><span class="ttl" id="t"></span></div>
<pre id="s"></pre></div></body></html>`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
const cdp = await page.context().newCDPSession(page);
let frames = [], recording = false, dir = "";
cdp.on("Page.screencastFrame", f => {
  cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  if (!recording) return;
  const file = `f${String(frames.length).padStart(6, "0")}.jpg`;
  writeFileSync(join(dir, file), Buffer.from(f.data, "base64"));
  frames.push({ file, t: f.metadata.timestamp });
});

for (const s of sessions) {
  dir = join(OUT, s.name); rmSync(dir, { recursive: true, force: true }); mkdirSync(dir, { recursive: true });
  frames = [];
  await page.setContent(html);
  await page.evaluate(t => { document.getElementById("t").textContent = t; }, s.title);
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: 1920, maxHeight: 1080 });
  recording = true;
  await page.waitForTimeout(600);
  for (const step of s.steps) {
    await page.evaluate(async ({ cmd, out }) => {
      const pre = document.getElementById("s");
      const esc = x => x.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
      const sleep = ms => new Promise(r => setTimeout(r, ms));
      const base = pre.innerHTML;
      for (let i = 1; i <= cmd.length; i++) {
        pre.innerHTML = base + `<span class="p">$ </span><span class="c">${esc(cmd.slice(0, i))}</span><span class="cur"> </span>`;
        await sleep(cmd[i - 1] === " " ? 55 : 32);
      }
      await sleep(450);
      pre.innerHTML = base + `<span class="p">$ </span><span class="c">${esc(cmd)}</span>\n`;
      const lines = out.replace(/\s+$/, "").split("\n");
      for (const line of lines) { pre.innerHTML += `<span class="o">${esc(line)}</span>\n`; await sleep(45); }
      pre.innerHTML += "\n";
      // Keep the newest lines in view, like a real terminal.
      const max = 36, all = pre.innerHTML.split("\n");
      if (all.length > max) pre.innerHTML = all.slice(all.length - max).join("\n");
    }, step);
    await page.waitForTimeout(step.hold ?? 2600);
  }
  await page.waitForTimeout(800);
  const stopT = Date.now() / 1000;
  recording = false;
  await cdp.send("Page.stopScreencast");
  const lines = [];
  frames.forEach((f, i) => lines.push(`file '${f.file}'`, `duration ${Math.max(0.001, (frames[i + 1]?.t ?? Math.max(stopT, f.t + 0.1)) - f.t).toFixed(4)}`));
  if (frames.length) lines.push(`file '${frames.at(-1).file}'`);
  writeFileSync(join(dir, "frames.txt"), lines.join("\n") + "\n");
  console.log(`${s.name}: ${frames.length} frames`);
}
await browser.close();
