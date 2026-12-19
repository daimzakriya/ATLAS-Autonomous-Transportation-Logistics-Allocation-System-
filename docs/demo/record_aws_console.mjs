// Records AWS Console pages for the demo. Opens a visible browser window; the person signs in to the AWS Console
// themselves (this script never types credentials), then it visits each service page and records it.
// The browser profile lives in <outDir>/profile so a re-run stays signed in.
// Usage (repo root): node docs/demo/record_aws_console.mjs <outDir> <region> <cluster> <bucket> [scene,...]
import { createRequire } from "node:module";
import { mkdirSync, writeFileSync, rmSync } from "node:fs";
import { resolve, join } from "node:path";

const require = createRequire(resolve("apps/web/package.json"));
const { chromium } = require("@playwright/test");

const [OUTARG, REGION = "ap-southeast-2", CLUSTER = "roados-staging", BUCKET = "", ONLYARG] = process.argv.slice(2);
const OUT = resolve(OUTARG ?? "demo-out/clips");
const ONLY = ONLYARG ? new Set(ONLYARG.split(",")) : null;
const C = `https://${REGION}.console.aws.amazon.com`;
const q = `region=${REGION}`;

const scenes = [
  ["aws_01_eks", [`${C}/eks/clusters/${CLUSTER}?${q}`, `${C}/eks/clusters/${CLUSTER}?${q}&selectedTab=cluster-compute-tab`,
    `${C}/eks/clusters/${CLUSTER}?${q}&selectedTab=cluster-resources-tab`]],
  ["aws_02_ec2", [`${C}/ec2/home?${q}#Instances:instanceState=running`]],
  ["aws_03_alb", [`${C}/ec2/home?${q}#LoadBalancers:`]],
  ["aws_04_rds", [`${C}/rds/home?${q}#database:id=${CLUSTER};is-cluster=false`]],
  ["aws_05_redis", [`${C}/elasticache/home?${q}#/redis`]],
  ["aws_06_ecr", [`${C}/ecr/private-registry/repositories?${q}`]],
  ["aws_07_s3", [`https://${REGION}.console.aws.amazon.com/s3/buckets/${BUCKET}?${q}&tab=objects`]],
  ["aws_08_secrets", [`${C}/secretsmanager/listsecrets?${q}`]],
  ["aws_09_vpc", [`${C}/vpcconsole/home?${q}#vpcs:`, `${C}/vpcconsole/home?${q}#subnets:`]],
  ["aws_10_iam", [`https://us-east-1.console.aws.amazon.com/iam/home#/roles?search=${CLUSTER}`]],
  ["aws_11_logs", [`${C}/cloudwatch/home?${q}#logsV2:log-groups`]],
];

const ctx = await chromium.launchPersistentContext(join(OUT, "..", "aws-profile"), {
  channel: process.env.CONSOLE_BROWSER ?? "msedge", // installed, signed browser: Windows Application Control blocks bundled builds
  headless: false, viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1, locale: "en-US",
  args: ["--window-size=1280,800"],
});
let page = ctx.pages()[0] ?? await ctx.newPage();
await page.goto(`${C}/console/home?${q}`, { waitUntil: "commit", timeout: 60_000 }).catch(() => {}); // sign-in redirects; never "loads"
console.log("Waiting for AWS Console sign-in in the browser window (up to 30 minutes)...");
// Signed in = the Console's own navigation bar is on screen on a console.aws.amazon.com page (a URL check alone is
// fooled by the redirect to the sign-in page).
for (let t = Date.now(); ; await new Promise(r => setTimeout(r, 2000))) {
  if (page.isClosed()) { // the tab was closed: open a fresh one on the sign-in page
    page = ctx.pages().find(x => !x.isClosed()) ?? await ctx.newPage();
    if (!/aws/.test(page.url())) await page.goto(`${C}/console/home?${q}`, { waitUntil: "commit", timeout: 60_000 }).catch(() => {});
  }
  if (Date.now() - t > 30 * 60_000) throw new Error("not signed in after 30 minutes");
  const url = page.url();
  const nav = await page.evaluate(() => !!document.querySelector("[id^='awsc'], [data-testid^='awsc']")
    || /Console Home/i.test(document.title)).catch(() => false);
  if (/console\.aws\.amazon\.com/.test(url) && !/signin|oauth|login/.test(url) && nav) break;
}
await page.waitForTimeout(4000);
console.log("Signed in. Recording.");

const cdp = await ctx.newCDPSession(page);
let frames = [], recording = false, dir = "";
cdp.on("Page.screencastFrame", f => {
  cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  if (!recording) return;
  const file = `f${String(frames.length).padStart(6, "0")}.jpg`;
  writeFileSync(join(dir, file), Buffer.from(f.data, "base64"));
  frames.push({ file, t: f.metadata.timestamp });
});

for (const [name, urls] of scenes) {
  if (ONLY && !ONLY.has(name)) continue;
  dir = join(OUT, name); rmSync(dir, { recursive: true, force: true }); mkdirSync(dir, { recursive: true });
  frames = [];
  console.log(`> ${name}`);
  for (const [i, url] of urls.entries()) {
    await page.goto(url, { waitUntil: "commit", timeout: 60_000 }).catch(e => console.warn("  slow:", url));
    await page.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => {});
    await page.waitForTimeout(3500); // console tables load after the page
    if (i === 0) {
      await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: 1920, maxHeight: 1080 });
      recording = true;
    }
    await page.waitForTimeout(4500);
    for (let k = 0; k < 20; k++) { await page.mouse.wheel(0, 25); await page.waitForTimeout(30); }
    await page.waitForTimeout(2500);
  }
  const stopT = Date.now() / 1000;
  recording = false;
  await cdp.send("Page.stopScreencast").catch(() => {});
  const lines = [];
  frames.forEach((f, i) => lines.push(`file '${f.file}'`, `duration ${Math.max(0.001, (frames[i + 1]?.t ?? Math.max(stopT, f.t + 0.1)) - f.t).toFixed(4)}`));
  if (frames.length) lines.push(`file '${frames.at(-1).file}'`);
  writeFileSync(join(dir, "frames.txt"), lines.join("\n") + "\n");
  console.log(`  ${frames.length} frames`);
}
await ctx.close();
