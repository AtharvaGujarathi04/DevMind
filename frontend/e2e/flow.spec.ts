import { expect, test } from "@playwright/test";

// Full product flow against the QA backend (real DevMind code paths; GitHub simulated from local files, no LLM → extractive mode).
test("signup → connect → explore → chat with citation → investigate issue → settings", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;
  const consoleErrors: string[] = [];
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });

  // --- auth: client-side validation, then real signup
  await page.goto("/signup");
  await page.getByRole("button", { name: /create account/i }).click();
  await expect(page.getByText("Enter a valid email address.")).toBeVisible();
  await page.getByLabel(/name/i).fill("E2E Tester");
  await page.getByLabel(/email/i).fill(email);
  await page.getByLabel(/password/i).fill("correct-horse-battery");
  await page.getByRole("button", { name: /create account/i }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();

  // --- connect a repository (invalid input first)
  await page.goto("/repositories");
  await page.getByLabel("GitHub repository URL").fill("not a url");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByText(/Enter a public GitHub repository URL/)).toBeVisible();
  await page.getByLabel("GitHub repository URL").fill("https://github.com/acme/shopdemo");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page).toHaveURL(/\/repositories\/[0-9a-f-]{36}$/);
  await expect(page.getByText(/files · \d+ symbols/)).toBeVisible({ timeout: 60_000 });

  // --- explorer: open a file, Monaco renders it, symbols listed
  const repoUrl = page.url();
  await page.getByRole("button", { name: "auth.py" }).or(page.getByRole("button", { name: "server" })).first().click();
  await page.getByRole("button", { name: "auth.py" }).click();
  await expect(page.getByTestId("code-viewer").locator(".monaco-editor")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("code-viewer").locator(".view-lines")).toContainText("hash_password");
  await expect(page.getByRole("button", { name: /hash_password/ }).first()).toBeVisible();

  // --- chat: streamed answer with validated citations
  await page.getByRole("link", { name: "Chat" }).click();
  await page.getByLabel("Your question").fill("How are JWT tokens created and when do they expire?");
  await page.getByRole("button", { name: "Send message" }).click();
  const answer = page.getByTestId("assistant-message").first();
  await expect(answer.getByRole("button", { name: /^Source S\d/ }).first()).toBeVisible({ timeout: 60_000 });
  await expect(answer.getByText(/Evidence:/)).toBeVisible();
  await answer.getByRole("button", { name: /^Source S1/ }).first().click();
  await expect(page.getByLabel("Source viewer").getByText(/lines \d+–\d+/)).toBeVisible();

  // --- issue investigation
  await page.goto(`${repoUrl}/issues`);
  await expect(page.getByText("Token expiry is wrong after login")).toBeVisible();
  await page.getByRole("button", { name: "Investigate" }).nth(1).click();
  await expect(page).toHaveURL(/\/issues\/[0-9a-f-]{36}$/);
  await expect(page.getByText(/Overall confidence/)).toBeVisible({ timeout: 90_000 });
  await page.getByRole("tab", { name: /Patches/ }).click();
  await expect(page.getByText(/never applies or runs generated code/)).toBeVisible();
  await page.getByRole("tab", { name: /Limitations/ }).click();
  await expect(page.getByText(/Treat this report as a starting point/)).toBeVisible();

  // --- settings
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await expect(page.getByText("LLM provider")).toBeVisible();

  // --- sign out
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: /sign out/i }).click();
  await expect(page).toHaveURL(/\/login/);
  expect(consoleErrors.filter((e) => !/favicon|Failed to load resource/.test(e))).toEqual([]);
});

test("unauthenticated users are redirected away from protected pages", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login/);
});

test("on narrow screens a citation opens the source in a dialog", async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 800 });
  await page.goto("/signup");
  await page.getByLabel(/name/i).fill("Narrow User");
  await page.getByLabel(/email/i).fill(`narrow-${Date.now()}@example.com`);
  await page.getByLabel(/password/i).fill("correct-horse-battery");
  await page.getByRole("button", { name: /create account/i }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  await page.goto("/repositories");
  await page.getByLabel("GitHub repository URL").fill("acme/shopdemo");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByText(/files · \d+ symbols/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Chat" }).click();
  await page.getByLabel("Your question").fill("How are JWT tokens created?");
  await page.getByRole("button", { name: "Send message" }).click();
  await page.getByTestId("assistant-message").first().getByRole("button", { name: /^Source S1/ }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/lines \d+–\d+/)).toBeVisible();
  await expect(dialog.getByTestId("code-viewer").locator(".monaco-editor")).toBeVisible({ timeout: 30_000 });
});
