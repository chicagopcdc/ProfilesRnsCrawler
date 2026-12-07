"""Checks that a downloaded RDF/XML profile is fit to load into the triple store.

Used by the crawler (GetProfiles.py) on every download and by find_invalid_rdf_iris.py on files
already on disk. rdflib only *warns* about many bad IRIs, and Fuseki's parser is stricter than
rdflib, so besides parsing this looks at every IRI in the graph.
"""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from rdflib import Graph, Literal, URIRef

# Characters that may never appear in an IRI, plus whitespace and control characters.
_ILLEGAL_IRI_CHARS = re.compile(r'[\x00-\x20<>"{}|\\^`\x7f]')
_BAD_PERCENT_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


class _Warnings(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@contextmanager
def _collect_rdflib_warnings():
    handler = _Warnings()
    logger = logging.getLogger("rdflib")
    logger.addHandler(handler)
    try:
        yield handler.messages
    finally:
        logger.removeHandler(handler)


def iri_problem(iri: str) -> str | None:
    """Why *iri* is not a usable absolute IRI, or None when it is fine."""
    if _ILLEGAL_IRI_CHARS.search(iri):
        return "illegal character"
    if _BAD_PERCENT_ESCAPE.search(iri):
        return "bad %-escape"
    try:
        parts = urlsplit(iri)
        _ = parts.port
    except ValueError:
        return "malformed authority"
    if not parts.scheme:
        return "not absolute (no scheme)"
    if parts.scheme in ("http", "https") and not parts.netloc:
        return "empty host"
    return None


def rdf_problem(source: bytes | Path) -> str | None:
    """Why the RDF/XML in *source* (bytes or a file path) should not be loaded, or None when it
    is fine: it does not parse, it has no triples, it holds a bad IRI, or rdflib warned about it."""
    try:
        data = source.read_bytes() if isinstance(source, Path) else source
    except OSError as exc:
        return f"cannot read file: {exc}"
    graph = Graph()
    with _collect_rdflib_warnings() as warnings:
        try:
            graph.parse(source=BytesIO(data), format="xml")
        except Exception as exc:  # noqa: BLE001 - any parse failure means the file is unusable
            return f"not valid RDF/XML: {type(exc).__name__}: {str(exc)[:160]}"
    if len(graph) == 0:
        return "no triples"
    for triple in graph:
        for term in triple:
            iri = str(term) if isinstance(term, URIRef) else (
                str(term.datatype) if isinstance(term, Literal) and term.datatype else None
            )
            problem = iri_problem(iri) if iri else None
            if problem:
                return f"invalid IRI ({problem}): {iri[:160]!r}"
    if warnings:  # anything else rdflib complained about
        return f"rdflib warning: {warnings[0][:160]}"
    return None
