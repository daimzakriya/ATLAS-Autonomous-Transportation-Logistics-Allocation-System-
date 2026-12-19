// Full-page-height screenshots of every ATLAS screen for the README and the project report.
// Usage (repo root): node docs/demo/screenshots.mjs <baseUrl> <outDir>
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";

const require = createRequire(resolve("apps/web/package.json"));
const { chromium } = require("@playwright/test");
const BASE = process.argv[2] ?? "http://localhost:8080";
const OUT = resolve(process.argv[3] ?? "docs/images/screens");
const PASSWORD = "RoadOS-Demo-2026!"; // seeded demo accounts (services/core/roados/seed.py)
mkdirSync(OUT, { recursive: true });

const settle = async page => {
  await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
  await page.waitForFunction(() => !/Loading( your workspace)?(…|\.\.\.)/.test(document.body.innerText), null, { timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(1200);
};
async function login(ctx, email) {
  const p = await ctx.newPage();
  await p.goto(`${BASE}/login`);
  await p.getByLabel("E-mail").fill(email);
  await p.getByLabel("Password").fill(PASSWORD);
  await p.getByRole("button", { name: "Sign in" }).click();
  await p.waitForURL(u => !u.pathname.startsWith("/login"), { timeout: 20000 });
  return p;
}
async function shot(page, name, path, open) {
  try {
    if (path) await page.goto(`${BASE}${path}`);
    await settle(page);
    if (open) { await page.locator(open).first().click({ timeout: 5000 }); await settle(page); }
    await page.screenshot({ path: `${OUT}/${name}.jpg`, quality: 85, type: "jpeg" });
    console.log("ok", name);
  } catch (e) { console.warn("skip", name, String(e).split("\n")[0]); }
}

const browser = await chromium.launch();
const desk = { viewport: { width: 1600, height: 950 }, deviceScaleFactor: 1, locale: "en-GB" };
const ONLY = process.argv[4] ? new Set(process.argv[4].split(",")) : null;
const plan = [
  ["owner@indus.roados.demo", [["dashboard", "/"], ["shipments", "/shipments"], ["shipment-detail", "/shipments", "table tbody tr"],
    ["marketplace", "/marketplace"], ["customers", "/customers"], ["settings", "/settings"]]],
  ["dispatcher@indus.roados.demo", [["control-tower", "/control-tower"], ["control-tower-truck", "/control-tower", "text=/^TRK-\\d+$/"],
    ["dispatch", "/dispatch"], ["trips", "/trips"], ["trip-detail", "/trips", "table tbody tr"]]],
  ["fleet@indus.roados.demo", [["fleet", "/fleet"], ["vehicle-detail", "/fleet", "table tbody tr"], ["drivers", "/drivers"],
    ["maintenance", "/maintenance"], ["incidents", "/incidents"], ["roadside-incident", "/incidents", "table tbody tr"]]],
  ["finance@indus.roados.demo", [["finance", "/finance"], ["invoice", "/finance", "table tbody tr"]]],
  ["admin@roados.demo", [["admin-health", "/admin/health"], ["admin-audit", "/admin/audit"], ["admin-organizations", "/admin/organizations"],
    ["admin-providers", "/admin/providers"]]],
];
for (const [email, pages] of plan) {
  const ctx = await browser.newContext(desk);
  const page = await login(ctx, email);
  for (const [name, path, open] of pages) if (!ONLY || ONLY.has(name)) await shot(page, name, path, open);
  await ctx.close();
}
{ // login page and driver app (phone)
  const ctx = await browser.newContext(desk);
  const p = await ctx.newPage(); await shot(p, "login", "/login"); await ctx.close();
  const m = await browser.newContext({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2, isMobile: true, locale: "en-GB" });
  const d = await login(m, "driver1@indus.roados.demo");
  await shot(d, "driver-app", "/driver");
  await shot(d, "driver-job", "/driver", "a[href*='/driver/jobs/']");
  await shot(d, "driver-report", "/driver/report");
  await m.close();
}
await browser.close();
