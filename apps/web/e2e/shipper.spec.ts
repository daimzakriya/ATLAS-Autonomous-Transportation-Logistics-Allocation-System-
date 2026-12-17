import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("shipper creates a shipment and publishes it to the marketplace", async ({ page }) => {
  await signIn(page, "logistics@silver.roados.demo");
  await page.goto("/shipments/new");
  await page.getByLabel("Pickup address").fill("E2E dock 4, Kot Lakhpat");
  await page.getByLabel("Delivery address").fill("E2E warehouse, I-9");
  await page.locator("select").nth(0).selectOption("Lahore");
  await page.locator("select").nth(1).selectOption("Islamabad");
  await page.getByLabel("Weight (kg)").fill("6500");
  await page.getByLabel("Description").fill("E2E cartons of tiles");
  await page.getByRole("button", { name: /Create & request quotations/ }).click();
  await expect(page).toHaveURL(/\/shipments\/[0-9a-f-]+$/);
  await expect(page.getByText("Quotation pending").or(page.getByText("Requested")).first()).toBeVisible();
  await expect(page.getByText("Published to the freight marketplace")).toBeVisible();
});

test("public recipient tracking page hides confidential data", async ({ page, request }) => {
  const login = await request.post("/api/v1/auth/login", { data: { email: "logistics@blue.roados.demo", password: "RoadOS-Demo-2026!" } });
  const token = (await login.json()).access_token;
  const list = await request.get("/api/v1/shipments?status=IN_TRANSIT", { headers: { Authorization: `Bearer ${token}` } });
  const items = (await list.json()).items;
  test.skip(items.length === 0, "no in-transit shipment for this shipper");
  const trackingUrl: string = items[0].tracking_url;
  await page.goto(new URL(trackingUrl).pathname);
  await expect(page.getByText("RoadOS shipment tracking")).toBeVisible();
  await expect(page.locator("body")).not.toContainText("agreed_price");
});
