# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

desktop = Path(SPECPATH)
a = Analysis([str(desktop / "server.py")], pathex=[str(desktop.parent / "backend")],
             datas=[(str(desktop.parent / "backend/case_assets"), "case_assets")] + copy_metadata("keyring") + copy_metadata("quickjs-ng") + collect_data_files("pptx") + [(str(desktop.parent / "backend/app/law_titles.json"), "app"),
             (str(desktop.parent / "backend/app/teaching_assets"), "app/teaching_assets")], hiddenimports=["uvicorn.loops.asyncio",
             "uvicorn.protocols.http.h11_impl", "uvicorn.lifespan.on",
             "keyring.backends.macOS", "keyring.backends.macOS.api"], excludes=["pytest", "tkinter"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="DebateBackend",
          console=True, target_arch="arm64", upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="DebateBackend", upx=False)
app = BUNDLE(coll, name="LegalAIDebate.app", icon=str(desktop / "icons/JiXiaobai.icns"),
             bundle_identifier="cn.legalaidebate.desktop")
