"""Isolated retrieval regressions with no external requests."""
import json
from pathlib import Path
from unittest.mock import patch
import unittest

from test_api_security import ApiTestBase, main_module as main
from app import grounding, law_library as law, web_search as web
from app.case_search import case_plan
from app.providers import Completion


def page(host="www.court.gov.cn", name="盗窃案件判决", text="法院判处被告人张某有期徒刑一年。", path="story"):
    return web._rows([{"type": "text", "text": f"Title: {name}\nURL: https://{host}/{path}\nHighlights: {text}"}], 1)[0]


class PlanTests(unittest.TestCase):
    def test_followup_topic_and_boundaries(self):
        history = [{"role": "user", "content": "私人名字 13800000000 请找一个盗窃案例"}]
        for question in ("再找一个不同的", "再给我一个", "有没有类似的案例", "再来一个不一样的"):
            plan = case_plan(question, history)
            self.assertTrue(plan.more, question)
            for q in plan.searches(question):
                self.assertIn("盗窃", q)
                self.assertNotIn("私人", q)
                self.assertNotIn("138", q)
        self.assertEqual(case_plan("给我一个离婚案例", history).topic, "离婚")
        for prior in ([], history + [dict(role="user", content="写一首诗")]):
            self.assertEqual(case_plan("再找一个不同的", prior).searches("再找一个不同的"), [])

    def test_authority_relevance_and_duplicates(self):
        blog = page("court.gov.cn.fake.org", "盗窃案报道", "被告人李某因盗窃被判刑")
        wrong = page("www.spp.gov.cn", "疫情通告", "世卫组织发布通告")
        official = page()
        mirror = page("other.org", "盗窃案件转载", official.text)
        self.assertEqual(web.rank_results([blog, wrong, mirror, official], case_plan("找盗窃案例")), [official, blog])
        self.assertGreater(web.authority("https://flk.npc.gov.cn/a"), web.authority("https://example.org/gov.cn"))
        self.assertEqual(web.rank_results([official], case_plan("大学校园盗窃案例")), [])

    def test_valid_index_but_mismatched_document(self):
        rows = [page(name="指导案例27号"), page(name="指导案例225号")]
        self.assertTrue(grounding.unsupported("指导案例27号【证据2】", rows, True))
        self.assertFalse(grounding.unsupported("指导案例27号【证据1】", rows, True))

    def test_law_and_web_budget_preserves_single_case(self):
        plan = case_plan("请结合正当防卫案例和刑法第二十条")
        local = [law.RetrievedChunk("guiding-cases/guiding-225/facts/0", "guiding-cases/guiding-225",
                "指导性案例225号 · 江某某正当防卫案", "案情", .8, document_type="case", knowledge_scope="library"),
                law.RetrievedChunk("laws/criminal-law/art", "laws/criminal-law", "刑法", "条文", 1,
                document_type="law", knowledge_scope="library")]
        remote = [page(name="指导案例225号")]
        self.assertEqual(web.combine(local, remote, 2, plan), local)
        self.assertEqual(web.combine(local, remote, 3, plan), local + remote)

    def test_guard_rejects_unsupported_references(self):
        rows = [page()]
        plan = case_plan("请找一个盗窃案例")
        valid = "被告人张某被判处有期徒刑一年。【证据1】"
        self.assertEqual(grounding.checked_answer(valid, rows, plan), valid)
        for claim in ("【证据2】", "指导案例987号", "《刑法》第二十条", "案名：张三抢劫案",
                      "案号（2023）粤01刑初123号", "https://example.org/false",
                      "被告人李某被判处有期徒刑三年", "教学假设案例", "张某盗窃80000元"):
            checked = grounding.checked_answer(claim, rows, plan)
            self.assertNotIn(claim, checked)
            self.assertIn(rows[0].text, checked)
        self.assertNotIn("教学假设", grounding.checked_answer("教学假设", [], plan))


class ConversationTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        # Exercise the legacy on-demand path with isolated download fixtures.
        self.enterContext(patch("app.case_index.INDEX", Path(self.temp_dir.name) / "absent.sqlite"))
        self.auth = {"Authorization": "Bearer " + self.register_and_login("case-planner")}
        self.cid = self.client.post("/api/conversations", headers=self.auth, json={}).json()["conversation_id"]
        self.generate = self.enterContext(patch.object(main, "generate", return_value=("说明【证据1】", "mock")))

    def ask(self, question, stream=False, **extra):
        r = self.client.post("/api/chat" + ("?stream=true" if stream else ""), headers=self.auth, json={
            "conversation_id": self.cid, "messages": [{"role": "user", "content": question}],
            "use_web_search": True, "use_law_library": False, **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return [json.loads(line) for line in r.text.splitlines() if line] if stream else r.json()

    def test_four_turns_without_case_switch_on_verdict(self):
        first = page()
        second = page(name="另一起盗窃案", path="second", text="被告人王某盗窃案判决。")
        campus = page(name="高校宿舍盗窃案", path="campus", text="法院审理了一起大学校园盗窃案，判处拘役。")
        with patch.object(web, "search", return_value=([first, second, campus], "")) as search:
            for q, expected in [("请找一个盗窃案例", first), ("再找一个不同的", second),
                                ("有没有发生在大学校园里的？", campus), ("法院最后是怎么判的？", campus)]:
                row, = self.ask(q)["evidence"]
                self.assertEqual(row["source"], expected.source)
            self.assertEqual(search.await_count, 3)
            self.assertIn("大学校园", search.await_args.args[0])
            self.assertIn("沿用上轮", row["location"])
            self.assertEqual(self.ask("法院怎么判的？", use_web_search=False)["evidence"], [])

    def test_no_match_and_limited_provider(self):
        wrong = page(name="疫情报告", text="疫情通报")
        with patch.object(web, "search", side_effect=[([wrong], ""), ([], "Exa 搜索达到频率或额度限制")]) as search:
            result = self.ask("请查找猥亵案的真实案例")
            self.assertEqual(result["evidence"], [])
            self.assertIn("没有找到", result["answer"])
            self.assertIn("额度", result["library_notice"])
            self.assertIn("site:gov.cn", search.await_args.args[0])
            self.generate.assert_not_called()

    def test_one_case_sections_and_limit(self):
        def fixture(key):
            return dict(id=key.split("/")[1], title=law.catalog()[key][0], gist=["要点"],
                        facts=["第一段", "第二段"], result=["裁判结果原文"], reasoning=["理由原文"])
        with patch.object(law, "download", side_effect=fixture):
            for k in (1, 2, 3):
                rows = self.ask("请找一个正当防卫案例", use_web_search=False, use_law_library=True, top_k=k)["evidence"]
                self.assertEqual(len(rows), k)
                self.assertEqual(len({row["doc_id"] for row in rows}), 1)
                text = " ".join(row["text"] for row in rows)
                for part in ("第一段", "第二段", "裁判结果原文", "理由原文"):
                    self.assertIn(part, text)
            self.assertTrue(rows[0]["location"].startswith("基本案情"))

    def test_stream_does_not_leak_unverified_answer(self):
        async def generate(**kw):
            await kw["on_delta"]("虚假案情【证据99】")
            return Completion("虚假案情【证据99】", "mock")
        with patch.object(web, "search", return_value=([page()], "")), patch.object(main, "stream_answer", generate):
            events = self.ask("请给我一个盗窃案例", stream=True)
        self.assertNotIn("虚假案情", str(events))
        output = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertEqual(output, events[-1]["answer"])
        saved = self.client.get("/api/conversations/" + self.cid, headers=self.auth).json()["messages"][-1]
        self.assertEqual(saved["content"], output)
        self.assertIn("原文摘录", output)

    def test_progress_concurrent_search_and_saved_sources(self):
        async def generate(**kw):
            await kw["on_delta"]("结果【证据1】")
            return Completion("结果【证据1】", "mock")
        with patch.object(web, "search", return_value=([page()], "")), patch.object(main, "stream_answer", generate):
            events = self.ask("请找一个盗窃案例", stream=True, stream_progress=True)
        steps = [(e["stage"], e["state"]) for e in events if e["type"] == "progress"]
        for stage in ("local", "web", "generation", "check"):
            self.assertLess(steps.index((stage, "running")), steps.index((stage, "done")))
        self.assertLess(steps.index(("web", "done")), steps.index(("selection", "done")))
        self.assertNotIn(("library", "running"), steps)
        self.assertEqual(events[-1]["type"], "done")
        self.assertTrue(events[-1]["evidence"][0]["retrieved_at"])
        self.assertEqual(events[-3]["stage"], "check")
        self.assertEqual(events[-2]["type"], "delta")
        stored = self.client.get("/api/conversations/" + self.cid, headers=self.auth).json()
        self.assertEqual(stored["messages"][-1]["evidence"], events[-1]["evidence"])

    def test_progress_reports_limits_and_skips_generation_when_missing(self):
        with patch.object(web, "search", return_value=([], "搜索达到额度限制")):
            events = self.ask("找一个盗窃案例", stream=True, stream_progress=True)
        steps = {e["stage"]: e for e in events if e["type"] == "progress"}
        self.assertEqual(steps["web"]["state"], "notice")
        self.assertIn("额度", steps["web"]["label"])
        self.assertNotIn("generation", steps)
        self.assertEqual(steps["check"]["state"], "notice")
        self.assertEqual(events[-1]["evidence"], [])

    def test_preview_stops_at_invalid_paragraph_and_final_replaces_it(self):
        parts = ["首段【证据1】。\n", "\n虚假案情【证据99】。\n\n", "后文\n\n"]
        async def generate(**kw):
            for part in parts:
                await kw["on_delta"](part)
            return Completion("".join(parts), "mock")
        with patch.object(web, "search", return_value=([page()], "")), patch.object(main, "stream_answer", generate):
            events = self.ask("请找一个盗窃案例", stream=True, stream_progress=True, stream_preview=True)
        self.assertEqual([e["text"] for e in events if e["type"] == "preview"], ["首段【证据1】。\n\n"])
        self.assertNotIn("虚假案情", str(events))
        self.assertIn("原文摘录", events[-1]["answer"])
        self.assertEqual(events[-2]["text"], events[-1]["answer"])
        saved = self.client.get("/api/conversations/" + self.cid, headers=self.auth).json()["messages"][-1]
        self.assertEqual(saved["content"], events[-1]["answer"])
