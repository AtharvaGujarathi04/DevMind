import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { linkCitations, Markdown } from "@/components/markdown";
import type { Citation } from "@/lib/types";

const cite = (ref: string, file = "src/a.py"): Citation => ({ ref, chunk_id: ref, file_path: file, symbol_name: "fn", symbol_kind: "function", parent_name: null, language: "python", start_line: 3, end_line: 9, commit_sha: null, score: 1 });

describe("linkCitations", () => {
  it("links only known references", () => {
    expect(linkCitations("See [S1] and [S2].", new Set(["S1"]))).toBe("See [S1](#cite-S1) and [S2].");
  });
  it("handles adjacent references and leaves existing links alone", () => {
    expect(linkCitations("[S1][S2]", new Set(["S1", "S2"]))).toBe("[S1](#cite-S1)[S2](#cite-S2)");
    expect(linkCitations("[S1](https://x.dev)", new Set(["S1"]))).toBe("[S1](https://x.dev)");
  });
});

describe("<Markdown>", () => {
  it("renders a clickable chip for known citations and plain text for unknown ones", () => {
    const onClick = vi.fn();
    render(<Markdown content="Tokens are signed in `create_jwt` [S1]. Unknown [S9]." citations={[cite("S1")]} onCitationClick={onClick} />);
    const chip = screen.getByRole("button", { name: /Source S1: src\/a\.py lines 3 to 9/ });
    fireEvent.click(chip);
    expect(onClick).toHaveBeenCalledWith(expect.objectContaining({ ref: "S1" }));
    expect(screen.queryByRole("button", { name: /S9/ })).toBeNull();
    expect(screen.getByText(/Unknown \[S9\]/)).toBeInTheDocument();
  });

  it("opens external links safely and drops dangerous URL schemes", () => {
    render(<Markdown content={"[ok](https://example.com) [bad](javascript:alert(1))"} citations={[]} />);
    const ok = screen.getByRole("link", { name: "ok" });
    expect(ok).toHaveAttribute("target", "_blank");
    expect(ok).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(document.querySelector('a[href^="javascript"]')).toBeNull();
  });

  it("does not render raw HTML from model output", () => {
    const { container } = render(<Markdown content={'<img src=x onerror="alert(1)"> <script>alert(1)</script> hi'} citations={[]} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });
});
