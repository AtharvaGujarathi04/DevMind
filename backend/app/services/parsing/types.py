from dataclasses import dataclass, field


@dataclass
class ParsedSymbol:
    name: str
    qualified_name: str
    kind: str  # class | function | method | interface | enum | type
    parent: str | None
    start_line: int  # 1-based, inclusive; first line of the declaration (incl. decorators/export)
    end_line: int
    leading_start: int  # first line of the attached doc comment (== start_line when none)
    signature: str | None = None
    docstring: str | None = None
    calls: list[str] = field(default_factory=list)


@dataclass
class ParsedFile:
    language: str
    method: str  # ast | tree-sitter | fallback
    symbols: list[ParsedSymbol] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    error: str | None = None


class ParseError(Exception):
    pass
