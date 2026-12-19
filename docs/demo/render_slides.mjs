// Renders docs/demo/slides.html scenes (with build steps) to 1920x1080 PNGs for the demo video.
// Usage (from repo root): node docs/demo/render_slides.mjs <outDir>
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const require = createRequire(resolve("apps/web/package.json"));
const { chromium } = require("@playwright/test");

const out = resolve(process.argv[2] ?? "demo-out/slides");
mkdirSync(out, { recursive: true });
const page0 = pathToFileURL(resolve("docs/demo/slides.html")).href;

// [file name, query]
const shots = [
  ["01_title", "s=title"],
  ["02_sec1", "s=section&n=Part 1&t=Architecture %26 design&d=How RoadOS is structured and why"],
  ...[1, 2, 3, 4].map(k => [`03_overview_${k}`, `s=overview&k=${k}`]),
  ...[1, 2, 3, 4, 5].map(k => [`04_system_${k}`, `s=system&k=${k}`]),
  ...[1, 3, 5].map(k => [`05_modules_${k}`, `s=modules&k=${k}`]),
  ...[1, 2, 3, 4, 5].map(k => [`06_lifecycle_${k}`, `s=lifecycle&k=${k}`]),
  ...[1, 2, 3, 4, 5].map(k => [`07_events_${k}`, `s=events&k=${k}`]),
  ...[1, 3, 5, 6, 7].map(k => [`08_gps_${k}`, `s=gps&k=${k}`]),
  ["09_sec2", "s=section&n=Part 2&t=Product walkthrough&d=Recorded live from the AWS deployment"],
  ["10_sec3", "s=section&n=Part 3&t=Live on AWS&d=The real infrastructure behind the demo"],
  ...[1, 2, 3, 4, 5].map(k => [`11_aws_${k}`, `s=aws&k=${k}`]),
  ...[1, 2, 3].map(k => [`12_cicd_${k}`, `s=cicd&k=${k}`]),
  ["13_sec4", "s=section&n=Part 4&t=Engineering quality&d=How we know it works"],
  ...[1, 3].map(k => [`14_quality_${k}`, `s=quality&k=${k}`]),
  ["15_closing", "s=closing"],
  ["phone_bg", "s=phone"],
  ["16_loadsetup_1", "s=loadsetup&k=1"], ["16_loadsetup_2", "s=loadsetup&k=2"],
  ["17_loadresults_1", "s=loadresults&k=1"], ["17_loadresults_2", "s=loadresults&k=2"],
];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
for (const [name, query] of shots) {
  await page.goto(`${page0}?${query}`);
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${out}/${name}.png` });
}
await browser.close();
console.log(`${shots.length} slides -> ${out}`);
