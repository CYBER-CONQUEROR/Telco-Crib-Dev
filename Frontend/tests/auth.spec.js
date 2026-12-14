import { fileURLToPath } from "node:url";
import { test, expect } from "@playwright/test";

const username = "admin@telcocrib.test";
const password = "Admin@123";

test("keeps backend files private on the Vite dev server", async ({
  request,
}) => {
  const backendFile = fileURLToPath(
    new URL("../../backend/app/main.py", import.meta.url),
  ).replaceAll("\\", "/");
  const response = await request.get(`/@fs/${backendFile}`);
  expect(response.status()).toBe(403);
});

test("loops the background, supports pausing, and respects reduced motion", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/login");
  const artwork = page.locator(".brand-art");
  await expect
    .poll(() => artwork.evaluate((image) => image.naturalWidth))
    .toBeGreaterThan(0);
  await expect(artwork).toHaveCSS("animation-name", "artwork-drift");
  await expect(artwork).toHaveCSS("animation-iteration-count", "infinite");
  await page
    .getByRole("button", { name: "Pause background animation" })
    .click();
  await expect(artwork).toHaveCSS("animation-play-state", "paused");
  await page
    .getByRole("button", { name: "Resume background animation" })
    .click();
  await expect(artwork).toHaveCSS("animation-play-state", "running");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(artwork).toHaveCSS("animation-name", "none");
  await expect(
    page.getByRole("button", { name: "Pause background animation" }),
  ).toBeHidden();
});

test("protects the overview, restores a signed-in session, and logs out", async ({
  page,
}) => {
  await page.goto("/financial-overview");
  await expect(page).toHaveURL("/login");
  await expect(page.getByLabel("Email")).toBeEmpty();
  await expect(page.getByLabel("Password", { exact: true })).toBeEmpty();
  await page.getByLabel("Email").fill(username);
  const passwordField = page.getByLabel("Password", { exact: true });
  await passwordField.fill(password);
  await passwordField.press("Enter");
  await expect(
    page.getByRole("button", { name: "Signing in…" }),
  ).toBeDisabled();
  await expect(page).toHaveURL("/financial-overview");
  await expect(
    page.getByRole("heading", { name: "Financial Overview" }),
  ).toBeVisible();
  await expect(page.getByText(username)).toBeVisible();
  await page.reload();
  await expect(page.getByText(username)).toBeVisible();
  await page.goto("/login");
  await expect(page).toHaveURL("/financial-overview");
  await page.getByRole("button", { name: "Logout" }).click();
  await expect(page).toHaveURL("/login");
  await page.goto("/financial-overview");
  await expect(page).toHaveURL("/login");
});

test("validates blank fields, toggles visibility, and handles invalid credentials", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page).toHaveURL("/login");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Enter your email.")).toBeVisible();
  await expect(page.getByText("Enter your password.")).toBeVisible();
  await expect(page.getByLabel("Email")).toBeFocused();
  await page.getByLabel("Email").fill(username);
  const passwordField = page.getByLabel("Password", { exact: true });
  await passwordField.fill("invalid");
  await page.getByRole("button", { name: "Show password" }).click();
  await expect(passwordField).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: "Hide password" }).click();
  await expect(passwordField).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL("/login-error");
  await expect(page.getByRole("alert")).toHaveText(
    "Invalid email or password.",
  );
  await page.getByRole("button", { name: "Try Again" }).click();
  await expect(page).toHaveURL("/login");
  await page.goto("/unknown");
  await expect(page).toHaveURL("/login");
});

for (const viewport of [
  { width: 1536, height: 690 },
  { width: 1440, height: 1024 },
  { width: 1366, height: 640 },
  { width: 820, height: 1180 },
  { width: 390, height: 844 },
  { width: 360, height: 568 },
]) {
  test(`login fits at ${viewport.width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Sign in" }),
    ).toBeInViewport();
    const layout = await page.evaluate(() => ({
      width: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth,
      height: document.documentElement.clientHeight,
      scrollHeight: document.documentElement.scrollHeight,
    }));
    expect(layout.scrollWidth).toBe(layout.width);
    expect(layout.scrollHeight).toBe(layout.height);
    const backdrop = await page.locator(".auth-backdrop").boundingBox();
    expect(backdrop.width).toBe(viewport.width);
    expect(backdrop.height).toBeGreaterThanOrEqual(viewport.height);
    if (process.env.TELCOCRIB_CAPTURE === "1") {
      await page.screenshot({ path: testInfo.outputPath("login.png") });
    }
  });
}
