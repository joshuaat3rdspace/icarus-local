"""Extract cited, query-ranked excerpts from explicitly selected local files.

The caller handles path and secret checks. No network, OCR or persistent index.
"""

import codecs
from collections import Counter, defaultdict
from html.parser import HTMLParser
from io import BytesIO, StringIO
import json
import logging
from pathlib import Path
import re


MAX_SOURCES = 16
TEXT_LIMIT = 2 * 1024 * 1024
PDF_LIMIT = 24 * 1024 * 1024
PAGE_LIMIT = 160
WORDS = re.compile(r"[^\W_]+")
STOPWORDS = set("a an and are as at by for from how in is it of on or the to what when with".split())


class _HTML(HTMLParser):
    """Keep the source line of each text node. Never follow links or load assets."""

    skip = {"script", "style", "template", "noscript", "iframe", "svg"}

    def __init__(self):
        super().__init__()
        self.hidden = []
        self.lines = defaultdict(list)

    def handle_starttag(self, tag, attrs):
        if tag in self.skip:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()

    def handle_data(self, data):
        if not self.hidden:
            for number, line in enumerate(data.split("\n"), self.getpos()[0]):
                if line.strip():
                    self.lines[number].append(line.strip())


def _text(data, html, notes):
    truncated = len(data) > TEXT_LIMIT
    if truncated:
        notes.append("truncated after 2 MiB")
    text = codecs.getincrementaldecoder("utf-8-sig")().decode(data[:TEXT_LIMIT], final=not truncated)
    if "\0" in text:
        raise ValueError("binary file")
    source = StringIO(text, newline=None)
    if html:
        parser = _HTML()
        parser.feed(source.read())
        parser.close()
        for number, parts in parser.lines.items():
            yield number, " ".join(parts)
    else:
        yield from enumerate(source, 1)


def _pdf(data, notes):
    if len(data) > PDF_LIMIT:
        notes.append("PDF exceeds 24 MiB")
        return
    # The parser's recovery warnings can include bytes from the input document.
    logger = logging.getLogger("pypdf")
    level = logger.level
    try:
        logger.setLevel(logging.CRITICAL + 1)
        from pypdf import PdfReader

        yield from _pages(PdfReader(BytesIO(data)), notes)
    except ImportError:
        notes.append("PDF reader unavailable")
    except Exception:
        notes.append("unreadable PDF")
    finally:
        logger.setLevel(level)


def _pages(reader, notes):
    if reader.is_encrypted:
        notes.append("encrypted PDF")
        return
    count = len(reader.pages)
    if count > PAGE_LIMIT:
        notes.append(f"truncated to {PAGE_LIMIT} of {count} pages")
    remaining = TEXT_LIMIT
    gaps = []
    for i in range(min(PAGE_LIMIT, count)):
        try:
            text = reader.pages[i].extract_text() or ""
        except Exception:  # A damaged page need not discard the other pages.
            text = ""
        if not text.strip():
            gaps.append(str(i + 1))
        if len(text) > remaining:
            notes.append(f"truncated at page {i + 1} (text limit)")
            yield i + 1, text[:remaining]
            break
        yield i + 1, text
        remaining -= len(text)
    if gaps:
        pages = ", ".join(gaps[:8]) + (", ..." if len(gaps) > 8 else "")
        notes.append(f"no extractable text on pages {pages} (no OCR)")


def _parts(rows, width):
    """Split long lines near a word boundary, counting the quotation prefix."""
    for number, line in rows:
        for line_text in line.splitlines():
            start = 0
            while start < len(line_text):
                end = start + width - 3
                if end < len(line_text):
                    space = line_text.rfind(" ", start + width // 2, end)
                    if space != -1:
                        end = space + 1
                part = line_text[start:end].rstrip()
                if part:
                    yield number, f"> {part}\n"
                start = end


def _chunks(rows, pdf, width):
    """Stay within a page for PDFs and retain original line ranges for text."""
    block = ""
    first = last = 0
    for number, line in _parts(rows, width):
        if block and ((pdf and first != number) or len(block) + len(line) > width):
            yield first, last, block
            block = ""
        if not block:
            first = number
        last = number
        block += line
    if block:
        yield first, last, block


def select_evidence(paths: list[Path], query: str, budget: int = 30000) -> str:
    """Fit excerpts and gap notices into a character budget. Source IDs use input order."""
    if not 1 <= len(paths) <= MAX_SOURCES:
        raise ValueError(f"Select 1 to {MAX_SOURCES} local sources.")
    if budget < 128:
        raise ValueError("Evidence budget must be at least 128 characters.")
    terms = set(WORDS.findall(query[:8192].casefold())) - STOPWORDS
    width = max(32, min(1100, (budget - 96) // (2 * len(paths))))
    sources = []
    candidates = []
    for index, path in enumerate(paths, 1):
        notes = []
        excerpts = []
        pdf = path.suffix.lower() == ".pdf"
        try:
            if not path.is_file():
                raise OSError
            with path.open("rb") as file:
                data = file.read((PDF_LIMIT if pdf else TEXT_LIMIT) + 1)
            html = path.suffix.lower() in {".html", ".htm", ".xhtml"}
            rows = _pdf(data, notes) if pdf else _text(data, html, notes)
            for first, last, text in _chunks(rows, pdf, width):
                counts = Counter(word for word in WORDS.findall(text.casefold()) if word in terms)
                score = 10 * len(counts) + sum(min(n, 3) for n in counts.values())
                location = f"p. {first}" if pdf else f"L{first}-L{last}"
                excerpt = f"[S{index} {location}]\n{text}"
                excerpts.append((score, excerpt))
        except OSError:
            notes.append("file unavailable")
        except (ValueError, AssertionError):
            notes.append("invalid UTF-8, HTML or binary file")
        if not excerpts and not notes:
            notes.append("no extractable text")
        sources.append(f"S{index} = {json.dumps(path.name)}" + "".join(f" ({n})" for n in notes))
        # Give each source's strongest result a turn before the remaining matches.
        if excerpts:
            best = max(excerpts, key=lambda pair: pair[0])
            candidates.extend((pair is best, *pair) for pair in excerpts)

    header = "\n".join(sources) + "\n"
    if not candidates:
        raise ValueError("No readable evidence. " + header.strip())
    if terms and not any(score for _, score, _ in candidates):
        header += "No search terms matched.\n"
    marker = "Selection truncated.\n"
    room = budget - len(header)
    partial = sum(len(row[2]) for row in candidates) > room
    if partial:
        room -= len(marker)
    selected = []
    for _, _, excerpt in sorted(candidates, key=lambda row: row[:2], reverse=True):
        if len(excerpt) <= room:
            selected.append(excerpt)
            room -= len(excerpt)
    if not selected:
        raise ValueError("Evidence budget too small. Increase it or select fewer files.")
    return header + (marker if partial else "") + "".join(selected)
