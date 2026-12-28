# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the minimal Wakil desktop proof-of-concept exe."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent

hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("langgraph")
    + collect_submodules("langchain_core")
    + collect_submodules("langchain_openai")
    + collect_submodules("pypdf")
    + collect_submodules("python_multipart")
    + collect_submodules("multipart")
)

datas = [
    (str(ROOT / "frontend" / "dist"), "frontend/dist"),
    (str(ROOT / "backend" / "data" / "files"), "backend/data/files"),
    (str(ROOT / "backend" / "data" / "skills"), "backend/data/skills"),
    (str(ROOT / "packaging" / "wakil.ico"), "assets"),
]

a = Analysis(
    [str(ROOT / "desktop.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "pytest_asyncio", "tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Wakil",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "packaging" / "wakil.ico"),
)
