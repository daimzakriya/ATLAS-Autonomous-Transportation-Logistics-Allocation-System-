import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("driver lands in the mobile app and can open a job", async ({ page }) => {
  await signIn(page, "driver1@indus.roados.demo");
  await expect(page).toHaveURL(/\/driver/);
  await expect(page.getByText("My jobs")).toBeVisible();
  await expect(page.getByRole("button", { name: /Report breakdown/ })).toBeVisible();
});
