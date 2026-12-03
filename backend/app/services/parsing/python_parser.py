"""Python structural parsing using the standard-library `ast` module."""

import ast

from app.services.parsing.types import ParsedFile, ParsedSymbol, ParseError

_MAX_CALLS = 80


def _calls_in(node: ast.AST) -> list[str]:
    seen: dict[str, None] = {}
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            f = sub.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            if name:
                seen.setdefault(name, None)
        if len(seen) >= _MAX_CALLS:
            break
    return list(seen)


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, lines: list[str]) -> str:
    first_body = node.body[0].lineno if node.body else node.lineno + 1
    end = first_body - 1 if first_body > node.lineno else node.lineno
    sig = " ".join(line.strip() for line in lines[node.lineno - 1 : end])
    return sig[:300]


def _iter_defs(body: list[ast.stmt]):
    """Yield class/function definitions, descending into if/try/with blocks but not into function bodies."""
    for stmt in body:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield stmt
        elif isinstance(stmt, ast.If | ast.Try | ast.With | ast.AsyncWith | ast.For | ast.While):
            for attr in ("body", "orelse", "finalbody"):
                yield from _iter_defs(getattr(stmt, attr, []))
            for handler in getattr(stmt, "handlers", []):
                yield from _iter_defs(handler.body)


def parse_python(source: str) -> ParsedFile:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ParseError(f"python ast: {type(exc).__name__}: {exc}") from exc
    lines = source.split("\n")
    result = ParsedFile(language="python", method="ast")

    for stmt in ast.walk(tree):
        if isinstance(stmt, ast.Import):
            result.imports.extend(a.name for a in stmt.names)
        elif isinstance(stmt, ast.ImportFrom):
            result.imports.append("." * (stmt.level or 0) + (stmt.module or ""))
    result.imports = list(dict.fromkeys(i for i in result.imports if i))

    def visit(body: list[ast.stmt], parent: str | None, in_class: bool) -> None:
        for node in _iter_defs(body):
            decorators = [d.lineno for d in node.decorator_list]
            start = min([node.lineno, *decorators])
            qualified = f"{parent}.{node.name}" if parent else node.name
            if isinstance(node, ast.ClassDef):
                kind = "class"
            else:
                kind = "method" if in_class else "function"
            result.symbols.append(
                ParsedSymbol(
                    name=node.name,
                    qualified_name=qualified,
                    kind=kind,
                    parent=parent,
                    start_line=start,
                    end_line=node.end_lineno or node.lineno,
                    leading_start=start,
                    signature=_signature(node, lines),
                    docstring=(ast.get_docstring(node) or None),
                    calls=_calls_in(node),
                )
            )
            if isinstance(node, ast.ClassDef):
                visit(node.body, qualified, True)

    visit(tree.body, None, False)
    return result
