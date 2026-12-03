"use client";

import { memo, useMemo, useState } from "react";
import { ChevronRight, File as FileIcon, FileWarning, Folder, FolderOpen } from "lucide-react";
import { ancestors, buildTree, compact, type TreeNode } from "@/lib/file-tree";
import { cn, LANGUAGE_COLOR } from "@/lib/utils";
import type { FileEntry } from "@/lib/types";

interface Props {
  files: FileEntry[];
  selected: string | null;
  onSelect: (path: string) => void;
  /** When set (search active) every directory is expanded. */
  expandAll?: boolean;
}

export function FileTree({ files, selected, onSelect, expandAll }: Props) {
  const root = useMemo(() => compact(buildTree(files)), [files]);
  const [open, setOpen] = useState<Set<string>>(() => new Set(selected ? ancestors(selected) : []));
  const effectiveOpen = useMemo(() => {
    const s = new Set(open);
    if (selected) ancestors(selected).forEach((a) => s.add(a));
    return s;
  }, [open, selected]);

  const toggle = (p: string) => setOpen((prev) => { const n = new Set(prev); if (n.has(p)) n.delete(p); else n.add(p); return n; });

  return (
    <div role="tree" aria-label="Repository files" className="py-1 text-[12.5px]">
      {root.children.map((c) => (
        <Row key={c.path} node={c} depth={0} open={effectiveOpen} expandAll={!!expandAll} selected={selected} onToggle={toggle} onSelect={onSelect} />
      ))}
    </div>
  );
}

const Row = memo(function Row({ node, depth, open, expandAll, selected, onToggle, onSelect }: { node: TreeNode; depth: number; open: Set<string>; expandAll: boolean; selected: string | null; onToggle: (p: string) => void; onSelect: (p: string) => void }) {
  const pad = { paddingLeft: 8 + depth * 12 };
  if (node.type === "dir") {
    const isOpen = expandAll || open.has(node.path);
    return (
      <div role="treeitem" aria-expanded={isOpen} aria-selected={false}>
        <button type="button" onClick={() => onToggle(node.path)} style={pad} className="flex w-full items-center gap-1.5 py-[3px] pr-2 text-left text-muted-foreground hover:bg-surface-2/60 hover:text-foreground">
          <ChevronRight className={cn("size-3 shrink-0 transition-transform", isOpen && "rotate-90")} aria-hidden />
          {isOpen ? <FolderOpen className="size-3.5 shrink-0 text-primary/70" aria-hidden /> : <Folder className="size-3.5 shrink-0 text-primary/70" aria-hidden />}
          <span className="truncate">{node.name}</span>
        </button>
        {isOpen && <div role="group">{node.children.map((c) => <Row key={c.path} node={c} depth={depth + 1} open={open} expandAll={expandAll} selected={selected} onToggle={onToggle} onSelect={onSelect} />)}</div>}
      </div>
    );
  }
  const f = node.file!;
  const skipped = f.status !== "indexed";
  const active = selected === node.path;
  return (
    <div role="treeitem" aria-selected={active}>
      <button type="button" onClick={() => onSelect(node.path)} style={{ paddingLeft: 8 + depth * 12 + 16 }} title={skipped ? `Not indexed: ${f.skip_reason ?? f.status}` : node.path}
        className={cn("flex w-full items-center gap-1.5 py-[3px] pr-2 text-left hover:bg-surface-2/60", active ? "bg-primary/10 text-foreground" : skipped ? "text-muted-foreground/60" : "text-foreground/90")}>
        {skipped ? <FileWarning className="size-3.5 shrink-0" aria-hidden /> : <FileIcon className="size-3.5 shrink-0" style={{ color: f.language ? LANGUAGE_COLOR[f.language] : undefined }} aria-hidden />}
        <span className="truncate">{node.name}</span>
      </button>
    </div>
  );
});
