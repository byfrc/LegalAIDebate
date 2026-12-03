from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.document_parser import DocumentParseError, DocumentParser
from app.rag import HybridRAGEngine


class StageFiveDocumentTests(unittest.TestCase):
    def test_txt_md_pdf_pptx_parse_and_keep_locations(self) -> None:
        import fitz
        from pptx import Presentation
        from pptx.util import Inches

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sample.txt").write_text("TXT 测试资料：适当性检查", encoding="utf-8")
            (root / "sample.md").write_text("# MD 测试资料\n必要性检查", encoding="utf-8")
            pdf = fitz.open()
            page = pdf.new_page()
            page.insert_text((50, 50), "PDF source page one")
            pdf.save(root / "sample.pdf")
            pdf.close()
            deck = Presentation()
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            shape = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1))
            shape.text = "PPTX source slide one"
            deck.save(root / "sample.pptx")

            parser = DocumentParser(ocr_mode="false")
            for name, phrase, location in (
                ("sample.txt", "适当性", None),
                ("sample.md", "必要性", None),
                ("sample.pdf", "PDF source", "第 1 页"),
                ("sample.pptx", "PPTX source", "第 1 张幻灯片"),
            ):
                with self.subTest(name=name):
                    sections = parser.parse(root / name)
                    self.assertTrue(sections)
                    self.assertIn(phrase, sections[0].text)
                    self.assertEqual(sections[0].location, location)
            rag = HybridRAGEngine(root, root / "index.joblib", ocr_mode="false")
            self.assertEqual(rag.status()[0], 4)
            self.assertEqual(rag.retrieve("PDF source", 1)[0].location, "第 1 页")
            self.assertEqual(rag.retrieve("PPTX source", 1)[0].location, "第 1 张幻灯片")

    def test_empty_scanned_pdf_requires_ocr_or_gives_clear_empty_result(self) -> None:
        import fitz

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scan.pdf"
            pdf = fitz.open()
            pdf.new_page()
            pdf.save(path)
            pdf.close()
            self.assertEqual(DocumentParser(ocr_mode="false").parse(path), [])
            parser = DocumentParser(ocr_mode="required")
            with patch.object(parser, "_get_ocr_engine", side_effect=DocumentParseError("OCR 不可用")):
                with self.assertRaisesRegex(DocumentParseError, "OCR 不可用"):
                    parser.parse(path)
