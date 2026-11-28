# PyInstaller spec — one-folder build of the CORVID engine (fast start, no temp extraction).
#   pyinstaller tools/release/corvid-engine.spec --distpath build/engine --workpath build/pyi
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
CORE = os.path.join(ROOT, "core")
sys.path.insert(0, CORE)
from corvid.modules import ALL as _MODULES  # noqa: E402

hidden = (
    ["corvid", "corvid.ai", "corvid.mcp_server", "corvid.server", "corvid.store", "corvid.vision"]
    + [f"corvid.modules.{m}" for m in _MODULES]
    + collect_submodules("corvid")
    + collect_submodules("phonenumbers")
    + collect_submodules("uvicorn")
    + collect_submodules("keyring.backends")
    + collect_submodules("dns")
    + ["multipart", "python_multipart"]
)
datas = (
    collect_data_files("corvid", includes=["data/*.json", "data/*.md"])
    + collect_data_files("tldextract")
    + collect_data_files("phonenumbers")
)

a = Analysis(
    [os.path.join(SPECPATH, "engine_entry.py")],
    pathex=[CORE],
    hiddenimports=hidden,
    datas=datas,
    excludes=[
        "tkinter", "matplotlib", "scipy", "pandas", "IPython", "jupyter", "notebook", "PyQt5", "PyQt6", "PySide6",
        "torch", "tensorflow", "onnxruntime", "imagehash", "pywt", "sklearn", "sympy", "pytest", "setuptools",
        "openai", "aiosqlite",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="corvid-engine", console=True,
          icon=os.path.join(ROOT, "apps", "desktop", "src-tauri", "icons", "icon.ico"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="corvid-engine", upx=False)
