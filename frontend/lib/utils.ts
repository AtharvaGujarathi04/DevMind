import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 ** 2).toFixed(1)} MB`;
}

export function formatNumber(n: number): string {
  return new Intl.NumberFormat("en-US").format(n);
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export function shortSha(sha: string | null | undefined): string {
  return sha ? sha.slice(0, 7) : "—";
}

export const LANGUAGE_LABEL: Record<string, string> = {
  python: "Python", javascript: "JavaScript", typescript: "TypeScript", java: "Java", markdown: "Markdown", yaml: "YAML",
  go: "Go", ruby: "Ruby", rust: "Rust", c: "C", cpp: "C++", csharp: "C#", php: "PHP", kotlin: "Kotlin", shell: "Shell", sql: "SQL", toml: "TOML", rst: "reST",
};

export const LANGUAGE_COLOR: Record<string, string> = {
  python: "#5b8def", javascript: "#e6c07b", typescript: "#4aa3c7", java: "#e08a5c", markdown: "#8b919a", yaml: "#c678dd", go: "#56b6c2", shell: "#8bd5a8",
};

export function monacoLanguage(lang: string | null | undefined): string {
  const map: Record<string, string> = { python: "python", javascript: "javascript", typescript: "typescript", java: "java", markdown: "markdown", yaml: "yaml", go: "go", ruby: "ruby", rust: "rust", c: "c", cpp: "cpp", csharp: "csharp", php: "php", kotlin: "kotlin", shell: "shell", sql: "sql", toml: "ini", rst: "plaintext" };
  return (lang && map[lang]) || "plaintext";
}

/** Merge citation lists, de-duplicated by `ref` (first occurrence wins). */
export function mergeByRef<T extends { ref: string }>(...lists: (T[] | undefined)[]): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const list of lists) for (const item of list ?? []) if (!seen.has(item.ref)) { seen.add(item.ref); out.push(item); }
  return out;
}
