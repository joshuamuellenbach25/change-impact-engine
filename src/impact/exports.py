"""Write answers as text, JSON, CSV or one standalone HTML file."""

from __future__ import annotations

import csv
import io
import json
from html import escape
from pathlib import Path

NEWLINE = chr(10)
STYLE = """
body{font:16px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:70rem;padding:0 1rem;color:#1b1f24}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #d0d7de;padding:.45rem;
text-align:left;vertical-align:top}.o{color:#a40e26;font-weight:600}.r{color:#7a4b00;font-weight:600}
.v{color:#116329;font-weight:600}caption{text-align:left;padding:.5rem 0;color:#57606a}
"""
MARKS = {"OUTDATED": ("o", "X "), "NEEDS REVIEW": ("r", "? "), "STILL VALID": ("v", "OK ")}


def as_json(value) -> str:
    return json.dumps(value, indent=1) + NEWLINE


def as_words(value) -> str:
    """Plain text for one value."""
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value)


def spreadsheet_safe(value) -> str:
    """Defuse a leading formula sign, because spreadsheets would run it."""
    text = as_words(value)
    risky = isinstance(value, str) and text[:1] in ("=", "+", "-", "@", chr(9), chr(13))
    return "'" + text if risky else text


def as_csv(rows: list[dict]) -> str:
    stream = io.StringIO()
    if rows:
        writer = csv.DictWriter(stream, list(rows[0]), extrasaction="ignore",
                                lineterminator=NEWLINE)
        writer.writeheader()
        writer.writerows({key: spreadsheet_safe(value) for key, value in row.items()}
                         for row in rows)
    return stream.getvalue()


def as_html(title: str, rows: list[dict], note: str = "") -> str:
    """One file without scripts or outside links."""
    columns = list(rows[0]) if rows else []
    head = "".join(f"<th scope=col>{escape(name.replace('_', ' '))}</th>" for name in columns)
    body = []
    for row in rows:
        cells = []
        for name in columns:
            text = as_words(row[name])
            style, mark = MARKS.get(text, ("", ""))
            cells.append(f'<td class="{style}">{mark}{escape(text)}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{escape(title)}</title>'
            f"<style>{STYLE}</style><h1>{escape(title)}</h1><p>{escape(note)}</p>"
            f"<table><caption>{len(rows)} rows</caption><thead><tr>{head}</tr></thead>"
            f"<tbody>{''.join(body)}</tbody></table></html>" + NEWLINE)


def as_text(rows: list[dict], columns: list[str]) -> str:
    """A simple aligned table for the terminal."""
    if not rows:
        return "Nothing to show." + NEWLINE
    cells = [[as_words(row.get(name)) for name in columns] for row in rows]
    widths = [max(len(name), *(len(line[i]) for line in cells))
              for i, name in enumerate(columns)]
    lines = [[name.replace("_", " ").upper() for name in columns], *cells]
    return NEWLINE.join("  ".join(text.ljust(width) for text, width in zip(line, widths)).rstrip()
                        for line in lines) + NEWLINE


def save(text: str, path: Path) -> None:
    """Write a new file. An existing file is never replaced."""
    with path.open("x", encoding="utf-8", newline=NEWLINE) as stream:
        stream.write(text)
