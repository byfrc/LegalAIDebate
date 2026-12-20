"""Portable, data-only Agent packages. Never extract archive paths to disk."""
import hashlib
import io
import json
import re
import stat
import struct
import unicodedata
import zipfile
import zlib
from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from .agent_spec import AgentSpec
from .document_parser import SUPPORTED_DOCUMENT_SUFFIXES
from .image_attachments import MAX_IMAGE_BYTES, MAX_PIXELS
from .workspace_capabilities import CAPABILITY_REGISTRY

MB = 1024 * 1024
MAX_PACKAGE = 64 * MB
MAX_DOCS = 32
ROOT = "assets/legalai/"
MANIFEST = ROOT + "manifest.json"
CONFIG = ROOT + "agent.json"
BACKGROUND = ROOT + "images/background.jpg"
DOCS = ROOT + "knowledge/"
SKILL = "SKILL.md"


class PackageError(ValueError):
    pass


class Resource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(max_length=300)
    kind: Literal["instructions", "config", "background", "document"]
    size: int = Field(ge=1, le=MAX_PACKAGE)
    sha256: str = Field(pattern="^[0-9a-f]{64}$")


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    format: Literal["legalai-agent"]
    version: Literal[1]
    source_version: int = Field(ge=1, le=2147483647)
    subject: str = Field(max_length=64)
    config: Literal["assets/legalai/agent.json"]
    background: Literal["assets/legalai/images/background.jpg"] | None
    resources: list[Resource] = Field(max_length=MAX_DOCS + 3)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def document_name(name):
    # A single component, also safe on case-insensitive Windows and macOS volumes.
    if (not name or name.startswith(".") or name != name.strip()
            or len(name.encode()) > 180 or re.search(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]', name)
            or re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])", name.split(".")[0].rstrip())
            or Path(name).suffix.lower() not in SUPPORTED_DOCUMENT_SUFFIXES):
        raise PackageError("资料文件名或类型不受支持，请使用可跨平台的文件名。")
    return unicodedata.normalize("NFC", name).casefold()


def _kind(path):
    return {SKILL: "instructions", CONFIG: "config", BACKGROUND: "background"}.get(path, "document")


def describe(spec, subject, version):
    workspace = spec.workspace
    return dict(spec=spec.model_dump(), subject=subject, source_version=version,
                permissions=sorted({CAPABILITY_REGISTRY[a.kind].label for a in workspace.actions})
                if workspace else [])


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()


def _check_slides(documents):
    # PPTX files contain a second compressed archive read by the Office parser.
    expanded = 0
    for name, data in documents.items():
        if name.lower().endswith(".pptx"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as slides:
                    items = slides.infolist()
                    expanded += sum(item.file_size for item in items)
                    if len(items) > 8192 or expanded > 256 * MB:
                        raise PackageError("演示文稿内部文件过多或解压后超过 256 MB。")
            except zipfile.BadZipFile as exc:
                raise PackageError("演示文稿损坏，请检查 PPTX 附件。") from exc


def pack(spec, subject, version, documents, background):
    _check_slides(documents)
    skill = f"# {spec.name}\n\n{spec.description}\n\n{spec.role}\n\n{spec.instructions}\n"
    parts = {SKILL: skill.encode(), CONFIG: encode(spec.model_dump())}
    if background:
        parts[BACKGROUND] = background
    for name, data in sorted(documents.items()):
        parts[DOCS + name] = data
    parts[MANIFEST] = encode(dict(
        format="legalai-agent", version=1, subject=subject, source_version=version,
        config=CONFIG, background=BACKGROUND if background else None,
        resources=[dict(path=k, kind=_kind(k), size=len(v), sha256=digest(v)) for k, v in parts.items()]))
    if sum(map(len, parts.values())) > MAX_PACKAGE or len(parts[CONFIG]) > MB:
        raise PackageError("分享内容过大，请减少资料或精简配置。")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for path, data in parts.items():
            # Fixed timestamps make identical exports reusable on retry.
            archive.writestr(zipfile.ZipInfo(path), data, compress_type=zipfile.ZIP_DEFLATED)
    if out.tell() > MAX_PACKAGE:
        raise PackageError("分享包超过 64 MB。")
    return out.getvalue()


def unpack(data, document_limit):
    try:
        # This format uses a single, ordinary ZIP with no comment or ZIP64 records.
        # Cap metadata before ZipFile constructs an object for each member.
        if len(data) < 22 or data[-22:-18] != b"PK\x05\x06" or data[-2:] != b"\x00\x00":
            raise PackageError("请选择完整的助教分享 ZIP 文件。")
        count, directory_size = struct.unpack_from("<HI", data, len(data) - 12)
        if count > MAX_DOCS + 4 or directory_size > 65536:
            raise PackageError("分享包文件数量或目录大小超限。")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return _read(archive, document_limit)
    except PackageError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OverflowError,
            OSError, EOFError, struct.error, zipfile.BadZipFile, zlib.error, Image.DecompressionBombError) as exc:
        raise PackageError("分享包损坏，或助教配置和工作台能力不兼容。") from exc


def _read(archive, document_limit):
    entries = archive.infolist()
    if len(entries) > MAX_DOCS + 4 or sum(i.file_size for i in entries) > MAX_PACKAGE:
        raise PackageError("文件数量或解压大小超过限制。")
    seen, names = set(), set()
    for item in entries:
        path = item.filename
        if (item.orig_filename != path or path in names or item.flag_bits & 1
                or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise PackageError("分享包含重复、加密或不支持的文件。")
        names.add(path)
        if path.startswith(DOCS):
            key = document_name(path[len(DOCS):])
            if key in seen or len(seen) >= MAX_DOCS:
                raise PackageError("资料重名或超过 32 份。")
            seen.add(key)
            limit = document_limit
        elif path in (MANIFEST, CONFIG, SKILL, BACKGROUND):
            limit = MAX_IMAGE_BYTES if path == BACKGROUND else MB
        else:
            raise PackageError("分享包包含未授权的路径。")
        if not 0 < item.file_size <= limit:
            raise PackageError("分享包内存在空文件或过大的文件。")

    raw = json.loads(archive.read(MANIFEST).decode())
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != 1:
        raise PackageError("不支持此分享包版本，请更新应用。")
    manifest = Manifest.model_validate(raw)
    paths = {r.path for r in manifest.resources}
    if (len(paths) != len(manifest.resources) or paths != names - {MANIFEST}
            or not {CONFIG, SKILL} <= paths or bool(manifest.background) != (BACKGROUND in paths)):
        raise PackageError("文件清单与分享内容不一致。")
    parts = {}
    for entry in manifest.resources:
        content = archive.read(entry.path)
        if entry.kind != _kind(entry.path) or len(content) != entry.size or digest(content) != entry.sha256:
            raise PackageError("分享包文件校验失败。")
        parts[entry.path] = content
    spec = AgentSpec.model_validate_json(parts[CONFIG])
    # Reject invalid Unicode/non-finite values in arbitrary capability schemas.
    encode(spec.model_dump())
    if spec.workspace and spec.workspace.background_image_id:
        raise PackageError("不能引用设备上的图片标识。")
    image = parts.get(BACKGROUND)
    if image:
        with Image.open(io.BytesIO(image)) as source:
            if not spec.workspace or source.format != "JPEG" or source.width * source.height > MAX_PIXELS:
                raise PackageError("工作台背景图片无效。")
            source.verify()
    docs = {p[len(DOCS):]: v for p, v in parts.items() if p.startswith(DOCS)}
    _check_slides(docs)
    return manifest, spec, docs, image
