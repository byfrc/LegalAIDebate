# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

desktop = Path(SPECPATH)
a = Analysis([str(desktop / "server.py")], pathex=[str(desktop.parent / "backend")],
             datas=collect_data_files("pptx") + [(str(desktop.parent / "backend/app/law_titles.json"), "app")], hiddenimports=["uvicorn.loops.asyncio",
             "uvicorn.protocols.http.h11_impl", "uvicorn.lifespan.on"], excludes=["pytest", "tkinter"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="DebateBackend",
          console=True, target_arch="arm64", upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="DebateBackend", upx=False)
app = BUNDLE(coll, name="LegalAIDebate.app", bundle_identifier="cn.legalaidebate.desktop")
