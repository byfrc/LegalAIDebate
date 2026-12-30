from unittest.mock import patch
from io import BytesIO
from zipfile import ZipFile

from test_api_security import ApiTestBase, settings
from app import chat_documents as docs, main
from app.conversation_store import get_conn


class ChatDocuments(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.auth = {"Authorization": "Bearer "+self.register_and_login("doc-owner")}
        self.cid = self.new()
        self.generate = self.enterContext(patch.object(main, "generate", return_value=("成功", "alias")))

    def new(self, auth=None):
        return self.client.post("/api/conversations", headers=auth or self.auth, json={}).json()["conversation_id"]

    def upload(self, name="合同.txt", body="机密示例-739", auth=None):
        return self.client.post("/api/conversations/"+self.cid+"/documents", headers=auth or self.auth,
                                files={"file":(name,body.encode() if isinstance(body,str) else body)})

    def ask(self, ids, question="", auth=None, cid=None, **extra):
        return self.client.post("/api/chat", headers=auth or self.auth, json={
            "conversation_id":cid or self.cid,"use_rag":False, "messages":[
                {"role":"user","content":question,"document_ids":ids}],**extra})

    def prompt(self):
        return self.generate.await_args.kwargs["messages"][-1]["content"]

    def test_ownership_draft_and_reuse(self):
        other = {"Authorization": "Bearer "+self.register_and_login("doc-guest")}
        self.assertEqual(self.upload(auth=other).status_code,404)
        key = self.upload().json()["document_id"]
        self.assertEqual(self.ask([key],cid=self.new()).status_code,422)
        self.assertEqual(self.ask([key],auth=other,cid=self.new(other)).status_code,422)
        self.assertEqual(self.client.delete("/api/documents/"+key,headers=other).status_code,404)
        self.assertEqual(self.ask([key,key]).status_code,422)
        self.assertEqual(self.ask([key]).status_code,200)
        self.assertIn("机密示例-739", self.prompt())
        self.assertEqual(self.ask([key]).status_code,422)
        self.assertEqual(self.client.delete("/api/documents/"+key,headers=self.auth).status_code,404)
        detail = self.client.get("/api/conversations/"+self.cid,headers=self.auth)
        self.assertNotIn("机密示例-739",detail.text)
        self.assertEqual(detail.json()["messages"][0]["documents"][0]["name"],"合同.txt")
        self.assertEqual(self.ask([], "文件中的代号呢？").status_code,200)
        self.assertIn("机密示例-739",self.prompt())
        self.assertEqual(self.ask([], "请解释",cid=self.new()).status_code,200)
        self.assertNotIn("机密示例-739",self.prompt())
        self.client.delete("/api/conversations/"+self.cid,headers=self.auth).raise_for_status()
        with get_conn(settings.conversation_db_path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_documents").fetchone()[0],0)

    def test_failure_retry_delete_expiry_and_limits(self):
        key = self.upload().json()["document_id"]
        self.generate.side_effect = RuntimeError()
        self.assertEqual(self.ask([key]).status_code,502)
        self.generate.side_effect = None
        self.assertEqual(self.ask([key]).status_code,200)
        spare = self.upload().json()["document_id"]
        self.client.delete("/api/documents/"+spare,headers=self.auth).raise_for_status()
        self.assertEqual(self.ask([spare]).status_code,422)
        stale = self.upload().json()["document_id"]
        with get_conn(settings.conversation_db_path) as db:
            db.execute("UPDATE chat_documents SET created=0 WHERE document_id=?", (stale,))
        self.assertEqual(self.ask([stale]).status_code,422)
        for name, raw in [("bad.docx",b"bad"),("sample.exe",b"MZ"),("empty.txt",b"  "),
                          ("data.csv",b"\0"),("too-long.md","a"*(docs.MAX_TEXT+1))]:
            self.assertEqual(self.upload(name,raw).status_code,422)
        self.assertEqual(self.upload("large.pdf",b"x"*(docs.MAX_BYTES+1)).status_code,413)

    def test_office_and_long_context(self):
        buf=BytesIO()
        with ZipFile(buf,"w") as archive:
            archive.writestr("word/document.xml",'<document><p><t>归档示例</t></p></document>')
        ids=[self.upload("示例.docx",buf.getvalue()).json()["document_id"],
             self.upload("记录.txt","正文"*6000+"票据编号：CX-786"+"尾段"*5000).json()["document_id"]]
        result=self.ask(ids,"文件中的票据编号是什么？",use_rag=True,use_web_search=True)
        self.assertIn("摘录",result.json()["library_notice"])
        self.assertIn("归档示例",self.prompt())
        self.assertIn("CX-786",self.prompt())
        self.assertLess(len(self.prompt()),6400)

    def test_cloud_and_search_boundaries(self):
        key = self.upload().json()["document_id"]
        cloud = dict(handle="x"*32,provider="qwen",confirmed=True)
        with patch.object(main.personal_api,"resolve",return_value=settings):
            self.assertEqual(self.ask([key],cloud=cloud).status_code,422)
            self.assertEqual(self.ask([key],cloud=dict(cloud,documents=True)).status_code,200)
            for history, consent in [(True,False),(False,True),(True,True)]:
                self.ask([], "请继续",cloud=dict(cloud,history=history,documents=consent)).raise_for_status()
                self.assertEqual("机密示例-739" in self.prompt(),history and consent)
        with patch.object(main.web_search,"planned_search",return_value=([],"")) as web:
            self.ask([], "分析文件中的案例",use_web_search=True,use_rag=True).raise_for_status()
            web.assert_not_awaited()
            self.assertIn("机密示例-739",self.prompt())
            self.ask([], "联网查询近期报道",use_web_search=True,use_rag=True).raise_for_status()
            web.assert_awaited_once()
            self.assertNotIn("机密示例",str(web.await_args))
