// Captures the landing-page screenshots from a *running* stack (frontend :3000 + QA backend :8000, see backend/qa/qa_server.py).
// Usage: node scripts/screenshots.mjs   (env: E2E_BASE_URL, PW_CHROMIUM)
import { existsSync } from "node:fs";
import { chromium } from "@playwright/test";

const base = process.env.E2E_BASE_URL ?? "http://localhost:3000";
const exe = process.env.PW_CHROMIUM ?? (existsSync("/opt/pw-browsers/chromium") ? "/opt/pw-browsers/chromium" : undefined);
const browser = await chromium.launch({ executablePath: exe, args: ["--no-sandbox"] });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const out = (n) => `public/screens/${n}.png`;

const email = `shots-${Date.now()}@example.com`;
await page.goto(`${base}/signup`);
await page.getByLabel(/name/i).fill("Demo User");
await page.getByLabel(/email/i).fill(email);
await page.getByLabel(/password/i).fill("correct-horse-battery");
await page.getByRole("button", { name: /create account/i }).click();
await page.waitForURL(/dashboard/);

async function connect(url) {
  await page.goto(`${base}/repositories`);
  await page.getByLabel("GitHub repository URL").fill(url);
  await page.getByRole("button", { name: "Connect" }).click();
  await page.waitForURL(/\/repositories\/[0-9a-f-]{36}$/);
  await page.getByText(/files · \d+ symbols/).waitFor({ timeout: 120_000 });
  return page.url();
}

// Explorer + chat: expressjs/express
const express = await connect("https://github.com/expressjs/express");
await page.goto(`${express}?file=${encodeURIComponent("lib/application.js")}&line=190&end=215`);
await page.getByTestId("code-viewer").locator(".monaco-editor").waitFor({ timeout: 30_000 });
await page.waitForTimeout(1200);
await page.screenshot({ path: out("explorer") });

await page.goto(`${express}/chat`);
await page.getByLabel("Your question").fill("How does app.use register middleware and how are mounted sub-apps handled?");
await page.getByRole("button", { name: "Send message" }).click();
await page.getByTestId("assistant-message").first().getByRole("button", { name: /^Source S\d/ }).first().waitFor({ timeout: 60_000 });
await page.getByText(/Evidence:/).waitFor();
await page.getByTestId("assistant-message").first().getByRole("button", { name: /^Source S1/ }).first().click();
await page.waitForTimeout(1500);
await page.screenshot({ path: out("chat") });

// Investigation: bundled sample repo + sample issue
const demo = await connect("https://github.com/acme/shopdemo");
await page.goto(`${demo}/issues`);
await page.getByRole("button", { name: "Investigate" }).nth(1).click();
await page.getByText(/Overall confidence/).waitFor({ timeout: 90_000 });
await page.getByRole("tab", { name: /Evidence/ }).click();
await page.waitForTimeout(500);
await page.screenshot({ path: out("investigation") });
await browser.close();
console.log("screenshots written to public/screens");
