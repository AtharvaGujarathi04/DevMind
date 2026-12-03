"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef } from "react";
import { loader } from "@monaco-editor/react";
import type { editor as MonacoEditor } from "monaco-editor";
import { Skeleton } from "@/components/ui/misc";
import { monacoLanguage } from "@/lib/utils";

// Monaco is served from our own origin (copied from node_modules at build time); no CDN is used.
loader.config({ paths: { vs: "/monaco/vs" } });

const Editor = dynamic(() => import("@monaco-editor/react").then((m) => m.default), {
  ssr: false,
  loading: () => <Skeleton className="h-full w-full rounded-none" />,
});

export interface Highlight { start: number; end: number }

interface Props {
  value: string;
  language: string | null | undefined;
  path: string;
  highlight?: Highlight | null;
  /** Bump to force re-reveal of the same highlight (e.g. clicking the same citation twice). */
  revealKey?: number;
  height?: string;
}

export function CodeViewer({ value, language, path, highlight, revealKey = 0, height = "100%" }: Props) {
  const editorRef = useRef<MonacoEditor.IStandaloneCodeEditor | null>(null);
  const decorationsRef = useRef<MonacoEditor.IEditorDecorationsCollection | null>(null);

  function applyHighlight() {
    const ed = editorRef.current;
    if (!ed) return;
    decorationsRef.current?.clear();
    if (!highlight) return;
    const model = ed.getModel();
    const max = model?.getLineCount() ?? highlight.end;
    const start = Math.min(Math.max(1, highlight.start), max);
    const end = Math.min(Math.max(start, highlight.end), max);
    decorationsRef.current = ed.createDecorationsCollection([
      { range: { startLineNumber: start, startColumn: 1, endLineNumber: end, endColumn: 1 }, options: { isWholeLine: true, className: "dm-line-highlight", linesDecorationsClassName: "dm-line-highlight-gutter" } },
    ]);
    ed.revealLinesInCenterIfOutsideViewport(start, end);
  }

  useEffect(applyHighlight, [highlight?.start, highlight?.end, revealKey, value, path]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="h-full w-full" style={{ height }} data-testid="code-viewer">
      <Editor
        path={path}
        language={monacoLanguage(language)}
        value={value}
        theme="vs-dark"
        onMount={(ed, monaco) => {
          editorRef.current = ed;
          monaco.editor.defineTheme("devmind", { base: "vs-dark", inherit: true, rules: [], colors: { "editor.background": "#0d0f12", "editorLineNumber.foreground": "#4a505a", "editor.lineHighlightBackground": "#14171c" } });
          monaco.editor.setTheme("devmind");
          applyHighlight();
        }}
        options={{ readOnly: true, domReadOnly: true, minimap: { enabled: false }, fontSize: 12.5, lineHeight: 19, scrollBeyondLastLine: false, renderLineHighlight: "none", automaticLayout: true, padding: { top: 8 }, fontFamily: "var(--font-mono), ui-monospace, monospace", smoothScrolling: true, wordWrap: "off", folding: true, glyphMargin: false, stickyScroll: { enabled: false } }}
      />
    </div>
  );
}
