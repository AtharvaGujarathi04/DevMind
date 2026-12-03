from app.services.parsing.python_parser import parse_python
from app.services.parsing.treesitter_parser import parse_treesitter
from app.services.parsing.types import ParsedFile, ParsedSymbol, ParseError

__all__ = ["ParseError", "ParsedFile", "ParsedSymbol", "parse_source"]


def parse_source(path: str, language: str | None, source: str) -> ParsedFile | None:
    """Return structural info, or None when there is no grammar for the language (caller falls back to line chunking)."""
    if language == "python":
        return parse_python(source)
    if language in {"javascript", "typescript", "java"}:
        return parse_treesitter(source, language, path)
    return None
