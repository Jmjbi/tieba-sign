# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []
tmp_ret = collect_all('PySide6')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

# 内嵌浏览器(WebEngine)所需的进程可执行文件与资源, 显式补齐防止 hook 遗漏
_pyside = os.path.join('.pylibs', 'PySide6')
for _sub in ('resources', 'translations', 'qml'):
    _src = os.path.join(_pyside, _sub)
    if os.path.isdir(_src):
        for _root, _, _files in os.walk(_src):
            for _f in _files:
                _fp = os.path.join(_root, _f)
                _rel = os.path.relpath(_root, _pyside)
                datas.append((_fp, os.path.join('PySide6', _rel)))
# WebEngine 渲染进程
_proc = os.path.join(_pyside, 'QtWebEngineProcess.exe')
if os.path.exists(_proc):
    binaries.append((_proc, 'PySide6'))


a = Analysis(
    ['tieba_sign_gui.py'],
    pathex=['.pylibs'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='TiebaSign',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='TiebaSign',
)
