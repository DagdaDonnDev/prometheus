"""Reading scanned books (core/library/ocr) — skipped where text recognition isn't installed."""

import tempfile
import unittest
from pathlib import Path

from core.library import ocr


@unittest.skipUnless(ocr.available(), "rapidocr_onnxruntime not installed")
class TestOCR(unittest.TestCase):
    def test_a_scanned_page_is_read(self):
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor, QFont
        app = QGuiApplication.instance() or QGuiApplication([])
        img = QImage(1240, 900, QImage.Format_RGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        f = QFont("DejaVu Serif")
        f.setPixelSize(40)
        p.setFont(f)
        p.setPen(QColor("black"))
        for i, line in enumerate(["Bring water to a rolling boil", "for one minute before drinking."]):
            p.drawText(120, 200 + i * 70, line)
        p.end()
        with tempfile.TemporaryDirectory() as d:
            png, pdf = Path(d) / "page.png", Path(d) / "book.pdf"
            img.save(str(png))
            doc = fitz.open()
            doc.new_page(width=595, height=430).insert_image(fitz.Rect(0, 0, 595, 430), filename=str(png))
            doc.save(str(pdf))
            self.assertEqual(fitz.open(str(pdf))[0].get_text().strip(), "")       # no text layer
            seen = []
            pages = ocr.read_pdf(pdf, lambda page, total: seen.append((page, total)))
        self.assertEqual(seen, [(1, 1)])
        text = pages[0][1].lower()
        self.assertIn("rolling boil", text)
        self.assertIn("before drinking", text)
        self.assertLess(text.index("rolling"), text.index("drinking"))            # reading order


if __name__ == "__main__":
    unittest.main()
