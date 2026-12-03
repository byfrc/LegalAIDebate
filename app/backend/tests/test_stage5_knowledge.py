from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app.rag import HybridRAGEngine

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "law_knowledge"


class StageFiveKnowledgeTests(unittest.TestCase):
    def test_empty_knowledge_startup_without_numeric_libraries(self) -> None:
        # Run in a fresh interpreter; other tests import NumPy for real retrieval.
        code = """
import sys
from pathlib import Path
sys.modules.update({name: None for name in ('numpy', 'sklearn', 'joblib', 'scipy')})
from app.rag import HybridRAGEngine
root = Path(sys.argv[1])
for _ in range(2):
    engine = HybridRAGEngine(root, root / 'index.joblib')
    assert engine.status() == (0, 0, [])
    assert engine.retrieve('debate', 3) == []
"""
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, "-c", code, directory],
                           cwd=FIXTURES.parents[2], check=True, timeout=15)

    def test_fixed_corpus_retrieval_and_source_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            knowledge = root / "knowledge"
            knowledge.mkdir()
            for source in FIXTURES.glob("*.md"):
                if source.name != "README.md":
                    shutil.copy2(source, knowledge / source.name)
            shutil.copy2(FIXTURES / "catalog.json", knowledge / "catalog.json")
            rag = HybridRAGEngine(knowledge, root / "index.joblib", ocr_mode="false")
            self.assertEqual(rag.status()[:2], (2, 2))
            for case in json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8")):
                with self.subTest(query=case["query"]):
                    found = rag.retrieve(case["query"], 1)
                    if case["expected_source"] is None:
                        self.assertEqual(found, [])
                        self.assertIn("无可用", rag.format_evidence(found))
                        continue
                    self.assertEqual(found[0].source_file, case["expected_source"])
                    self.assertIn(case["expected_phrase"], found[0].text)
                    self.assertEqual(found[0].jurisdiction, "中华人民共和国")
                    self.assertEqual(found[0].source, "项目教学测试资料（自编）")
                    self.assertIn("资料日期", found[0].effective_date)
                    formatted = rag.format_evidence(found)
                    self.assertIn(found[0].source_file, formatted)
                    self.assertIn("法域：中华人民共和国", formatted)

            # Metadata edits take effect without changing the vector index.
            catalog = json.loads((knowledge / "catalog.json").read_text(encoding="utf-8"))
            catalog["01_proportionality.md"]["source"] = "复核后的教学资料"
            (knowledge / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(rag.retrieve("适当性 必要性", 1)[0].source, "复核后的教学资料")
            (knowledge / "catalog.json").unlink()
            self.assertIsNone(rag.retrieve("适当性 必要性", 1)[0].source)
            self.assertIn("检索命中不证明", rag.format_evidence(rag.retrieve("适当性 必要性", 1)))
            self.assertEqual(rag.retrieve("案例编号 银河航海引擎 ZX-999", 1), [])
            # Old cached indexes may contain metadata copied into chunks.
            # Removing catalog.json must not revive it after process restart.
            reloaded = HybridRAGEngine(knowledge, root / "index.joblib", ocr_mode="false")
            self.assertIsNone(reloaded.retrieve("适当性 必要性", 1)[0].source)
