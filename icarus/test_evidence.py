"""Offline reader tests. All evidence is synthetic and temporary."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

if __package__:
    from . import evidence
else:
    import evidence


def write_pdf(path, pages, encrypted=False):
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    for text in pages:
        page = writer.add_blank_page(400, 300)
        if text:
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F"): font}),
            })
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F 14 Tf 36 240 Td ({text}) Tj ET".encode("ascii"))
            page[NameObject("/Contents")] = stream
    if encrypted:
        writer.encrypt("fixture")
    writer.write(path)
    return path


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))

    def file(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_source_lines_and_inert_code(self):
        md = self.file("notes.md", "\ufeff\r\n\r\nQ1 café\r\n\r\nRevenue\r\n")
        code = self.file("fixture.py", "raise AssertionError('do not run')\n[S1 L1-L1]")
        result = evidence.select_evidence([md, code], "revenue")
        self.assertIn('S1 = "notes.md"', result)
        self.assertIn("[S1 L3-L5]\n> Q1 café\n> Revenue", result)
        self.assertIn("[S2 L1-L2]\n> raise AssertionError", result)
        self.assertIn("\n> [S1 L1-L1]", result)

    def test_html_excludes_scripts_and_attributes(self):
        page = self.file("fixture.html", """<script>excluded()</script>
<style>excluded</style>
<p onclick="excluded()">Café &amp; <b>tea</b></p>
<a href="https://example.invalid/excluded">Tasting</a>
<template><script>excluded</script>excluded</template>""")
        result = evidence.select_evidence([page], "tea")
        self.assertIn("[S1 L3-L4]", result)
        self.assertIn("Café & tea", result)
        self.assertNotIn("excluded", result)

    def test_pdf_pages_and_gaps(self):
        pdf = write_pdf(self.root / "demo.pdf", ["Introduction", "Orchid costs", "", "Appendix"])
        with patch.object(evidence, "PAGE_LIMIT", 3):
            result = evidence.select_evidence([pdf], "orchid")
        self.assertIn("[S1 p. 2]\n> Orchid costs", result)
        self.assertLess(result.index("[S1 p. 2]"), result.index("[S1 p. 1]"))
        self.assertIn("no extractable text on pages 3", result)
        self.assertIn("truncated to 3 of 4 pages", result)
        self.assertNotIn("Appendix", result)

    def test_unreadable_files_do_not_hide_other_sources(self):
        blank = write_pdf(self.root / "blank.pdf", [""])
        locked = write_pdf(self.root / "locked.pdf", ["Secret fixture"], encrypted=True)
        invalid = self.file("bad.txt", "binary\0file")
        empty = self.file("empty.md", "")
        good = self.file("good.txt", "Useful")
        result = evidence.select_evidence([blank, locked, invalid, empty, self.root / "missing", good], "word")
        for marker in ("no OCR", "encrypted", "binary", "no extractable text",
                       "file unavailable", "[S6 L1-L1]", "No search terms matched"):
            self.assertIn(marker, result)
        self.assertNotIn("Secret fixture", result)
        with self.assertRaisesRegex(ValueError, "No readable evidence"):
            evidence.select_evidence([empty, blank], "query")

    def test_budget_and_relevant_coverage(self):
        first = self.file("a.txt", "context\n" * 700 + "zebra habitat found\n" * 160)
        second = self.file("b.txt", "other\n" * 800 + "zebra migration")
        result = evidence.select_evidence([first, second], "ZEBRA habitat", budget=850)
        self.assertLessEqual(len(result), 850)
        self.assertIn("zebra habitat", result)
        self.assertIn("zebra migration", result)
        self.assertIn("Selection truncated", result)
        self.assertEqual(result, evidence.select_evidence([first, second], "ZEBRA habitat", 850))

    def test_byte_caps_and_long_lines(self):
        code = self.file("long.js", "x" * 2000 + " unique term " + "x" * 2000)
        result = evidence.select_evidence([code], "unique", 500)
        self.assertIn("unique term", result)
        self.assertLessEqual(len(result), 500)
        tiny = self.file("text.txt", "1234éignored")
        pdf = self.file("large.pdf", "ignored")
        with patch.object(evidence, "TEXT_LIMIT", 5), patch.object(evidence, "PDF_LIMIT", 5):
            result = evidence.select_evidence([tiny, pdf], "")
        self.assertIn("1234", result)
        self.assertIn("truncated", result)
        self.assertIn("PDF exceeds", result)
        self.assertNotIn("ignored", result)

    def test_small_budget_preserves_matching_lines_and_words(self):
        lines = self.file("a.txt", "a\n" * 8000 + "matched the target\n" + "b\n" * 200)
        long_line = self.file("b.txt", "a " * 399 + "keyword" + " b" * 300)
        for budget in (160, 400, 800, 1600):
            for path, query in ((lines, "target"), (long_line, "keyword")):
                result = evidence.select_evidence([path], query, budget)
                self.assertLessEqual(len(result), budget)
                self.assertIn(query, result)

    def test_damaged_pdf_does_not_log_source_content(self):
        invalid = self.file("broken.pdf", "private fixture content")
        with self.assertNoLogs("pypdf"), self.assertRaisesRegex(ValueError, "unreadable PDF"):
            evidence.select_evidence([invalid], "")

    def test_limits(self):
        for files, budget in (([], 500), ([self.root] * 17, 500), ([self.root], 5)):
            with self.assertRaises(ValueError):
                evidence.select_evidence(files, "", budget)


if __name__ == "__main__":
    unittest.main()
