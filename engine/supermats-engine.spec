# PyInstaller spec for the SuperMats image engine.
# Build on Windows:  pyinstaller --noconfirm supermats-engine.spec
# Output: dist/supermats-engine/ (folder with supermats-engine.exe), copied
# into extension/supermats/bin/supermats-engine/ by `rake engine:build`.
#
# One-folder build on purpose: a one-file build starts a second process that
# does not pass on the stdin/stdout pipes when the parent is a GUI app such as
# SketchUp ("[WinError 6] The handle is invalid"). One-folder also starts faster.
# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['run_engine.py'],
    pathex=['.'],
    binaries=[],
    # Local AI and text-reading models (see models/README.md for licences).
    datas=[('models/*.onnx', 'models'), ('models/README.md', 'models'),
           ('models/LICENSE-Apache-2.0.txt', 'models')],
    hiddenimports=['onnxruntime', 'pypdfium2', 'pypdfium2_raw'],
    excludes=['tkinter', 'unittest', 'pydoc', 'test'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='supermats-engine',
    console=False,                   # no console window when SketchUp starts it
    disable_windowed_traceback=True, # errors go to the SuperMats log, not a popup
    upx=False,                       # UPX triggers more antivirus false positives
    strip=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name='supermats-engine',
    upx=False,
    strip=False,
)
