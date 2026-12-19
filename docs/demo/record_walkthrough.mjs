// Records the RoadOS product walkthrough as one clip per feature (1920x1080 JPEG frames via the Chrome DevTools
// screencast, encoded later with ffmpeg). A drawn cursor shows where the "user" points and clicks.
// Usage (repo root): node docs/demo/record_walkthrough.mjs <baseUrl> <outDir> [scene,...]
// The base URL must be the app's gateway (local stack, or a kubectl port-forward to the AWS deployment).
import { createRequire } from "node:module";
import { mkdirSync, writeFileSync, rmSync } from "node:fs";
import { resolve, join } from "node:path";

const require = createRequire(resolve("apps/web/package.json"));
const { chromium } = require("@playwright/test");

const BASE = process.argv[2] ?? "http://localhost:8080";
const OUT = resolve(process.argv[3] ?? "demo-out/clips");
const ONLY = process.argv[4] ? new Set(process.argv[4].split(",")) : null;
const PASSWORD = "RoadOS-Demo-2026!"; // seeded demo accounts (services/core/roados/seed.py)

const CURSOR = `
(() => {
  if (window.__demoCursor) return; window.__demoCursor = true;
  const add = () => {
    const c = document.createElement('div');
    c.id = '__cursor';
    c.style.cssText = 'position:fixed;left:0;top:0;width:26px;height:26px;margin:-4px 0 0 -4px;z-index:2147483647;pointer-events:none;transition:transform .06s linear';
    c.innerHTML = '<svg width="26" height="26" viewBox="0 0 26 26"><path d="M4 2 L4 21 L9 16 L13 24 L16 22.5 L12 15 L19 15 Z" fill="#fff" stroke="#111" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.documentElement.appendChild(c);
    const r = document.createElement('div');
    r.style.cssText = 'position:fixed;width:44px;height:44px;margin:-22px 0 0 -22px;border-radius:50%;border:3px solid #4f8cff;z-index:2147483646;pointer-events:none;opacity:0;transform:scale(.3);transition:transform .35s ease-out,opacity .35s ease-out';
    document.documentElement.appendChild(r);
    addEventListener('mousemove', e => { c.style.transform = 'translate(' + e.clientX + 'px,' + e.clientY + 'px)'; }, true);
    addEventListener('mousedown', e => { r.style.left = e.clientX + 'px'; r.style.top = e.clientY + 'px';
      r.style.transition = 'none'; r.style.opacity = '1'; r.style.transform = 'scale(.3)';
      requestAnimationFrame(() => { r.style.transition = 'transform .35s ease-out,opacity .45s ease-out'; r.style.opacity = '0'; r.style.transform = 'scale(1.2)'; }); }, true);
  };
  if (document.documentElement) add(); else addEventListener('DOMContentLoaded', add);
})();`;

let mouse = { x: 960, y: 540 };

async function glide(page, x, y, ms = 650) {
  const steps = Math.max(8, Math.round(ms / 16));
  const sx = mouse.x, sy = mouse.y;
  for (let i = 1; i <= steps; i++) {
    const t = i / steps, e = t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
    await page.mouse.move(sx + (x - sx) * e, sy + (y - sy) * e);
    await page.waitForTimeout(16);
  }
  mouse = { x, y };
}
async function point(page, locator, ms) {
  const el = locator.first();
  await el.scrollIntoViewIfNeeded({ timeout: 8000 });
  const b = await el.boundingBox();
  if (!b) throw new Error("no box");
  await glide(page, b.x + Math.min(b.width / 2, 120), b.y + b.height / 2, ms);
}
async function click(page, locator, ms) {
  await point(page, locator, ms);
  await page.waitForTimeout(180);
  await page.mouse.down(); await page.mouse.up();
}
async function type(page, locator, text) {
  await click(page, locator);
  await page.keyboard.type(text, { delay: 45 });
}
async function scroll(page, dy, ms = 1400) {
  const steps = Math.round(ms / 30);
  for (let i = 0; i < steps; i++) { await page.mouse.wheel(0, dy / steps); await page.waitForTimeout(30); }
}
const soft = async (label, fn) => { try { await fn(); } catch (e) { console.warn(`  (skipped: ${label}: ${String(e).split("\n")[0]})`); } };

async function record(context, name, fn, { mobile = false } = {}) {
  if (ONLY && !ONLY.has(name)) return;
  const dir = join(OUT, name);
  rmSync(dir, { recursive: true, force: true }); mkdirSync(dir, { recursive: true });
  const page = await context.newPage();
  await page.addInitScript(CURSOR);
  const cdp = await context.newCDPSession(page);
  const frames = [];
  let recording = false;
  cdp.on("Page.screencastFrame", async f => {
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
    if (!recording) return;
    const file = `f${String(frames.length).padStart(6, "0")}.jpg`;
    writeFileSync(join(dir, file), Buffer.from(f.data, "base64"));
    frames.push({ file, t: f.metadata.timestamp });
  });
  mouse = { x: mobile ? 200 : 960, y: mobile ? 400 : 540 };
  console.log(`> ${name}`);
  const start = Date.now();
  await fn(page, async () => {
    // Called by the scene once its first screen is ready: start capturing from here.
    await page.mouse.move(mouse.x, mouse.y);
    await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, everyNthFrame: 1,
      maxWidth: mobile ? 412 * 2 : 1920, maxHeight: mobile ? 915 * 2 : 1080 });
    recording = true;
  });
  await page.waitForTimeout(300);
  const stopT = Date.now() / 1000; // screencast timestamps are wall-clock seconds
  recording = false;
  await cdp.send("Page.stopScreencast").catch(() => {});
  // ffmpeg concat list: each frame lasts until the next one (the screencast only sends changed frames).
  const lines = [];
  frames.forEach((f, i) => {
    const next = frames[i + 1]?.t ?? Math.max(stopT, f.t + 0.1);
    lines.push(`file '${f.file}'`, `duration ${Math.max(0.001, next - f.t).toFixed(4)}`);
  });
  if (frames.length) lines.push(`file '${frames.at(-1).file}'`);
  writeFileSync(join(dir, "frames.txt"), lines.join("\n") + "\n");
  const secs = frames.length ? (Math.max(stopT, frames.at(-1).t) - frames[0].t).toFixed(1) : 0;
  console.log(`  ${frames.length} frames, ${secs}s (${((Date.now() - start) / 1000).toFixed(0)}s wall)`);
  await page.close();
}

async function signIn(page, email, go) {
  await page.goto(`${BASE}/login`);
  await page.getByLabel("E-mail").waitFor();
  if (go) await go();
  await type(page, page.getByLabel("E-mail"), email);
  await click(page, page.getByLabel("Password"), 300);
  await page.keyboard.type(PASSWORD, { delay: 25 });
  await click(page, page.getByRole("button", { name: "Sign in" }));
  await page.waitForURL(u => !u.pathname.startsWith("/login"), { timeout: 20000 });
}
async function login(page, email) { // not recorded
  await page.goto(`${BASE}/login`);
  await page.getByLabel("E-mail").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(u => !u.pathname.startsWith("/login"), { timeout: 20000 });
}
const settle = async page => {
  await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
  // The app shell shows "Loading your workspace…" until the session is restored: wait it out.
  // Pages show "Loading…" placeholders while their API calls run (≈0.6 s each to the AWS region): wait them out.
  await page.waitForFunction(() => !/Loading( your workspace)?(…|\.\.\.)/.test(document.body.innerText), null, { timeout: 30000 }).catch(() => {});
  await page.waitForTimeout(400);
};
const firstRow = page => page.locator("table tbody tr, [role=row]:not(:first-child), a[href*='/']").filter({ hasNotText: "Sign out" });

const browser = await chromium.launch();
const desk = { viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1, colorScheme: "light", locale: "en-GB" };

// ---------------------------------------------------------------- dispatcher (one signed-in context)
{
  const ctx = await browser.newContext(desk);
  if (ONLY && !ONLY.has("a_login_dashboard") && [...ONLY].some(s => /^[b-f]_/.test(s))) { const p0 = await ctx.newPage(); await login(p0, "owner@indus.roados.demo"); await p0.close(); }
  await record(ctx, "a_login_dashboard", async (page, go) => {
    await signIn(page, "owner@indus.roados.demo", go);
    await settle(page); await page.waitForTimeout(2500);
    await scroll(page, 500); await page.waitForTimeout(2000); await scroll(page, -500); await page.waitForTimeout(800);
  });
  await record(ctx, "b_control_tower", async (page, go) => {
    await page.goto(`${BASE}/control-tower`);
    await page.locator(".maplibregl-canvas").waitFor({ timeout: 20000 }); await settle(page); await page.waitForTimeout(2500);
    await go();
    await page.waitForTimeout(4000);
    // Open a moving truck from the list: its planned route, GPS trail and ETA appear.
    await soft("moving truck", async () => {
      const item = page.getByText(/^TRK-\d+$/).filter({ visible: true });
      const n = await item.count();
      let picked = item.first();
      for (let i = 0; i < Math.min(n, 8); i++) {
        const row = item.nth(i).locator("xpath=ancestor::*[self::li or self::button or self::a or self::div][1]");
        if (/In transit|On the way/i.test(await row.innerText().catch(() => ""))) { picked = item.nth(i); break; }
      }
      await click(page, picked); await page.waitForTimeout(6000);
    });
    await soft("marker", async () => { await point(page, page.locator(".maplibregl-marker").nth(2)); });
    await page.waitForTimeout(4000);
  });
  await record(ctx, "c_dispatch", async (page, go) => {
    await page.goto(`${BASE}/dispatch`); await settle(page); await page.waitForTimeout(2500);
    await go();
    await page.waitForTimeout(1500);
    await soft("pick shipment", async () => { await click(page, page.getByText(/^RS-2026-\d+$/).nth(1)); await settle(page); await page.waitForTimeout(3500); });
    await soft("why", async () => { await point(page, page.getByText(/selected because/).first()); await page.waitForTimeout(3000); });
    await soft("why not", async () => { await click(page, page.getByText(/not eligible — why\?/).first()); await page.waitForTimeout(3500); });
    await scroll(page, 400); await page.waitForTimeout(2500);
  });
  await record(ctx, "d_shipments", async (page, go) => {
    await page.goto(`${BASE}/shipments`); await settle(page); await page.waitForTimeout(2000);
    await go();
    await page.waitForTimeout(1500);
    await soft("filter", async () => { await point(page, page.locator("table tbody tr").nth(2)); await page.waitForTimeout(800); });
    await click(page, page.locator("table tbody tr").filter({ hasText: /IN_TRANSIT|In transit|On the way/i }).first()
      .or(page.locator("table tbody tr").first()));
    await settle(page); await page.waitForTimeout(3500);
    await scroll(page, 700, 2200); await page.waitForTimeout(2500); await scroll(page, 700, 2200); await page.waitForTimeout(2500);
  });
  await record(ctx, "e_trip", async (page, go) => {
    await page.goto(`${BASE}/trips`); await settle(page); await page.waitForTimeout(2000);
    await go();
    await page.waitForTimeout(1200);
    await click(page, page.locator("table tbody tr").filter({ hasText: /IN_PROGRESS|In progress/i }).first()
      .or(page.locator("table tbody tr").first()));
    await settle(page); await page.waitForTimeout(5000);
    await scroll(page, 600, 2000); await page.waitForTimeout(3000);
  });
  await record(ctx, "f_marketplace", async (page, go) => {
    await page.goto(`${BASE}/marketplace`); await settle(page); await page.waitForTimeout(2000);
    await go();
    await page.waitForTimeout(1500);
    await soft("request", async () => { await click(page, page.locator("table tbody tr, a[href*='/marketplace/']").first()); await settle(page); await page.waitForTimeout(3500); });
    await scroll(page, 500); await page.waitForTimeout(2000);
  });
  await ctx.close();
}

// ---------------------------------------------------------------- fleet manager
{
  const ctx = await browser.newContext(desk);
  const p0 = await ctx.newPage(); await login(p0, "fleet@indus.roados.demo"); await p0.close();
  await record(ctx, "g_fleet", async (page, go) => {
    await page.goto(`${BASE}/fleet`); await settle(page); await page.waitForTimeout(2000);
    await go();
    await page.waitForTimeout(1500);
    await click(page, page.locator("table tbody tr").first()); await settle(page); await page.waitForTimeout(3500);
    await scroll(page, 600, 2000); await page.waitForTimeout(2500);
  });
  await record(ctx, "h_maintenance", async (page, go) => {
    await page.goto(`${BASE}/maintenance`); await settle(page); await page.waitForTimeout(2000);
    await go();
    await page.waitForTimeout(1500);
    await soft("alerts tab", async () => { await click(page, page.getByText(/^Alerts/).first()); await settle(page); await page.waitForTimeout(3500); });
    await soft("schedules tab", async () => { await click(page, page.getByText(/^Schedules/).first()); await settle(page); await page.waitForTimeout(3000); });
    await scroll(page, 400, 1500); await page.waitForTimeout(1500);
  });
  await record(ctx, "i_incidents", async (page, go) => {
    await page.goto(`${BASE}/incidents`); await settle(page); await page.waitForTimeout(2000);
    await go();
    await page.waitForTimeout(1500);
    await click(page, page.locator("table tbody tr").first()); await settle(page); await page.waitForTimeout(4000);
    await scroll(page, 600, 2000); await page.waitForTimeout(3000);
  });
  await ctx.close();
}

// ---------------------------------------------------------------- finance
{
  const ctx = await browser.newContext(desk);
  const p0 = await ctx.newPage(); await login(p0, "finance@indus.roados.demo"); await p0.close();
  await record(ctx, "j_finance", async (page, go) => {
    await page.goto(`${BASE}/finance`); await settle(page); await page.waitForTimeout(2000);
    await go();
    await page.waitForTimeout(2000);
    await soft("invoice", async () => { await click(page, page.locator("table tbody tr").first()); await settle(page); await page.waitForTimeout(3500); });
    await scroll(page, 500); await page.waitForTimeout(2500);
  });
  await ctx.close();
}

// ---------------------------------------------------------------- platform admin
{
  const ctx = await browser.newContext(desk);
  const p0 = await ctx.newPage(); await login(p0, "admin@roados.demo"); await p0.close();
  await record(ctx, "k_admin", async (page, go) => {
    await page.goto(`${BASE}/admin/health`); await settle(page); await page.waitForTimeout(2000);
    await go();
    await page.waitForTimeout(3500); await scroll(page, 500); await page.waitForTimeout(2000);
    await page.goto(`${BASE}/admin/audit`); await settle(page); await page.waitForTimeout(3500);
  });
  await ctx.close();
}

// ---------------------------------------------------------------- driver PWA (phone)
{
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2, isMobile: true, hasTouch: false,
    locale: "en-GB", geolocation: { latitude: 31.5204, longitude: 74.3587 }, permissions: ["geolocation"] });
  await record(ctx, "l_driver", async (page, go) => {
    await signIn(page, "driver1@indus.roados.demo", go);
    await settle(page); await page.waitForTimeout(2500);
    await soft("job", async () => { await click(page, page.locator("a[href*='/driver/jobs/']").first()); await settle(page); await page.waitForTimeout(3500); });
    await scroll(page, 500); await page.waitForTimeout(2000);
    await page.goto(`${BASE}/driver/report`); await settle(page); await page.waitForTimeout(3500);
  }, { mobile: true });
  await ctx.close();
}

// ---------------------------------------------------------------- public tracking (no login)
{
  const ctx = await browser.newContext(desk);
  const token = process.env.TRACK_TOKEN;
  if (token) await record(ctx, "m_public_tracking", async (page, go) => {
    await page.goto(`${BASE}/track/${token}`); await settle(page); await page.waitForTimeout(2500);
    await go();
    await page.waitForTimeout(4000); await scroll(page, 500); await page.waitForTimeout(3000);
  });
  await ctx.close();
}

// ---------------------------------------------------------------- Grafana (anonymous viewer, via port-forward)
if (process.env.GRAFANA_URL) {
  const G = process.env.GRAFANA_URL;
  const ctx = await browser.newContext({ ...desk, colorScheme: "dark" });
  for (const [name, uid] of [["n_grafana_overview", "roados-platform-overview"], ["o_grafana_gps", "roados-gps-ingestion"],
    ["p_grafana_k8s", "roados-kubernetes"]]) {
    await record(ctx, name, async (page, go) => {
      await page.goto(`${G}/d/${uid}?orgId=1&from=${process.env.GRAFANA_FROM ?? "now-30m"}&to=now&refresh=10s&kiosk`);
      await settle(page); await page.waitForTimeout(5000);
      await go();
      await page.waitForTimeout(6000);
      await scroll(page, 500, 1800); await page.waitForTimeout(4000);
    });
  }
  await ctx.close();
}

await browser.close();
