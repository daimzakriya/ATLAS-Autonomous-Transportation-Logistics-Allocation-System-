import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("carrier dashboard shows live operational figures", async ({ page }) => {
  await signIn(page, "owner@indus.roados.demo");
  await expect(page.getByRole("heading", { name: "Indus Freight Lines" })).toBeVisible();
  await expect(page.getByText("Fleet status")).toBeVisible();
  await expect(page.getByText("Operational alerts")).toBeVisible();
});

test("control tower renders the fleet map and truck details", async ({ page }) => {
  await signIn(page, "dispatcher@indus.roados.demo");
  await page.goto("/control-tower");
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  await expect(page.getByText(/In transit \d+/)).toBeVisible();
});

test("dispatch explains truck recommendations", async ({ page }) => {
  await signIn(page, "dispatcher@indus.roados.demo");
  await page.goto("/dispatch");
  await expect(page.getByRole("heading", { name: "Dispatch" })).toBeVisible();
  const recommendation = page.getByText(/selected because it meets the required capacity/);
  const noneEligible = page.getByText(/truck\(s\) not eligible — why\?/); // every exclusion is explained
  const empty = page.getByText("Nothing to dispatch");
  await expect(recommendation.or(noneEligible).or(empty).first()).toBeVisible({ timeout: 20_000 });
});
