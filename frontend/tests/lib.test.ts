import { describe, expect, it } from "vitest";
import { ancestors, buildTree, compact, filterFiles } from "@/lib/file-tree";
import { parseIssueInput } from "@/lib/issues";
import { formatBytes, mergeByRef, monacoLanguage, timeAgo } from "@/lib/utils";
import type { FileEntry } from "@/lib/types";

const f = (path: string, status: FileEntry["status"] = "indexed"): FileEntry => ({ path, language: "python", size_bytes: 1, line_count: 1, status, skip_reason: null });

describe("file tree", () => {
  const files = [f("README.md"), f("src/main/java/App.java"), f("src/b.py"), f("src/a.py"), f("docs/x.md")];
  it("sorts directories first and then alphabetically", () => {
    const root = buildTree(files);
    expect(root.children.map((c) => c.name)).toEqual(["docs", "src", "README.md"]);
    expect(root.children[1].children.map((c) => c.name)).toEqual(["main", "a.py", "b.py"]);
  });
  it("collapses single-child directory chains but keeps the real path", () => {
    const src = compact(buildTree(files)).children.find((c) => c.name === "src")!;
    const main = src.children.find((c) => c.name === "main/java")!;
    expect(main.path).toBe("src/main/java");
  });
  it("lists ancestors and filters by substring, case-insensitively", () => {
    expect(ancestors("a/b/c.py")).toEqual(["a", "a/b"]);
    expect(filterFiles(files, "APP").map((x) => x.path)).toEqual(["src/main/java/App.java"]);
    expect(filterFiles(files, "  ")).toHaveLength(files.length);
  });
});

describe("parseIssueInput", () => {
  it.each([["123", { issue_number: 123 }], ["#45", { issue_number: 45 }], [" 7 ", { issue_number: 7 }]])("accepts number %s", (raw, want) => expect(parseIssueInput(raw)).toEqual(want));
  it("accepts GitHub issue URLs, with query/fragment", () => {
    expect(parseIssueInput("https://github.com/a/b/issues/12")).toEqual({ issue_url: "https://github.com/a/b/issues/12" });
    expect(parseIssueInput("https://github.com/a/b/issues/12#issuecomment-1")).not.toBeNull();
  });
  it.each(["", "abc", "https://evil.com/a/b/issues/1", "https://github.com/a/b/pull/1", "http://github.com/a/b/issues/1", "-5", "1.5"])("rejects %j", (raw) => expect(parseIssueInput(raw)).toBeNull());
});

describe("utils", () => {
  it("formats sizes", () => { expect(formatBytes(0)).toBe("0 B"); expect(formatBytes(2048)).toMatch(/2(\.0)? KB/); });
  it("maps languages to Monaco ids with a safe default", () => { expect(monacoLanguage("typescript")).toBe("typescript"); expect(monacoLanguage("cobol")).toBe("plaintext"); expect(monacoLanguage(null)).toBe("plaintext"); });
  it("handles missing timestamps", () => { expect(timeAgo(null)).toBeTruthy(); });
});

describe("mergeByRef", () => {
  it("keeps cited sources and adds uncited retrieved ones without duplicates", () => {
    expect(mergeByRef([{ ref: "S1" }, { ref: "S2" }], [{ ref: "S2" }, { ref: "S7" }], undefined).map((x) => x.ref)).toEqual(["S1", "S2", "S7"]);
  });
});
