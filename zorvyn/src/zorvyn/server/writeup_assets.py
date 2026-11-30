"""Resolve evidence images explicitly and make writeups portable for export.

Markdown is untrusted: image destinations are never fetched or opened directly.
Only references to the current challenge's evidence store reach resolve_asset.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

ImageResolver = Callable[[str], Path | None]

IMAGE_RE = re.compile(
    r'!\[(?P<alt>(?:\\.|[^\]\\])*)\]\(\s*'
    r'(?P<source><[^>\r\n]+>|[^\s()]+)'
    r'(?P<title>\s+(?:"[^"\r\n]*"|\'[^\'\r\n]*\'))?\s*\)'
)
_CODE_SPAN_RE = re.compile(r"(`+).*?\1(?!`)")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def source_filename(source: str, challenge_id: str) -> str | None:
    """Return a single owned asset name, rejecting URLs and path traversal."""
    try:
        parsed = urlsplit(source)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return None
    path = parsed.path
    prefixes = (f"/challenges/{challenge_id}/writeup/assets/", "assets/", "./assets/",
                "screenshots/", "./screenshots/")
    prefix = next((value for value in prefixes if path.startswith(value)), None)
    if prefix is None:
        return None
    filename = unquote(path[len(prefix):])
    if not filename or filename in (".", ".."):
        return None
    if re.search(r'[\\/:*?"<>|%\x00-\x1f\x7f]', filename):
        return None
    return filename


def challenge_image_resolver(conn, challenge_id: str) -> ImageResolver:
    """Bind a resolver to one challenge; the connection must remain open."""
    def resolve(source: str) -> Path | None:
        filename = source_filename(source, challenge_id)
        if filename is None:
            return None
        from zorvyn.server.solve_evidence import resolve_asset

        return resolve_asset(conn, challenge_id, filename)

    return resolve


def image_matches(markdown: str) -> Iterator[tuple[int, re.Match[str]]]:
    """Yield image positions outside fenced blocks and inline code spans."""
    fence = ""
    offset = 0
    for line in markdown.splitlines(keepends=True):
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not fence:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = ""
            offset += len(line)
            continue
        if not fence:
            code_spans = [match.span() for match in _CODE_SPAN_RE.finditer(line)]
            for match in IMAGE_RE.finditer(line):
                if not any(start <= match.start() < end for start, end in code_spans):
                    yield offset, match
        offset += len(line)


def export_markdown(
    markdown: str, image_resolver: ImageResolver, asset_prefix: str = "assets"
) -> tuple[str, dict[str, Path]]:
    """Rewrite available images to relative paths and return files to package.

    A missing or disallowed reference stays visible as authored; it never causes
    a network request. Code examples are preserved byte for byte.
    """
    assets: dict[str, Path] = {}
    pieces: list[str] = []
    cursor = 0
    for offset, match in image_matches(markdown):
        source = match.group("source").removeprefix("<").removesuffix(">")
        path = image_resolver(source)
        if path is None or not path.is_file():
            continue
        relative = f"{asset_prefix}/{path.name}"
        start, end = match.span("source")
        pieces.append(markdown[cursor:offset + start])
        pieces.append(quote(relative, safe="/"))
        cursor = offset + end
        assets[relative] = path
    pieces.append(markdown[cursor:])
    return "".join(pieces), assets
