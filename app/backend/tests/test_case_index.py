"""Offline regression against the installed public corpus, with no chat provider."""
from contextlib import closing
import json
import sqlite3
from unittest.mock import patch
import zlib

from test_api_security import ApiTestBase
from app import case_index, law_library as law, web_search
from app.case_search import case_plan


# Expected first hit. None means abstain, not "any document".
QUERIES = [
    ("找一个被同学围殴后还手的案例", 225),
    ("找一个跳过房产经纪人私下签约的案例", 1),
    ("找一个银行卡还在身上钱却被别人刷走的案例", 169),
    ("找一个外卖小哥算不算平台员工的案例", 238),
    ("找一个因网费不够去抢手机的案例", 14),
    ("找一个校园霸凌的案例", 225),
    ("找一个学生被欺负还手最后无罪的案例", 225),
    ("找一个涉及禁止令的案例", 14),
    ("找一个盗窃案例", 27),
    ("指导案例144号", 144),
    ("找一个公报案例提单侵权", "gazette-cases/gazette-2003-02-a0e672b9"),
    ("找一个火星移民的案例", None),
    ("找一个在超市自助结账时故意少扫码的案例", None),
    ("找一个不构成盗窃罪的案例", None),
    ("找一个在学校里发生的盗窃案例", None),
]


class IndexTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.auth = {"Authorization": "Bearer " + self.register_and_login("offline-reader")}
        self.enterContext(patch.object(law, "download", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch.object(web_search, "search", side_effect=AssertionError("unexpected network")))

    def test_all_public_documents(self):
        with closing(sqlite3.connect(case_index.INDEX.as_uri()+"?mode=ro", uri=True)) as db:
            docs = db.execute("SELECT key,data,vectors FROM docs").fetchall()
            self.assertEqual({d[0] for d in docs}, {k for k in law.catalog() if not k.startswith("laws/")})
            self.assertEqual(len(docs), db.execute("SELECT count(*) FROM search").fetchone()[0])
            rank = db.execute("SELECT bm25(search) FROM search WHERE search MATCH '止令' LIMIT 1").fetchone()
            self.assertLess(rank[0], 0)
            for key, data, vectors in docs:
                self.assertTrue(law.valid(json.loads(zlib.decompress(data)), key))
                self.assertEqual(len(vectors), 2*512*4)

    def test_top_hit_and_abstentions(self):
        baseline = hybrid = 0
        for question, target in QUERIES:
            with self.subTest(question=question):
                expected = f"guiding-cases/guiding-{target}" if isinstance(target, int) else target
                plan = case_plan(question)
                keys = law.select(plan.local, False)
                docs, mode = case_index.retrieve(plan.local, plan, keys, ())
                self.assertNotIn("不可用", mode)
                actual = next(iter(docs), None)
                baseline += (keys or [None])[0] == expected
                hybrid += actual == expected
                self.assertEqual(expected, actual)
        print(f"Case regression (top 1 or abstention): catalogue {baseline}/{len(QUERIES)}, hybrid {hybrid}/{len(QUERIES)}")

    def test_manual_fulltext_without_vector_runtime(self):
        with patch.object(case_index, "embed", side_effect=ImportError):
            result = self.client.post("/api/knowledge/library/search", headers=self.auth,
                                      json={"query": "禁止令"}).json()
        self.assertEqual(result["evidence"][0]["doc_id"], "guiding-cases/guiding-14")
        self.assertIn("不可用", result["evidence"][0]["source"])

    def test_refine_and_switch(self):
        self.enterContext(patch("app.main.generate", return_value=("资料见【证据1】", "mock")))
        cid = self.client.post("/api/conversations", headers=self.auth, json={}).json()["conversation_id"]
        def ask(question, **options):
            response = self.client.post("/api/chat", headers=self.auth, json={
                "conversation_id": cid, "messages": [{"role": "user", "content": question}],
                "use_web_search": False, "use_law_library": True, **options})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()
        self.assertTrue(ask("找一个抢劫案例")["evidence"])
        result = ask("最好是未成年人实施的，而且最后没有判处实刑。")
        self.assertEqual({r["doc_id"] for r in result["evidence"]}, {"guiding-cases/guiding-14"})
        self.assertIn("缓刑", str(result["evidence"]))
        result = ask("再找一个类似的，但是涉及共同犯罪的。")
        self.assertEqual(result["evidence"], [])
        for label in ("抢劫", "未成年人", "未判实刑", "共同犯罪"):
            self.assertIn(label, result["answer"])
        with patch.object(case_index, "retrieve", side_effect=AssertionError("library disabled")):
            self.assertEqual(ask("找一个盗窃案例", use_law_library=False)["evidence"], [])

    def test_no_subject_drift_or_private_web_terms(self):
        history = [{"role": "user", "content": text} for text in (
            "私人姓名13800000000请找一个盗窃案例", "有没有发生在学校里的？", "最好是未成年人实施的，而且最后没有判处实刑。")]
        plan = case_plan("再找一个类似的，但是涉及共同犯罪的。", history)
        self.assertEqual(plan.topic, "盗窃")
        self.assertEqual(set(plan.filters), {"校园", "未成年人", "未判实刑", "共同犯罪"})
        self.assertNotIn("138", str(plan.searches("再找一个")))
        self.assertFalse(plan.matches_scene("学校被害人时年14周岁，被告人实施共同犯罪判处缓刑"))
