import type { FileEntry } from "./types";

export interface TreeNode {
  name: string;
  path: string;
  type: "dir" | "file";
  children: TreeNode[];
  file?: FileEntry;
}

/** Build a nested, sorted (dirs first) tree from a flat file listing. */
export function buildTree(files: FileEntry[]): TreeNode {
  const root: TreeNode = { name: "", path: "", type: "dir", children: [] };
  for (const f of files) {
    const parts = f.path.split("/");
    let node = root;
    parts.forEach((part, i) => {
      const isFile = i === parts.length - 1;
      const path = parts.slice(0, i + 1).join("/");
      let child = node.children.find((c) => c.name === part && c.type === (isFile ? "file" : "dir"));
      if (!child) {
        child = { name: part, path, type: isFile ? "file" : "dir", children: [], file: isFile ? f : undefined };
        node.children.push(child);
      }
      node = child;
    });
  }
  sortTree(root);
  return root;
}

function sortTree(n: TreeNode) {
  n.children.sort((a, b) => (a.type === b.type ? a.name.localeCompare(b.name) : a.type === "dir" ? -1 : 1));
  n.children.forEach(sortTree);
}

/** Collapse chains of single-child directories ("src/main/java" → one row), as editors do. */
export function compact(n: TreeNode): TreeNode {
  const children = n.children.map(compact);
  if (n.type === "dir" && n.path !== "" && children.length === 1 && children[0].type === "dir") {
    const only = children[0];
    return { ...only, name: `${n.name}/${only.name}` };
  }
  return { ...n, children };
}

export function ancestors(path: string): string[] {
  const parts = path.split("/");
  return parts.slice(0, -1).map((_, i) => parts.slice(0, i + 1).join("/"));
}

export function filterFiles(files: FileEntry[], q: string): FileEntry[] {
  const needle = q.trim().toLowerCase();
  if (!needle) return files;
  return files.filter((f) => f.path.toLowerCase().includes(needle));
}
