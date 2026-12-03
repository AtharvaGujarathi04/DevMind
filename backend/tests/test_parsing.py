import pytest

from app.services.parsing import ParseError, parse_source
from app.services.parsing.chunker import ChunkLimits, chunk_fallback, chunk_parsed

PY = '''import os
from x import y

TIMEOUT = 30

@decorator
def top(a):
    """Top doc."""
    return helper(a) + other.method(a)

class Service(Base):
    """Service doc."""
    attr = 1

    def run(self, x):
        return self.top(x)

    async def stop(self):
        pass
'''


def _check_chunks(src, chunks, lim=ChunkLimits()):
    lines = src.split("\n")
    for c in chunks:
        assert 1 <= c.start_line <= c.end_line <= len(lines)
        assert c.content == "\n".join(lines[c.start_line - 1 : c.end_line]), "chunk content must be exact source lines"
        assert c.content.count("\n") + 1 <= lim.max_lines and len(c.content) <= lim.max_chars + 200


def test_python_symbols_and_relationships():
    p = parse_source("a.py", "python", PY)
    assert p.method == "ast"
    syms = {s.qualified_name: s for s in p.symbols}
    assert set(syms) == {"top", "Service", "Service.run", "Service.stop"}
    assert syms["top"].kind == "function" and syms["Service.run"].kind == "method" and syms["Service"].kind == "class"
    assert syms["top"].start_line == 6 and syms["top"].end_line == 9  # decorator line included
    assert syms["top"].docstring == "Top doc."
    assert {"helper", "method"} <= set(syms["top"].calls)
    assert "top" in syms["Service.run"].calls
    assert syms["Service.run"].parent == "Service"
    assert p.imports == ["os", "x"]


def test_python_chunking_is_symbol_aligned():
    p = parse_source("a.py", "python", PY)
    chunks = chunk_parsed(PY, "pkg/a.py", p, ChunkLimits())
    _check_chunks(PY, chunks)
    by_name = {(c.qualified_name, c.symbol_kind): c for c in chunks}
    assert ("top", "function") in by_name and ("Service.run", "method") in by_name and ("Service", "class") in by_name
    assert ("a", "module") in by_name  # imports + constants
    assert "TIMEOUT" in by_name[("a", "module")].content
    cls = by_name[("Service", "class")]
    assert "def run" not in cls.content and "attr = 1" in cls.content
    # no overlap between chunks of the AST strategy
    spans = sorted((c.start_line, c.end_line) for c in chunks)
    assert all(a[1] < b[0] for a, b in zip(spans, spans[1:], strict=False))


def test_oversized_function_split_into_parts():
    body = "\n".join(f"    x{i} = {i}" if i % 10 else "" for i in range(300))
    src = f"def big():\n{body}\n    return 1\n"
    p = parse_source("big.py", "python", src)
    chunks = chunk_parsed(src, "big.py", p, ChunkLimits(max_lines=50, max_chars=3000))
    _check_chunks(src, chunks, ChunkLimits(max_lines=50, max_chars=3000))
    parts = [c for c in chunks if c.symbol_name == "big"]
    assert len(parts) > 3 and all(c.parts_total == len(parts) for c in parts)
    assert [c.part for c in parts] == list(range(1, len(parts) + 1))


def test_python_syntax_error_raises_for_fallback():
    with pytest.raises(ParseError):
        parse_source("bad.py", "python", "def broken(:\n  pass")


JS = """const express = require('express');
import { a } from './a';

/** Creates the app. */
function createApplication() {
  return helper();
}

app.use = function use(fn) {
  return this.router.use(fn);
};

export class Router extends Base {
  constructor(opts) { super(opts); }
  handle(req, res) { return dispatch(req, res); }
}

export const arrow = async (x) => { return x * 2; };
"""


def test_javascript_symbols():
    p = parse_source("lib/app.js", "javascript", JS)
    assert p.method == "tree-sitter"
    syms = {s.qualified_name: s for s in p.symbols}
    assert {"createApplication", "app.use", "Router", "Router.handle", "Router.constructor", "arrow"} <= set(syms)
    assert syms["createApplication"].docstring == "Creates the app."
    assert syms["createApplication"].leading_start == 4 and syms["createApplication"].start_line == 5
    assert "helper" in syms["createApplication"].calls
    assert syms["Router.handle"].kind == "method" and "dispatch" in syms["Router.handle"].calls
    assert {"express", "./a"} <= set(p.imports)
    chunks = chunk_parsed(JS, "lib/app.js", p, ChunkLimits())
    _check_chunks(JS, chunks)
    assert any(c.qualified_name == "createApplication" and c.start_line == 4 for c in chunks)  # doc comment attached


TS = """export interface User { id: number; email: string }
export type Id = string | number;
enum Role { Admin, User }
export default class Store<T> {
  private items: T[] = [];
  add(item: T): void { this.items.push(item); }
}
const render = (props: Props): JSX.Element => <div>{props.name}</div>;
"""


def test_typescript_and_tsx():
    p = parse_source("src/store.ts", "typescript", TS.replace("<div>{props.name}</div>", "null"))
    names = {(s.qualified_name, s.kind) for s in p.symbols}
    assert {
        ("User", "interface"),
        ("Id", "type"),
        ("Role", "enum"),
        ("Store", "class"),
        ("Store.add", "method"),
    } <= names
    tsx = parse_source("src/c.tsx", "typescript", TS)
    assert any(s.name == "render" for s in tsx.symbols)


JAVA = """package shop;
import java.util.List;

/** Service doc. */
public class Service {
    private int n;
    public Service() {}
    /** Does work. */
    public int work(int x) { return helper(x); }
    interface Inner { void f(); }
}
"""


def test_java_symbols():
    p = parse_source("Service.java", "java", JAVA)
    q = {s.qualified_name: s for s in p.symbols}
    assert {"Service", "Service.work", "Service.Service", "Service.Inner"} <= set(q)
    assert q["Service.work"].docstring == "Does work."
    assert "helper" in q["Service.work"].calls
    assert p.imports == ["java.util.List"]
    _check_chunks(JAVA, chunk_parsed(JAVA, "Service.java", p, ChunkLimits()))


def test_js_syntax_error_is_best_effort_and_flagged():
    src = "function ok() { return 1; }\nfunction broken( {\n"
    p = parse_source("x.js", "javascript", src)
    assert p.error and any(s.name == "ok" for s in p.symbols)


def test_fallback_chunking_line_aware_with_overlap():
    src = "\n".join(f"line {i}" if i % 30 else "" for i in range(1, 400))
    chunks = chunk_fallback(src, "go", ChunkLimits(fallback_lines=60, fallback_overlap=8))
    _check_chunks(src, chunks, ChunkLimits(max_lines=60))
    assert all(c.method == "fallback" and c.symbol_kind == "text_block" for c in chunks)
    covered = set()
    for c in chunks:
        covered.update(range(c.start_line, c.end_line + 1))
    assert {i for i in range(1, 400) if src.split("\n")[i - 1]} <= covered  # every non-blank line is in a chunk


def test_markdown_sections():
    md = "# Title\nintro\n## Install\n```\n# not a heading\n```\n## Usage\ntext\n"
    chunks = chunk_fallback(md, "markdown", ChunkLimits())
    assert [c.symbol_name for c in chunks] == ["Title", "Install", "Usage"]
