import { test, expect } from "@playwright/test";

const publicRoutes: [string, string][] = [
  ["/", "Name one anime you love."],
  ["/quiz", "Anime Quiz"],
  ["/browse", "Browse Anime"],
  ["/login", "Sign in"],
  ["/register", "Create an account"],
  ["/anime/1", "Cowboy Bebop"],
  ["/similar/1", "Anime like Cowboy Bebop"],
  ["/nope", "Page not found"],
];

for (const [path, heading] of publicRoutes) {
  test(`${path} renders without errors`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on(
      "response",
      (r) => r.status() >= 400 && errors.push(`${r.status()} ${r.url()}`)
    );
    await page.goto(path);
    await expect(page.locator("h1").first()).toHaveText(heading);
    expect(errors).toEqual([]);
  });
}

for (const path of [
  "/new",
  "/ask",
  "/for-you",
  "/list",
  "/import",
  "/settings",
]) {
  test(`${path} requires sign in`, async ({ page }) => {
    await page.goto(path);
    await expect(page.locator("h1").first()).toHaveText("Sign in");
  });
}

test("browse card opens detail page", async ({ page }) => {
  await page.goto("/browse");
  const cards = page.locator('a[href^="/anime/"]');
  await expect(cards.first()).toBeVisible();
  await cards.first().click();
  await expect(page).toHaveURL(/\/anime\//);
});

test("register lands on browse", async ({ page }) => {
  await page.goto("/register");
  await page
    .locator("input[type=email],input[name=email]")
    .first()
    .fill(`pw${Date.now()}@example.com`);
  const pw = page.locator("input[type=password]");
  for (let i = 0; i < (await pw.count()); i++)
    await pw.nth(i).fill("Passw0rd!234");
  await page.locator("button[type=submit]").click();
  await expect(page).toHaveURL(/\/browse/);
});

test("no horizontal scroll on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 700 });
  await page.goto("/");
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
  ).toBe(false);
});
