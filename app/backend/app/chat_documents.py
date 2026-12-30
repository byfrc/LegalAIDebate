"""Conversation-scoped text attachments. Never index them in the shared library."""
from __future__ import annotations

from io import BytesIO
import re
import time
from threading import Lock
from uuid import uuid4
from zipfile import ZipFile

from fastapi import HTTPException
from lxml import etree

from .conversation_store import get_conn
from .auth import normalize_username

_PDF_LOCK = Lock()
MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 250_000
FORMATS = {"pdf", "docx", "xlsx", "pptx", "txt", "md", "csv"}


def init_documents(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS chat_documents(
        document_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
        message_id TEXT REFERENCES messages(message_id) ON DELETE CASCADE,
        name TEXT NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS chat_documents_thread ON chat_documents(conversation_id,message_id)")
    cleanup(conn)


def cleanup(conn):
    conn.execute("DELETE FROM chat_documents WHERE message_id IS NULL AND created < ?", (int(time.time())-86400,))


def office_parts(raw, kind):
    with ZipFile(BytesIO(raw)) as archive:
        if len(archive.infolist()) > 3000 or sum(i.file_size for i in archive.infolist()) > 48*1024*1024:
            raise ValueError("Office 文件解压后过大，请拆分。")

        def xml(path):
            parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
            root = etree.fromstring(archive.read(path), parser)
            if root.getroottree().docinfo.doctype:
                raise ValueError("不支持带外部声明的文件。")
            return root

        def text(node):
            return "".join(t.text or "" for t in node.iter("{*}t")).strip()

        if kind == "docx":
            for p in xml("word/document.xml").iter("{*}p"):
                yield text(p)
            return
        if kind == "pptx":
            rels = {r.get("Id"): r.get("Target", "") for r in xml("ppt/_rels/presentation.xml.rels")}
            for i, slide in enumerate(xml("ppt/presentation.xml").iter("{*}sldId"), 1):
                path = rels[slide.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")]
                parts = [text(p) for p in xml("ppt/"+path).iter("{*}p")]
                if any(parts):
                    yield f"第{i}页 " + " ".join(parts)
            return
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            strings = [text(s) for s in xml("xl/sharedStrings.xml").iter("{*}si")]
        targets = {r.get("Id"): r.get("Target", "") for r in xml("xl/_rels/workbook.xml.rels")}
        for sheet in xml("xl/workbook.xml").iter("{*}sheet"):
            path = targets[sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")]
            path = path.lstrip("/") if path.startswith("/") else "xl/" + path
            header = sheet.get("name")
            for row in xml(path).iter("{*}row"):
                cells = []
                row_size = 0
                for cell in row.iter("{*}c"):
                    value = cell.findtext("{*}v") or ""
                    if cell.get("t") == "s":
                        value = strings[int(value)]
                    elif cell.get("t") == "inlineStr":
                        value = text(cell)
                    elif not value and cell.findtext("{*}f"):
                        value = "=" + cell.findtext("{*}f")
                    if value:
                        row_size += len(value)
                        if row_size > MAX_TEXT:
                            raise HTTPException(422, "表格行过长，请拆分后上传。")
                        cells.append(f"{cell.get('r','')}={value}")
                if cells:
                    if header:
                        yield f"工作表 {header}"
                        header = None
                    yield " | ".join(cells)


def parts(raw, kind):
    if kind in {"txt", "md", "csv"}:
        if b"\0" in raw:
            raise ValueError("请使用 UTF-8 或 GB18030 编码的文本。")
        try:
            yield raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            yield raw.decode("gb18030")
    elif kind == "pdf":
        try:
            import pymupdf
        except ImportError:
            import fitz as pymupdf
        if b"%PDF-" not in raw[:1024]:
            raise ValueError("PDF 文件无效。")
        with _PDF_LOCK, pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError("请先解除 PDF 密码保护。")
            if len(doc) > 500:
                raise ValueError("PDF 超过 500 页，请拆分。")
            for i, page in enumerate(doc, 1):
                text = page.get_text().strip()
                if text:
                    yield f"第{i}页\n{text}"
    else:
        yield from office_parts(raw, kind)


def extract(name, raw):
    kind = name.rpartition(".")[2].lower()
    if kind not in FORMATS:
        raise HTTPException(422, "支持 PDF、DOCX、XLSX、PPTX、TXT、MD、CSV。")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "每个附件最大 8 MB。")
    try:
        pieces, size = [], 0
        for part in parts(raw, kind):
            part = part.strip()
            if not part:
                continue
            size += len(part)+1
            if size > MAX_TEXT+1:
                raise HTTPException(422, "文件文字超过 25 万字符，请拆分后上传。")
            pieces.append(part)
    except HTTPException:
        raise
    except Exception as exc:
        reason = str(exc) if type(exc) is ValueError and str(exc).startswith(("请", "PDF", "Office", "不支持")) else "文件损坏、格式不符或无法解析，请重新导出。"
        raise HTTPException(422, reason) from exc
    if not pieces:
        raise HTTPException(422, "未读到文字。扫描件请先做 OCR，或直接上传页面图片。")
    return "\n".join(pieces)


def save(db, cid, owner, filename, raw):
    name = re.sub(r"[\x00-\x1f]", "", re.split(r"[/\\]", filename)[-1])[-180:]
    content = extract(name, raw)
    key = uuid4().hex
    with get_conn(db) as conn:
        conn.execute("BEGIN IMMEDIATE")
        cleanup(conn)
        if not conn.execute("SELECT 1 FROM conversations WHERE conversation_id=? AND username=?",
                            (cid, normalize_username(owner))).fetchone():
            raise HTTPException(404, "会话不存在。")
        count = conn.execute("""SELECT count(*) FROM chat_documents d JOIN conversations c USING(conversation_id)
            WHERE c.username=? AND d.message_id IS NULL""", (normalize_username(owner),)).fetchone()[0]
        if count >= 40:
            raise HTTPException(429, "未发送的文件过多，请先移除部分附件。")
        conn.execute("INSERT INTO chat_documents VALUES(?,?,NULL,?,?,?)", (key,cid,name,content,int(time.time())))
    return {"document_id": key, "name": name, "characters": len(content)}


def remove(db, key, owner):
    with get_conn(db) as conn:
        deleted = conn.execute("""DELETE FROM chat_documents WHERE document_id=? AND message_id IS NULL
            AND conversation_id IN (SELECT conversation_id FROM conversations WHERE username=?)""",
            (key, normalize_username(owner)))
        if not deleted.rowcount:
            raise HTTPException(404, "附件不存在或已发送。")


def bind(conn, cid, ids, message_id):
    for key in ids:
        if not conn.execute("""UPDATE chat_documents SET message_id=? WHERE document_id=? AND
                conversation_id=? AND message_id IS NULL""", (message_id,key,cid)).rowcount:
            raise HTTPException(409, "附件已发送或已失效，请重新添加。")


def context(db, cid, ids, history, question):
    # cid has already been verified against the authenticated account.
    previous = None
    if not ids and history:
        previous = next((m for m in reversed(history) if m.get("documents")), None)
    if not ids and not previous:
        return "", False
    with get_conn(db) as conn:
        if previous:
            docs = conn.execute("SELECT name,body FROM chat_documents WHERE conversation_id=? AND message_id=? ORDER BY rowid",
                                (cid,previous["message_id"])).fetchall()
        else:
            docs = [conn.execute("""SELECT name,body FROM chat_documents WHERE conversation_id=?
                    AND document_id=? AND message_id IS NULL AND created>=?""",
                    (cid,key,int(time.time())-86400)).fetchone() for key in ids]
            if not all(docs):
                raise HTTPException(422, "附件已失效或不属于当前会话，请重新添加。")
    if not docs:
        return "", False
    budget = 6000 // len(docs)
    terms = {question[i:i+2] for i in range(len(question)-1)}
    blocks, partial = [], False
    for name, text in docs:
        if len(text) > budget:
            partial = True
            chunks = [text[j:j+480] for j in range(0,len(text),480)]
            scores = [len(terms.intersection(t[i:i+2] for i in range(len(t)-1))) for t in chunks]
            count = budget // 500
            chosen = {0, len(chunks)-1}
            # Include adjoining material when the answer follows a matching heading.
            for i in sorted(range(len(chunks)), key=lambda i: -scores[i]):
                if len(chosen) >= count:
                    break
                chosen.add(i)
                if scores[i] and i+1 < len(chunks) and len(chosen) < count:
                    chosen.add(i+1)
            text = "".join(("\n…\n" if i and i-1 not in chosen else "") + chunks[i] for i in sorted(chosen))
        blocks.append(f"【文件 {name}】\n{text}")
    return "\n\n".join(blocks), partial
