"""内置操作音效: winsound 异步播放随包 WAV, 全程静默兜底, 不影响主流程。"""

import os
import sys

import main

try:
    import winsound  # Windows 标准库; 非 Windows 环境不可用时置空
except Exception:
    winsound = None


def _sound_path(name: str) -> str:
    """定位随包音效; 打包后走 _MEIPASS, 源码运行回退脚本目录。"""
    base = getattr(sys, "_MEIPASS", main.BASE_DIR)
    return os.path.join(base, "assets", "sounds", "%s.wav" % name)


def play(name: str) -> None:
    """异步播放指定音效(click / done)。

    开关关闭、资源缺失、无音频设备或 winsound 不可用时均静默返回, 不抛错、不阻塞 UI。
    """
    try:
        if winsound is None or not main.get_sound_enabled():
            return
        path = _sound_path(name)
        if not os.path.exists(path):
            return
        winsound.PlaySound(path, winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        pass
