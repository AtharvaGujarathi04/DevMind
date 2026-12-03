"""Tree-sitter based parsing for JavaScript, TypeScript (incl. TSX) and Java."""

import re
from functools import lru_cache

import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from app.services.parsing.types import ParsedFile, ParsedSymbol, ParseError

_MAX_CALLS = 80
_FUNC_VALUE_TYPES = {"arrow_function", "function_expression", "function", "generator_function"}
_COMMENT_TYPES = {"comment", "line_comment", "block_comment"}


@lru_cache(maxsize=8)
def _parser(key: str) -> Parser:
    langs = {
        "javascript": tree_sitter_javascript.language,
        "typescript": tree_sitter_typescript.language_typescript,
        "tsx": tree_sitter_typescript.language_tsx,
        "java": tree_sitter_java.language,
    }
    return Parser(Language(langs[key]()))


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node is not None and node.text is not None else ""


def _clean_comment(raw: str) -> str:
    raw = re.sub(r"^\s*/\*+|\*+/\s*$", "", raw.strip())
    lines = [re.sub(r"^\s*(\*|//+)\s?", "", ln) for ln in raw.split("\n")]
    return "\n".join(lines).strip()


def _leading_comment(node: Node) -> tuple[int, str | None]:
    """Contiguous comment siblings directly above `node` (JSDoc / Javadoc / line comments)."""
    start_row = node.start_point[0]
    texts: list[str] = []
    first_row = start_row
    sib = node.prev_sibling
    while sib is not None and sib.type in _COMMENT_TYPES and sib.end_point[0] >= first_row - 1:
        texts.append(_clean_comment(_text(sib)))
        first_row = sib.start_point[0]
        sib = sib.prev_sibling
    if not texts:
        return start_row + 1, None
    return first_row + 1, "\n".join(reversed(texts)).strip() or None


def _calls_in(node: Node) -> list[str]:
    seen: dict[str, None] = {}
    stack = [node]
    while stack and len(seen) < _MAX_CALLS:
        n = stack.pop()
        name = None
        if n.type == "call_expression":
            fn = n.child_by_field_name("function")
            if fn is not None:
                if fn.type == "identifier":
                    name = _text(fn)
                elif fn.type == "member_expression":
                    name = _text(fn.child_by_field_name("property"))
        elif n.type == "new_expression":
            ctor = n.child_by_field_name("constructor")
            name = _text(ctor) if ctor is not None and ctor.type == "identifier" else None
        elif n.type == "method_invocation":
            name = _text(n.child_by_field_name("name"))
        elif n.type == "object_creation_expression":
            name = _text(n.child_by_field_name("type"))
        if name:
            seen.setdefault(name, None)
        stack.extend(reversed(n.children))
    return list(seen)


def _signature(node: Node) -> str:
    body = node.child_by_field_name("body")
    end = body.start_byte if body is not None else node.end_byte
    raw = (node.text or b"")[: max(0, end - node.start_byte)].decode("utf-8", "replace")
    sig = " ".join(raw.split())
    return (sig if sig else _text(node).split("\n")[0])[:300]


class _Walker:
    def __init__(self, language: str):
        self.language = language
        self.symbols: list[ParsedSymbol] = []
        self.imports: list[str] = []

    def add(self, *, name: str, kind: str, parent: str | None, node: Node, outer: Node | None = None, calls_from: Node | None = None,
            qualified: str | None = None) -> ParsedSymbol:  # fmt: skip
        outer = outer or node
        lead, doc = _leading_comment(outer)
        sym = ParsedSymbol(
            name=name,
            qualified_name=qualified or (f"{parent}.{name}" if parent else name),
            kind=kind,
            parent=parent,
            start_line=outer.start_point[0] + 1,
            end_line=outer.end_point[0] + 1,
            leading_start=min(lead, outer.start_point[0] + 1),
            signature=_signature(node),
            docstring=doc,
            calls=_calls_in(calls_from or node) if kind in {"function", "method"} else [],
        )
        self.symbols.append(sym)
        return sym

    # ---------------------------------------------------------------- JS / TS
    def visit_js(self, node: Node, parent: str | None = None, outer: Node | None = None) -> None:
        t = node.type
        if t == "export_statement":
            decl = node.child_by_field_name("declaration")
            src = node.child_by_field_name("source")
            if src is not None:
                self.imports.append(_text(src).strip("'\""))
            if decl is not None:
                self.visit_js(decl, parent, outer=node)
            else:
                value = node.child_by_field_name("value")
                if value is not None and value.type in _FUNC_VALUE_TYPES | {"class"}:
                    self.add(
                        name="default", kind="function", parent=parent, node=value, outer=node, qualified="default"
                    )
            return
        if t in {"function_declaration", "generator_function_declaration"}:
            name = _text(node.child_by_field_name("name")) or "anonymous"
            self.add(name=name, kind="function", parent=parent, node=node, outer=outer)
        elif t in {"class_declaration", "abstract_class_declaration", "class"}:
            name = _text(node.child_by_field_name("name")) or "anonymous"
            sym = self.add(name=name, kind="class", parent=parent, node=node, outer=outer)
            body = node.child_by_field_name("body")
            if body is not None:
                for member in body.named_children:
                    self.visit_class_member_js(member, sym.qualified_name)
        elif t in {"interface_declaration", "type_alias_declaration", "enum_declaration"}:
            kind = {"interface_declaration": "interface", "type_alias_declaration": "type", "enum_declaration": "enum"}[
                t
            ]
            self.add(
                name=_text(node.child_by_field_name("name")) or "anonymous",
                kind=kind,
                parent=parent,
                node=node,
                outer=outer,
            )
        elif t in {"lexical_declaration", "variable_declaration"}:
            for decl in node.named_children:
                if decl.type != "variable_declarator":
                    continue
                value = decl.child_by_field_name("value")
                name_node = decl.child_by_field_name("name")
                if value is None or name_node is None:
                    continue
                if value.type in _FUNC_VALUE_TYPES:
                    self.add(
                        name=_text(name_node),
                        kind="function",
                        parent=parent,
                        node=value,
                        outer=outer or node,
                        calls_from=value,
                    )
                elif value.type == "class":
                    self.add(name=_text(name_node), kind="class", parent=parent, node=value, outer=outer or node)
                elif value.type == "call_expression" and _text(value.child_by_field_name("function")) == "require":
                    args = value.child_by_field_name("arguments")
                    if args is not None and args.named_children:
                        self.imports.append(_text(args.named_children[0]).strip("'\""))
        elif t == "expression_statement":
            expr = node.named_children[0] if node.named_children else None
            if expr is not None and expr.type == "assignment_expression":
                left, right = expr.child_by_field_name("left"), expr.child_by_field_name("right")
                if left is not None and right is not None and right.type in _FUNC_VALUE_TYPES:
                    left_text = _text(left)
                    if left.type == "member_expression":
                        prop = _text(left.child_by_field_name("property"))
                        obj = _text(left.child_by_field_name("object"))
                        self.add(
                            name=prop,
                            kind="function",
                            parent=obj,
                            node=right,
                            outer=node,
                            qualified=left_text,
                            calls_from=right,
                        )
                    elif left.type == "identifier":
                        self.add(
                            name=left_text, kind="function", parent=parent, node=right, outer=node, calls_from=right
                        )
        elif t in {"internal_module", "module", "namespace_declaration"}:
            body = node.child_by_field_name("body")
            ns = _text(node.child_by_field_name("name"))
            if body is not None:
                for child in body.named_children:
                    self.visit_js(child, ns or parent)
        elif t == "import_statement":
            src = node.child_by_field_name("source")
            if src is not None:
                self.imports.append(_text(src).strip("'\""))

    def visit_class_member_js(self, member: Node, parent: str) -> None:
        t = member.type
        if t == "method_definition":
            self.add(name=_text(member.child_by_field_name("name")), kind="method", parent=parent, node=member)
        elif t in {"public_field_definition", "field_definition"}:
            value = member.child_by_field_name("value")
            name = member.child_by_field_name("name") or member.child_by_field_name("property")
            if value is not None and value.type in _FUNC_VALUE_TYPES and name is not None:
                self.add(name=_text(name), kind="method", parent=parent, node=value, outer=member, calls_from=value)

    # ------------------------------------------------------------------- Java
    def visit_java(self, node: Node, parent: str | None = None) -> None:
        t = node.type
        if t == "import_declaration":
            self.imports.append(_text(node).replace("import", "", 1).replace(";", "").replace("static", "", 1).strip())
        elif t in {
            "class_declaration",
            "interface_declaration",
            "enum_declaration",
            "record_declaration",
            "annotation_type_declaration",
        }:
            kind = {"class_declaration": "class", "interface_declaration": "interface", "enum_declaration": "enum"}.get(
                t, "class"
            )
            name = _text(node.child_by_field_name("name")) or "anonymous"
            sym = self.add(name=name, kind=kind, parent=parent, node=node)
            body = node.child_by_field_name("body")
            if body is not None:
                for member in body.named_children:
                    if member.type == "enum_body_declarations":
                        for inner in member.named_children:
                            self.visit_java(inner, sym.qualified_name)
                    else:
                        self.visit_java(member, sym.qualified_name)
        elif t in {"method_declaration", "constructor_declaration"}:
            self.add(name=_text(node.child_by_field_name("name")), kind="method", parent=parent, node=node)


def parse_treesitter(source: str, language: str, path: str = "") -> ParsedFile:
    key = language
    if language == "typescript" and path.lower().endswith(".tsx"):
        key = "tsx"
    if language == "javascript" and path.lower().endswith(".jsx"):
        key = "javascript"  # the JS grammar handles JSX
    if key not in {"javascript", "typescript", "tsx", "java"}:
        raise ParseError(f"no tree-sitter grammar for {language}")
    try:
        tree = _parser(key).parse(source.encode("utf-8"))
    except Exception as exc:  # grammar/runtime failure -> caller falls back to line chunking
        raise ParseError(f"tree-sitter: {type(exc).__name__}: {exc}") from exc
    walker = _Walker(language)
    root = tree.root_node
    for child in root.named_children:
        if language == "java":
            walker.visit_java(child)
        else:
            walker.visit_js(child)
    result = ParsedFile(
        language=language, method="tree-sitter", symbols=walker.symbols, imports=list(dict.fromkeys(walker.imports))
    )
    if root.has_error:
        result.error = "syntax errors present; structure extracted on a best-effort basis"
    return result


def has_syntax_errors(source: str, language: str, path: str = "") -> bool | None:
    """True/False for languages with a grammar (python via ast); None when unknown."""
    if language == "python":
        import ast

        try:
            ast.parse(source)
            return False
        except (SyntaxError, ValueError, RecursionError):
            return True
    key = "tsx" if language == "typescript" and path.lower().endswith(".tsx") else language
    if key not in {"javascript", "typescript", "tsx", "java"}:
        return None
    return bool(_parser(key).parse(source.encode("utf-8")).root_node.has_error)
