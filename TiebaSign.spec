# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []

# ---- 未使用的 Python 模块: 阻止被静态分析拉入打包 ----
# 注意: QtQuick/QtQml/QtQuickWidgets/QtPositioning/QtPrintSupport/QtOpenGL 虽界面未直接调用,
# 但内嵌浏览器(WebEngine)的 DLL 依赖链会拉起它们, 不可排除。
excludes = [
    # 未用的 PySide6 功能模块
    "PySide6.QtQuickControls2", "PySide6.QtQuickTest",
    "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtSql", "PySide6.QtPositioningQuick",
    "PySide6.QtTest", "PySide6.QtUiTools", "PySide6.QtWebSockets",
    "PySide6.QtDBus", "PySide6.QtOpenGLWidgets",
    "PySide6.QtLabsStyleKit", "PySide6.QtAsyncio",
    # 未用的第三方可选后端(源码仅依赖 requests 及其必需链路)
    "qh3", "jh2", "cryptography", "brotlicffi", "setuptools",
]

# WebEngine DLL 依赖闭包(经 PE 导入表递归解析) + 界面直接使用的 Qt 运行库, 根目录白名单
KEEP_DLL = {
    # 界面核心
    "qt6core.dll", "qt6gui.dll", "qt6widgets.dll", "qt6network.dll",
    "qt6svg.dll", "qt6svgwidgets.dll", "qt6xml.dll", "qt6concurrent.dll",
    # WebEngine 链依赖
    "qt6opengl.dll", "qt6positioning.dll", "qt6printsupport.dll",
    "qt6qml.dll", "qt6qmlmeta.dll", "qt6qmlmodels.dll", "qt6qmlworkerscript.dll",
    "qt6quick.dll", "qt6quickwidgets.dll",
    "qt6webchannel.dll", "qt6webenginecore.dll", "qt6webenginewidgets.dll",
    # 绑定层运行库
    "pyside6.abi3.dll", "shiboken6.abi3.dll",
}
# 需要随包的 Python 绑定 pyd(界面直接 import + WebEngine 链)
KEEP_PYD = {
    "qtcore.pyd", "qtgui.pyd", "qtwidgets.pyd", "qtnetwork.pyd",
    "qtsvg.pyd", "qtsvgwidgets.pyd", "qtxml.pyd", "qtconcurrent.pyd",
    "qtwebchannel.pyd", "qtwebenginecore.pyd", "qtwebenginewidgets.pyd",
    "qtqml.pyd", "qtquick.pyd", "qtquickwidgets.pyd",
    "qtpositioning.pyd", "qtprintsupport.pyd",
}

# VC 运行库(根目录保留一份供启动/加载)
_VC_RUNTIME = {
    "concrt140.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "msvcp140_codecvt_ids.dll", "vcamp140.dll", "vccorlib140.dll", "vcomp140.dll",
    "vcruntime140.dll", "vcruntime140_1.dll",
}

# 命中即剔除的目录段(小写)
EXCLUDE_DIR_PARTS = {
    "qml", "translations", "metatypes", "include", "typesystems",
    "glue", "scripts", "doc", "qtasyncio",
    # 未使用的 Qt 插件子目录
    "sqldrivers", "qmltooling", "designer", "position", "webview",
    "vectorimageformats", "generic", "platforminputcontexts",
    "canbus", "geometryloaders", "geoservices", "multimedia",
    "scxmldatamodel", "sensors", "texttospeech", "assetimporters",
}
# 文件名命中即剔除的关键词(小写)
EXCLUDE_NAME_KEYS = [
    "quickcontrols", "quickdialogs", "designer", "uitools", "help", "test",
    "sql", "websockets", "dbus", "labs", "lottie", "debug", "devtools",
]
# 设计/命令行工具可执行文件, 运行时不需要
EXCLUDE_EXES = {
    "assistant.exe", "linguist.exe", "lupdate.exe", "lrelease.exe",
    "uic.exe", "rcc.exe", "qmlls.exe", "qmlformat.exe", "qmllint.exe",
    "qmltyperegistrar.exe", "qmlimportscanner.exe", "qmlcachegen.exe",
    "qsb.exe", "svgtoqml.exe", "balsam.exe", "balsamui.exe",
}


# 图片格式插件白名单(头像/界面仅需这些格式, 其余格式插件剔除)
IMAGEFORMATS_KEEP = {"qjpeg.dll", "qwebp.dll", "qico.dll", "qicns.dll", "qgif.dll", "qsvg.dll"}
# 可选 TLS 后端剔除(仅保留 OpenSSL 后端供 requests/_ssl 使用)
TLS_DROP = {"qschannelbackend.dll", "qcertonlybackend.dll"}


def _keep(dest, src):
    low = (src.replace("\\", "/") + "|" + dest.replace("\\", "/")).lower()
    base = os.path.basename(src).lower()
    if base.endswith(".pyi"):                       # 类型存根, 运行时不加载
        return False
    if base.endswith(".lib"):                        # 链接导入库, 运行时不需要
        return False
    if ".dist-info" in low:                         # 包元数据, 运行时不需要
        return False
    if base in EXCLUDE_EXES:
        return False
    if "brotli" in base:                            # br 可选压缩后端, 不打包
        return False
    # 目录段 / 文件名关键词规则仅作用于 PySide6 自带文件, 避免误伤标准库与第三方依赖
    if "pyside6" in low:
        parts = low.split("/")
        in_plugins = "plugins" in parts
        # 非 plugins 路径的 PySide6 运行库/绑定层(无论落在 _internal 根还是 PySide6 子目录)按白名单放行;
        # plugins 子目录插件走下方目录段/插件白名单规则。
        if not in_plugins:
            if base.endswith(".dll"):
                return base in KEEP_DLL or base in _VC_RUNTIME
            if base.endswith(".pyd"):
                return base in KEEP_PYD
        if any(p in EXCLUDE_DIR_PARTS for p in parts):
            return False
        if any(k in base for k in EXCLUDE_NAME_KEYS):
            return False
        if "imageformats" in low and base not in IMAGEFORMATS_KEEP:
            return False
        if "tls" in parts and base in TLS_DROP:
            return False
        if base.endswith(".json"):                  # PySide6 模块描述元数据
            return False
    return True


tmp_ret = collect_all('PySide6')
for _src, _dest in tmp_ret[1]:
    if _keep(_dest, _src):
        binaries.append((_src, _dest))
for _src, _dest in tmp_ret[0]:
    if _keep(_dest, _src):
        datas.append((_src, _dest))
hiddenimports += tmp_ret[2]

# 内嵌浏览器(WebEngine)渲染进程可执行文件显式补齐, 防止 hook 遗漏
_pyside = os.path.join('.pylibs', 'PySide6')
_proc = os.path.join(_pyside, 'QtWebEngineProcess.exe')
if os.path.exists(_proc):
    binaries.append((_proc, 'PySide6'))

# 本地 .pylibs 仅自用开发时存在; 通用环境通过 requirements.txt 安装 PySide6
_pathex = ['.pylibs'] if os.path.isdir('.pylibs') else []

# 仅随 PySide6 子目录分发、未被 hook 放到根目录的 VC 辅助运行库, 显式补齐到根目录供启动/加载
for _vc in ("msvcp140_codecvt_ids.dll", "vcamp140.dll", "vccorlib140.dll", "vcomp140.dll"):
    _vc_src = os.path.join(_pyside, _vc)
    if os.path.exists(_vc_src):
        binaries.append((_vc_src, '.'))


a = Analysis(
    ['tieba_sign_gui.py'],
    pathex=_pathex,
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# Analysis 后再统一强过滤一次, 覆盖 PySide6 hook 自动扫描收集进来的未用 DLL / 资源
a.binaries = [(d, s, t) for d, s, t in a.binaries if _keep(d, s)]
a.datas = [(d, s, t) for d, s, t in a.datas if _keep(d, s)]

# VC 运行库: 保留根目录副本(bootloader / python313.dll 启动依赖), 剔除子目录重复副本
# 剔除根目录与 PySide6 子目录重复存放的 Qt DLL(子目录副本与 .pyd 同目录, 优先保留)
# VC 运行库不参与本轮去重, 交由下一步按根目录保留处理, 避免两份都被删掉
_sub_basenames = {
    os.path.basename(d) for d, _, _ in a.binaries
    if d.replace("\\", "/").startswith("PySide6/")
}
a.binaries = [
    (dest, src, tyname) for dest, src, tyname in a.binaries
    if not (os.path.dirname(dest) in ("", ".")
            and os.path.basename(dest) in _sub_basenames
            and os.path.basename(dest) not in _VC_RUNTIME)
]

# 剔除子目录重复的 VC 运行库(根目录副本保留)
a.binaries = [
    (dest, src, tyname) for dest, src, tyname in a.binaries
    if not (dest.replace("\\", "/").startswith("PySide6/") and os.path.basename(dest) in _VC_RUNTIME)
]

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
    upx=False,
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
    upx=False,
    upx_exclude=[],
    name='TiebaSign',
)
