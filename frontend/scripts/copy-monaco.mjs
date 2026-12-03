// Serves Monaco from our own origin (no CDN dependency): copies the AMD build into public/monaco.
import { cpSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = join(root, "node_modules", "monaco-editor", "min", "vs");
const dest = join(root, "public", "monaco", "vs");
if (!existsSync(src)) {
  console.warn("[copy-monaco] monaco-editor is not installed; skipping");
  process.exit(0);
}
if (!existsSync(join(dest, "loader.js"))) {
  mkdirSync(dest, { recursive: true });
  cpSync(src, dest, { recursive: true });
  console.log("[copy-monaco] copied Monaco to public/monaco/vs");
}
