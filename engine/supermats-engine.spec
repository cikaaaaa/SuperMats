# PyInstaller spec for the SuperMats image engine.
# Build on Windows:  pyinstaller --noconfirm supermats-engine.spec
# Output: dist/supermats-engine.exe (copied into extension/supermats/bin by rake).
# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['run_engine.py'],
    pathex=['.'],
    binaries=[],
    datas=[],
    hiddenimports=[],
    excludes=['tkinter', 'unittest', 'pydoc', 'test'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name='supermats-engine',
    console=False,  # no console window flashes when SketchUp starts the engine
    upx=False,      # UPX-packed files trigger more antivirus false positives
    strip=False,
)
