# -*- coding: utf-8 -*-
"""
贴吧自动签到 - PySide6 原生窗口
- 本地事件驱动(Qt 信号槽), 不经过浏览器/网页
- 默认勾选全部关注吧; 取消勾选即本次排除; 未关注的吧不进入列表、不操作
- 后台线程签到, 实时事件日志; 完成后弹窗汇总结果
"""

import os
import re
import sys
import time
import random

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PYLIB_DIR = os.path.join(BASE_DIR, ".pylibs")
if os.path.isdir(PYLIB_DIR):
    sys.path.insert(0, PYLIB_DIR)
sys.path.insert(0, BASE_DIR)

import main  # 复用底层签到逻辑

from PySide6.QtCore import Qt, QThread, Signal, QSize, QEvent, QTimer, QProcess, QModelIndex
from PySide6.QtGui import QPixmap, QPainter, QColor, QFont, QTextCursor, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QListWidget, QListWidgetItem, QTextEdit,
    QMessageBox, QGroupBox, QCheckBox, QFrame, QLineEdit,
    QDialogButtonBox, QComboBox, QDialog, QFormLayout, QVBoxLayout, QSplitter,
    QTreeWidget, QTreeWidgetItem, QStyle, QMenu,
)


class _LogStub:
    """把 main.py 内部 logger 调用转发为回调。"""

    def __init__(self, sink):
        self._sink = sink

    def _fmt(self, msg, args):
        try:
            return msg % args if args else msg
        except Exception:
            return msg

    def info(self, msg, *a):
        self._sink(self._fmt(msg, a))

    def warning(self, msg, *a):
        self._sink(self._fmt(msg, a))

    def error(self, msg, *a):
        self._sink(self._fmt(msg, a))


def _placeholder_pixmap(name: str, size: int = 36) -> QPixmap:
    """头像缺失时的兜底占位图: 灰底圆角块 + 吧名首字。"""
    pm = QPixmap(size, size)
    pm.fill(QColor("#3a3f4b"))
    painter = QPainter(pm)
    painter.setPen(QColor("#cfd3dc"))
    font = QFont()
    font.setBold(True)
    font.setPointSize(14)
    painter.setFont(font)
    painter.drawText(pm.rect(), Qt.AlignCenter, (name or "?")[:1])
    painter.end()
    return pm


def _vline() -> QFrame:
    v = QFrame()
    v.setFrameShape(QFrame.VLine)
    v.setStyleSheet("color: #4a4f5a;")
    v.setFixedWidth(1)
    return v


class _DescEdit(QLineEdit):
    """描述行内编辑器: 回车提交, Esc 取消。"""

    commit = Signal()
    cancel = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.commit.emit()
        elif event.key() == Qt.Key_Escape:
            self.cancel.emit()
        else:
            super().keyPressEvent(event)


class _RenameEdit(_DescEdit):
    """账户名行内编辑器: 失焦时无改动则取消、有改动则提交, 避免编辑器残留重影。"""

    def __init__(self, orig: str = "", parent=None):
        super().__init__(parent)
        self.orig_text = orig
        self._done = False

    def _finish(self, submit: bool):
        if self._done:
            return
        self._done = True
        (self.commit if submit else self.cancel).emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._finish(True)
        elif event.key() == Qt.Key_Escape:
            self._finish(False)
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if self._done:
            return
        self._finish(self.text() != self.orig_text)


class LoginImportDialog(QDialog):
    """内嵌独立浏览器登录贴吧, 读取 Cookie 中的 BDUSS/STOKEN。"""

    captured = Signal(str, str, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("浏览器登录导入")
        self.resize(960, 700)
        self._bduss = ""
        self._stoken = ""
        # cookieStore 不提供全量读取接口, 在 cookieAdded 信号里累积 name->value
        self._cookies = {}

        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage

        lay = QVBoxLayout(self)
        tip = QLabel("在下方页面登录你的贴吧账号；登录成功后点「读取并导入」。凭证仅保存在本机。")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        # 独立内存 profile, 不共享本机浏览器的 Cookie/缓存; profile 挂在 page 上
        self.profile = QWebEngineProfile("", self)
        self.view = QWebEngineView()
        self.page = QWebEnginePage(self.profile, self.view)
        self.view.setPage(self.page)
        self.view.setUrl("https://tieba.baidu.com")
        lay.addWidget(self.view, 1)

        self.status = QLabel("尚未读取到登录凭证。")
        lay.addWidget(self.status)

        btns = QHBoxLayout()
        self.btn_read = QPushButton("读取并导入")
        self.btn_cancel = QPushButton("取消")
        btns.addStretch(1)
        btns.addWidget(self.btn_read)
        btns.addWidget(self.btn_cancel)
        lay.addLayout(btns)

        self.btn_read.clicked.connect(self._read)
        self.btn_cancel.clicked.connect(self.reject)
        store = self.profile.cookieStore()
        store.cookieAdded.connect(self._on_cookie_added)
        store.cookieRemoved.connect(self._on_cookie_removed)

    @staticmethod
    def _cookie_name(cookie) -> str:
        return bytes(cookie.name()).decode("utf-8", "ignore")

    @staticmethod
    def _cookie_value(cookie) -> str:
        return bytes(cookie.value()).decode("utf-8", "ignore")

    def _on_cookie_added(self, cookie):
        name = self._cookie_name(cookie)
        self._cookies[name] = self._cookie_value(cookie)
        if name == "BDUSS":
            self.status.setText("检测到 BDUSS，可点「读取并导入」。")

    def _on_cookie_removed(self, cookie):
        self._cookies.pop(self._cookie_name(cookie), None)

    def _read(self):
        try:
            bduss = self._cookies.get("BDUSS", "")
            stoken = self._cookies.get("STOKEN", "")
            if not bduss:
                self.status.setText("未读取到 BDUSS，请确认已在页面内登录成功后再试。")
                return
            self._bduss, self._stoken = bduss, stoken
            self.status.setText("已读取到登录凭证。")
            self.captured.emit(bduss, stoken, dict(self._cookies))
            self.accept()
        except Exception as e:  # 槽内异常不要被 Qt 静默吞掉, 回显到状态行
            self.status.setText("读取失败：%s" % e)


class ForumRow(QFrame):
    """单个贴吧卡片: 头像 | 名字(原名+ 吧) | 描述(可双击/F2 编辑) | 勾选框。"""

    alt_selected = Signal(object)
    context_requested = Signal(object, object)  # row, 全局坐标

    def __init__(self, name, avatar="", desc="", members="", threads="",
                 category="", exp="", level="", title="", thread_delta=None, parent=None):
        super().__init__(parent)
        self.name = name
        self.default_desc = desc or ""
        self.avatar_path = avatar or ""
        self.members = members
        self.threads = threads
        self.category = category
        self.exp = exp
        self.level = level
        self.title = title
        self.thread_delta = thread_delta
        self._done = None
        self._editing = False

        self.setStyleSheet(
            "ForumRow { border: 1px solid #4a4f5a; border-radius: 6px; background: #262a33; }"
            "ForumRow QLabel { color: #e6e9ef; }"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(10)

        # 头像板块
        self.avatar_label = QLabel()
        self.avatar_label.setFixedSize(40, 40)
        self.avatar_label.setScaledContents(True)
        self.avatar_label.installEventFilter(self)
        lay.addWidget(self.avatar_label)

        lay.addWidget(_vline())

        # 名字 / 描述板块: 水平 splitter, 可拖拽分隔条调整两栏宽度, 初始统一比例 1:2
        self._field_splitter = QSplitter(Qt.Horizontal)
        self._field_splitter.setChildrenCollapsible(False)
        self._field_splitter.setHandleWidth(6)

        # 名字板块: 原名 + 空格占位 + “吧”
        self.name_label = QLabel("%s 吧" % name)
        self.name_label.setMinimumWidth(110)

        # 描述板块
        desc_wrap = QWidget()
        desc_box = QVBoxLayout(desc_wrap)
        desc_box.setContentsMargins(0, 0, 0, 0)
        desc_box.setSpacing(0)
        self.desc_label = QLabel()
        self.desc_label.setWordWrap(True)
        self.desc_label.setFocusPolicy(Qt.StrongFocus)
        self.desc_label.installEventFilter(self)
        self.desc_edit = _DescEdit()
        self.desc_edit.hide()
        self.desc_edit.commit.connect(self._commit_desc)
        self.desc_edit.cancel.connect(self._cancel_desc)
        self.desc_edit.editingFinished.connect(self._on_edit_finished)
        desc_box.addWidget(self.desc_label)
        desc_box.addWidget(self.desc_edit)

        self._field_splitter.addWidget(self.name_label)
        self._field_splitter.addWidget(desc_wrap)
        self._field_splitter.setStretchFactor(0, 1)
        self._field_splitter.setStretchFactor(1, 2)
        lay.addWidget(self._field_splitter, 1)

        # 签到状态标识(固定宽高比, 不随卡片拉伸): 已签到浅蓝, 未签到橙色
        self.status_badge = QLabel()
        self.status_badge.setFixedSize(QSize(64, 24))
        self.status_badge.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.status_badge)

        # 勾选框
        self.check = QCheckBox()
        self.check.installEventFilter(self)
        lay.addWidget(self.check)

        self.check.setChecked(True)
        self._refresh_desc()
        self.set_avatar(avatar)

    # ---------- 描述编辑 ----------
    def _current_desc(self) -> str:
        return main.load_custom_desc(self.name) or self.default_desc

    def _refresh_desc(self):
        self.desc_label.setText(self._current_desc() or "暂无描述")
        tip = []
        if self.members:
            tip.append("会员 %s" % self.members)
        if self.threads:
            tip.append("帖子 %s" % self.threads)
        if self.category:
            tip.append(self.category)
        tip.append("双击或按 F2 编辑描述")
        self.desc_label.setToolTip(" · ".join(tip))

    def eventFilter(self, obj, event):
        # 头像区域右键: 弹出排序菜单(由主窗口接收坐标并构建菜单)。
        if obj is self.avatar_label and event.type() == QEvent.ContextMenu:
            self.context_requested.emit(self, event.globalPos())
            return True
        # Alt + 点击复选框: 单独选定该吧。修饰键同时取事件携带值与全局键盘状态,
        # 避免个别鼠标事件里 Alt 状态丢失导致断触; 命中后拦截 press/release,
        # 阻止复选框自身再切换状态干扰选定结果。
        if hasattr(self, "check") and obj is self.check \
                and event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            mods = event.modifiers() | QApplication.keyboardModifiers()
            if mods & Qt.AltModifier:
                if event.type() == QEvent.MouseButtonPress:
                    self.alt_selected.emit(self)
                return True
        if hasattr(self, "desc_label") and obj is self.desc_label:
            if event.type() == QEvent.MouseButtonDblClick:
                self._begin_edit_desc()
                return True
            if event.type() == QEvent.KeyPress and event.key() == Qt.Key_F2:
                self._begin_edit_desc()
                return True
        return super().eventFilter(obj, event)

    def _begin_edit_desc(self):
        if self._editing:
            return
        self._editing = True
        self.desc_edit.setText(main.load_custom_desc(self.name) or self.default_desc)
        self.desc_label.hide()
        self.desc_edit.show()
        self.desc_edit.setFocus()
        self.desc_edit.selectAll()

    def _commit_desc(self):
        main.set_desc(self.name, self.desc_edit.text())
        self._finish_edit()

    def _cancel_desc(self):
        self._finish_edit()

    def _finish_edit(self):
        self._editing = False
        self.desc_edit.hide()
        self.desc_label.show()
        self._refresh_desc()

    def _on_edit_finished(self):
        if self._editing:
            self._commit_desc()

    # ---------- 头像与状态 ----------
    def set_avatar(self, path: str):
        # path 为本地缓存头像文件路径; 缺失/损坏时回退首字占位图
        self.avatar_path = path or ""
        pm = QPixmap()
        if path and os.path.exists(path) and pm.load(path):
            self.avatar_label.setPixmap(pm)
        else:
            self.avatar_label.setPixmap(_placeholder_pixmap(self.name))

    def status_text(self) -> str:
        parts = []
        if self.exp:
            parts.append("当前经验 %s" % self.exp)
        if self.level:
            parts.append("Lv.%s" % self.level)
        if self.title:
            parts.append(self.title)
        return " · ".join(parts)

    def set_thread_delta(self, delta):
        """记录较上次刷新的新增帖数; None 表示无历史基准/未取到帖数。"""
        self.thread_delta = delta
        self._refresh_name_tooltip()

    def _thread_hint_text(self) -> str:
        if self.thread_delta is None:
            return "无新帖子"
        return "较上次刷新 +%d 帖" % self.thread_delta if self.thread_delta > 0 else "无新帖子"

    def _refresh_name_tooltip(self):
        lines = ["%s 吧" % self.name]
        if self._done is not None:
            lines.append("今日状态：%s" % ("已签到" if self._done else "未签到"))
        lines.append(self._thread_hint_text())
        self.name_label.setToolTip("\n".join(lines))

    def set_done_hint(self, done: bool):
        self._done = done
        state = "已签到" if done else "未签到"
        self._refresh_name_tooltip()
        # 已签到: 浅蓝; 未签到: 橙色
        bg, fg = ("#7db7f0", "#0f2740") if done else ("#f5a623", "#3d2700")
        self.status_badge.setText(state)
        self.status_badge.setStyleSheet(
            "QLabel { border-radius: 4px; font-size: 10pt; font-weight: bold;"
            " background: %s; color: %s; }" % (bg, fg))


class _SortListWidget(QListWidget):
    """可拖拽排序的列表: 拖拽过程中滚轮仍可上下滚动; 边缘跟随滚动由本类定时器
    统一控制(关闭内置自动滚动), 避免两套滚动机制叠加造成粘滞/跳滚。"""

    EDGE = 26      # 上下边缘触发区高度(像素)
    STEP = 2       # 每个滚动周期移动的行数

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAutoScroll(False)
        self._drag_pos = None
        self._edge_timer = QTimer(self)
        self._edge_timer.setInterval(30)
        self._edge_timer.timeout.connect(self._auto_scroll)

    def wheelEvent(self, event):
        bar = self.verticalScrollBar()
        delta = event.angleDelta().y()
        if bar.isVisible() and delta != 0:
            steps = delta // 120  # 每格滚轮约 120
            bar.setValue(bar.value() - int(steps * bar.singleStep()))
            event.accept()
            return
        super().wheelEvent(event)

    def _drag_point(self, event):
        pos = event.position() if hasattr(event, "position") else event.pos()
        return pos.toPoint() if hasattr(pos, "toPoint") else pos

    def dragMoveEvent(self, event):
        self._drag_pos = self._drag_point(event)
        super().dragMoveEvent(event)
        self._edge_timer.start()

    def dragLeaveEvent(self, event):
        self._stop_edge()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._stop_edge()
        super().dropEvent(event)

    def _stop_edge(self):
        self._edge_timer.stop()
        self._drag_pos = None

    def _auto_scroll(self):
        if self._drag_pos is None:
            self._edge_timer.stop()
            return
        bar = self.verticalScrollBar()
        if not bar.isVisible():
            return
        y = self._drag_pos.y()
        h = self.viewport().height()
        if y < self.EDGE:
            bar.setValue(bar.value() - bar.singleStep() * self.STEP)
        elif y > h - self.EDGE:
            bar.setValue(bar.value() + bar.singleStep() * self.STEP)


class FetchWorker(QThread):
    """后台拉取关注列表。"""

    forums_ready = Signal(dict)
    failed = Signal(str)

    def run(self):
        try:
            cfg = main.load_config()
            if not cfg.get("BDUSS"):
                self.failed.emit("config.json 中 BDUSS 为空，请先从浏览器 Cookie 提取填入。")
                return
            sess = main.build_session(cfg)
            resp = sess.get(main.TBS_URL, timeout=10)
            data = resp.json()
            if int(data.get("is_login", 0)) != 1:
                self.failed.emit("登录态失效：BDUSS/STOKEN 可能已过期，请重新提取 Cookie。")
                return
            if not data.get("tbs"):
                self.failed.emit("未获取到 tbs 令牌，返回：%s" % data)
                return
            stub = _LogStub(lambda m: None)
            forums = main.fetch_followed(sess, stub)

            # 上次快照作为兜底: 本次联网未取到的字段沿用旧缓存
            snap = {f["name"]: f for f in main.load_list_snapshot()}
            missing_desc = []
            missing_avatar = []
            for f in forums:
                # 元信息/头像均为永久缓存: 命中本地缓存直接复用, 未命中才联网补取
                meta = main.fetch_forum_meta(sess, f["name"])
                f["desc"] = meta["desc"]
                f["members"] = meta["members"]
                f["threads"] = meta["threads"]
                f["category"] = meta["category"]
                f["avatar"] = main.ensure_avatar(
                    sess, f["name"], meta["fpic"], stub) or ""

                old = snap.get(f["name"], {})
                if not f["desc"] and old.get("desc"):
                    f["desc"] = old["desc"]
                if not f["members"] and old.get("members"):
                    f["members"] = old["members"]
                if not f["threads"] and old.get("threads"):
                    f["threads"] = old["threads"]
                if not f["category"] and old.get("category"):
                    f["category"] = old["category"]
                if not f["avatar"] and old.get("avatar"):
                    f["avatar"] = old["avatar"]
                # 经验/等级/称号同样以本次联网为准; 本次解析为空时沿用旧快照, 避免空值覆盖
                if not str(f.get("exp", "")).strip() and old.get("exp"):
                    f["exp"] = old["exp"]
                if not str(f.get("level", "")).strip() and old.get("level"):
                    f["level"] = old["level"]
                if not str(f.get("title", "")).strip() and old.get("title"):
                    f["title"] = old["title"]

                if not f["desc"]:
                    missing_desc.append(f["name"])
                if not f["avatar"]:
                    missing_avatar.append(f["name"])

            main.save_list_snapshot(forums)
            self.forums_ready.emit({"forums": forums,
                                    "missing_desc": missing_desc,
                                    "missing_avatar": missing_avatar})
        except Exception as e:
            msg = str(e)
            if type(e).__name__ == "TooManyRedirects":
                msg = "登录会话不完整或已失效：被反复跳转至登录页（重定向超限），请在「管理账户」重新登录导入。"
            self.failed.emit("拉取关注列表异常：%s" % msg)


class SignWorker(QThread):
    """后台执行签到, 通过信号回传日志/进度/汇总。"""

    log = Signal(str)
    progress = Signal(str)
    finished_run = Signal(dict, list, bool, list)

    def __init__(self, cfg, sess, tbs, targets, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.sess = sess
        self.tbs = tbs
        self.targets = targets

    @staticmethod
    def _status_parts(exp, level, title) -> str:
        parts = ["当前经验 %s" % main.format_exp_progress(level, exp)]
        if str(level or "").strip():
            parts.append("Lv.%s" % level)
        if str(title or "").strip():
            parts.append(title)
        return " · ".join(parts)

    def _refresh_one(self, kw: str, retries: int = 2) -> dict:
        """重拉关注列表, 返回该吧最新的 exp/level/title; 失败重试, 静默不回传日志。"""
        silent = _LogStub(lambda m: None)
        for attempt in range(retries):
            try:
                for row in main.fetch_followed(self.sess, silent):
                    if row["name"] == kw:
                        return row
            except Exception:
                pass
            if attempt < retries - 1:
                time.sleep(1.0)
        return {}

    @staticmethod
    def _estimate_exp(old_exp, bonus) -> str:
        """重拉未取到经验时, 用签前累计经验 + 本次签到增量估算签后经验。"""
        try:
            return str(int(str(old_exp).strip()) + int(str(bonus).strip()))
        except Exception:
            return str(old_exp or "").strip()

    def run(self):
        stats = {"success": 0, "signed": 0, "failed": 0}
        failures = []
        results = []
        risk = False
        stub = _LogStub(lambda m: self.log.emit(m))
        total = len(self.targets)

        for idx, t in enumerate(self.targets, start=1):
            kw = t["name"]
            self.progress.emit("(%d/%d) 正在签到：%s" % (idx, total, kw))

            # 签前状态行(A-1): 取本次获取列表时缓存的等级/经验/称号; 吧名仅在此行输出一次
            self.log.emit("[%s] %s" % (
                kw, self._status_parts(t.get("exp", ""), t.get("level", ""), t.get("title", ""))))

            try:
                status, msg, risk, info = main.do_sign(
                    self.sess, self.cfg, self.tbs, kw, stub)
            except Exception as e:
                status, msg, risk, info = "failed", "未捕获异常：%s" % e, False, {}

            stats[status] = stats.get(status, 0) + 1
            if status == "failed":
                failures.append((kw, msg))
            results.append((kw, status))

            if status == "success":
                bonus = str(info.get("sign_bonus_point", "") or "").strip()
                self.log.emit("正在更新信息中……")
                # 稍候等服务端经验入账, 再重拉该吧最新等级/经验; 重拉失败按增量兜底估算
                time.sleep(0.8)
                latest = self._refresh_one(kw)
                old_lv = str(t.get("level", "") or "").strip()
                new_lv = str(latest.get("level", "") or old_lv).strip()
                latest_exp = str(latest.get("exp", "") or "").strip()
                exp = latest_exp or self._estimate_exp(t.get("exp", ""), bonus)
                title = latest.get("title", "") or t.get("title", "")
                upgraded = bool(old_lv) and bool(new_lv) and new_lv != old_lv

                if upgraded:
                    self.log.emit("🎉 恭喜升级！Lv.%s → Lv.%s" % (old_lv, new_lv))
                # 签后状态行(A-2): 与签前(A-1)同一格式, 数值为签后最新值
                self.log.emit(self._status_parts(exp, new_lv, title))

                cont = str(info.get("cont_sign_num", "") or "").strip()
                bonus_txt = "+%s" % bonus if bonus else "-"
                cont_txt = "%s 天" % cont if cont else "-"
                self.log.emit("本次签到 %s · 已连续签到 %s" % (bonus_txt, cont_txt))

            elif status == "signed":
                self.log.emit("今日已签到 · %s" %
                              self._status_parts(t.get("exp", ""), t.get("level", ""), t.get("title", "")))
            else:
                self.log.emit("-> %s" % msg)

            if risk:
                self.log.emit("触发风控/验证码，为保护账号中止后续签到。")
                risk = True
                break

            if idx < total:
                self.log.emit("=====")
                time.sleep(random.uniform(self.cfg["min_delay"], self.cfg["max_delay"]))

        self.finished_run.emit(stats, failures, risk, results)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = None
        self.sess = None
        self.tbs = None
        # 先加载配置以确定当前账户目录, 再读当日签到缓存; 否则会读到 default 账户的缓存
        try:
            self.cfg = main.load_config()
        except SystemExit:
            self.cfg = None
        self.cache = main.load_cache()
        self.fetch_worker = None
        self.sign_worker = None
        self._has_success = False   # 本次会话是否有成功签到
        self._quit_clicks = 0       # 未完成时退出按钮点击计数(三击退出)
        self._auto_run = False      # 本次是否由自动签到触发(结束后弹倒计时退出框)
        self._build_ui()
        self._load_snapshot_then_refresh()
        # 启动后延迟触发一次自动签到(等待本地快照填充到列表)
        if main.get_auto_sign():
            QTimer.singleShot(1000, self._maybe_auto_sign)

    def _build_ui(self):
        self.setWindowTitle("贴吧自动签到")
        self.resize(880, 560)
        self.setStyleSheet(
            "QGroupBox { font-weight: bold; border: 1px solid #555;"
            " border-radius: 6px; margin-top: 12px; padding-top: 10px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }"
        )

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(10)

        # 顶部工具栏: 左侧帮助 + Alt 操作提示, 右侧清理缓存、自动签到(同一行)
        topbar = QHBoxLayout()
        self.btn_help = QPushButton("如何切换账户")
        topbar.addWidget(self.btn_help)
        hint = QLabel("Alt+点击复选框单独选定该吧")
        hint.setStyleSheet("color: #9aa0ab;")
        topbar.addWidget(hint)
        topbar.addStretch(1)
        self.btn_clear = QPushButton("清理缓存")
        topbar.addWidget(self.btn_clear)
        self.btn_auto = QPushButton("自动签到：关")
        self.btn_auto.setCheckable(True)
        self.btn_auto.setMinimumHeight(32)
        topbar.addWidget(self.btn_auto)
        root.addLayout(topbar)

        # 左右分栏: splitter 可拖拽调整 A / B 板块宽度
        body = QSplitter(Qt.Horizontal)
        body.setHandleWidth(12)

        # A 板块（左）：关注的吧
        group_a = QGroupBox("A · 关注的吧")
        va = QVBoxLayout(group_a)
        # 两行三列: 列1 获取贴吧信息独占两行(大按钮); 列2 上全不选/下全选;
        # 列3 上管理账户/下切换账户
        grid = QGridLayout()
        grid.setSpacing(6)
        self.btn_refresh = QPushButton("获取贴吧信息")
        self.btn_refresh.setObjectName("btn_refresh")
        self.btn_refresh.setStyleSheet(
            "#btn_refresh { border: 2px solid #3b82f6; border-radius: 6px;"
            " background: #262a33; color: #e6e9ef;"
            " font-size: 13pt; font-weight: bold; }"
            "#btn_refresh:disabled { border: 2px solid #3b82f6; color: #9aa0ab; }"
        )
        self.btn_check_all = QPushButton("全选")
        self.btn_uncheck_all = QPushButton("全不选")
        self.btn_manage = QPushButton("管理账户")
        self.btn_switch = QPushButton("切换账户")
        for b in (self.btn_check_all, self.btn_uncheck_all,
                  self.btn_manage, self.btn_switch):
            b.setMinimumHeight(32)
        self.btn_refresh.setMinimumHeight(56)
        grid.addWidget(self.btn_refresh, 0, 0, 2, 1)
        grid.addWidget(self.btn_uncheck_all, 0, 1)
        grid.addWidget(self.btn_check_all, 1, 1)
        grid.addWidget(self.btn_manage, 0, 2)
        grid.addWidget(self.btn_switch, 1, 2)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        va.addLayout(grid)

        self.lw = _SortListWidget()
        self.lw.setDragDropMode(QListWidget.InternalMove)
        self.lw.setDragEnabled(True)
        self.lw.setAcceptDrops(True)
        self.lw.setDefaultDropAction(Qt.MoveAction)
        self.lw.model().rowsMoved.connect(lambda *a: self._save_order())
        va.addWidget(self.lw, 1)

        self.btn_start = QPushButton("开始签到")
        self.btn_start.setMinimumHeight(36)
        va.addWidget(self.btn_start)
        body.addWidget(group_a)

        # B 板块（右）：事件窗口
        group_b = QGroupBox("B · 事件窗口")
        vb = QVBoxLayout(group_b)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        vb.addWidget(self.log_view, 1)
        self.btn_quit = QPushButton("退出程序")
        self.btn_quit.setMinimumHeight(36)
        self._apply_quit_style()
        vb.addWidget(self.btn_quit)
        body.addWidget(group_b)
        body.setStretchFactor(0, 1)
        body.setStretchFactor(1, 1)

        root.addWidget(body, 1)

        status_row = QHBoxLayout()
        self.lbl_status = QLabel("就绪")
        status_row.addWidget(self.lbl_status)
        status_row.addStretch(1)
        self.btn_restart = QPushButton("重启程序")
        self.btn_restart.setMinimumHeight(30)
        status_row.addWidget(self.btn_restart)
        root.addLayout(status_row)

        self.btn_refresh.clicked.connect(self.on_refresh)
        self.btn_check_all.clicked.connect(lambda: self._set_all(True))
        self.btn_uncheck_all.clicked.connect(lambda: self._set_all(False))
        self.btn_clear.clicked.connect(self.on_clear_cache)
        self.btn_auto.toggled.connect(self.on_toggle_auto_sign)
        self.btn_help.clicked.connect(self.on_help_account)
        self.btn_manage.clicked.connect(self.on_manage_account)
        self.btn_switch.clicked.connect(self.on_switch_account)
        self.btn_start.clicked.connect(self.on_start)
        self.btn_quit.clicked.connect(self.on_quit)
        self.btn_restart.clicked.connect(self.on_restart)

        # 恢复自动签到开关状态(屏蔽信号, 避免初始化时重复写盘)
        self.btn_auto.blockSignals(True)
        self.btn_auto.setChecked(main.get_auto_sign())
        self.btn_auto.blockSignals(False)
        self._refresh_auto_btn_text()

    # ---------- 列表填充与勾选 ----------
    @staticmethod
    def _completeness(f: dict) -> int:
        """信息完整度评分: 有头像权重最高, 其次有描述; 分数越高越靠前。"""
        score = 0
        if f.get("avatar"):
            score += 2
        if f.get("desc"):
            score += 1
        return score

    def _populate(self, forums):
        self.lw.clear()
        by_name = {}
        for f in forums:
            name = f["name"] if isinstance(f, dict) else f
            by_name[name] = f if isinstance(f, dict) else {"name": name}
        order = main.load_order()
        order_index = {n: i for i, n in enumerate(order)}
        # 主键: 信息完整度(有头像 > 有描述 > 其他), 信息完整的整体靠前;
        # 次键: 同一完整度分组内沿用用户拖拽保存的顺序, 新贴吧排在同组老项之后
        names = list(by_name.keys())
        names.sort(key=lambda n: (-self._completeness(by_name[n]),
                                  order_index.get(n, len(order))))
        for name in names:
            f = by_name[name]
            item = QListWidgetItem()
            item.setSizeHint(QSize(60, 72))
            row = ForumRow(
                name,
                avatar=f.get("avatar", ""),
                desc=f.get("desc", ""),
                members=f.get("members", ""),
                threads=f.get("threads", ""),
                category=f.get("category", ""),
                exp=f.get("exp", ""),
                level=f.get("level", ""),
                title=f.get("title", ""),
                thread_delta=f.get("thread_delta"),
            )
            item.setData(Qt.UserRole, name)
            self.lw.addItem(item)
            self.lw.setItemWidget(item, row)
            row.alt_selected.connect(self._on_alt_select)
            row.context_requested.connect(self._show_row_menu)
        self._refresh_done_hints()

    def _on_alt_select(self, row):
        """Alt+点击某吧复选框: 仅勾选该吧, 其余取消。"""
        self._set_all(False)
        if row:
            row.check.setChecked(True)

    def _row_index(self, row) -> int:
        for i in range(self.lw.count()):
            if self.lw.itemWidget(self.lw.item(i)) is row:
                return i
        return -1

    def _show_row_menu(self, row, pos):
        """头像右键: 弹出上移/下移/置顶/置底排序菜单。"""
        idx = self._row_index(row)
        if idx < 0:
            return
        count = self.lw.count()
        menu = QMenu(self)
        act_top = menu.addAction("移至最上方")
        act_up = menu.addAction("向上一行")
        act_down = menu.addAction("向下一行")
        act_bottom = menu.addAction("移至最下方")
        act_top.setEnabled(idx > 0)
        act_up.setEnabled(idx > 0)
        act_down.setEnabled(idx < count - 1)
        act_bottom.setEnabled(idx < count - 1)
        chosen = menu.exec(pos)
        if chosen is act_top:
            self._move_row_to(row, "top")
        elif chosen is act_up:
            self._move_row_to(row, "up")
        elif chosen is act_down:
            self._move_row_to(row, "down")
        elif chosen is act_bottom:
            self._move_row_to(row, "bottom")

    def _move_row_to(self, row, mode: str):
        """把指定行移动到目标位置: 走模型 moveRow 整体迁移 item 及其卡片控件,
        不拆卸 item、不重新 setItemWidget(旧控件会被 Qt 删除导致闪退); 移动后保存顺序。"""
        idx = self._row_index(row)
        if idx < 0:
            return
        count = self.lw.count()
        if mode == "top":
            new = 0
        elif mode == "bottom":
            new = count - 1
        elif mode == "up":
            new = max(0, idx - 1)
        elif mode == "down":
            new = min(count - 1, idx + 1)
        else:
            return
        if new == idx:
            return
        model = self.lw.model()
        # moveRow 目标索引按源行移除后的模型计算: 上移直接给 new, 下移给 new+1
        dst = new if new < idx else new + 1
        model.moveRow(QModelIndex(), idx, QModelIndex(), dst)
        self._save_order()

    def _set_all(self, checked):
        for i in range(self.lw.count()):
            row = self.lw.itemWidget(self.lw.item(i))
            if row:
                row.check.setChecked(checked)

    def _checked_targets(self):
        out = []
        for i in range(self.lw.count()):
            item = self.lw.item(i)
            row = self.lw.itemWidget(item)
            if row and row.check.isChecked():
                out.append({
                    "name": item.data(Qt.UserRole),
                    "exp": row.exp,
                    "level": row.level,
                    "title": row.title,
                })
        return out

    def _save_order(self):
        order = []
        for i in range(self.lw.count()):
            order.append(self.lw.item(i).data(Qt.UserRole))
        main.save_order(order)

    def _refresh_done_hints(self):
        if not self.cache:
            self.cache = main.load_cache()
        for i in range(self.lw.count()):
            item = self.lw.item(i)
            row = self.lw.itemWidget(item)
            name = item.data(Qt.UserRole)
            if row:
                row.set_done_hint(main.is_done_today(self.cache, name))

    @staticmethod
    def _escape_html(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    @classmethod
    def _highlight_levels(cls, text: str) -> str:
        """把行内 Lv.X 按四档配色包成彩色 span; 返回 HTML。"""
        out, last = [], 0
        for m in re.finditer(r"Lv\.(\d+)", text):
            out.append(cls._escape_html(text[last:m.start()]))
            seg = "Lv.%s" % m.group(1)
            c = main.level_color(m.group(1))
            if c:
                out.append('<span style="color:%s">%s</span>' % (c, cls._escape_html(seg)))
            else:
                out.append(cls._escape_html(seg))
            last = m.end()
        out.append(cls._escape_html(text[last:]))
        return "".join(out)

    def _append_log(self, text, level="normal"):
        color = {"error": "#ff5252", "warn": "#ffb74d", "white": "#ffffff"}.get(level)
        cursor = self.log_view.textCursor()
        cursor.movePosition(QTextCursor.End)
        if color:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            cursor.insertText(text + "\n", fmt)
        else:
            html = self._highlight_levels(text)
            if "<span" in html:
                cursor.insertHtml(html + "<br>")
            else:
                cursor.insertText(text + "\n")
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()

    def on_clear_cache(self):
        """清理确认框: 三按钮三等分 — 全部删除(左, 红)/确认(中)/取消(右)。
        确认: 标记待清理缓存并退出; 全部删除: 二次警告后清空全部本地数据并退出。"""
        if self.sign_worker and self.sign_worker.isRunning():
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("清理缓存")
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(self.style().standardIcon(
            QStyle.SP_MessageBoxWarning).pixmap(32, 32))
        text = QLabel(
            "本次清理将删除以下本地缓存：\n"
            "· 本地头像文件与头像映射；\n"
            "· 各吧元信息缓存（会员数、帖子数、分类、头像链接等）；\n"
            "· 关注清单离线快照。\n\n"
            "以下内容会保留，不会被删除：\n"
            "· 账户登录凭据；\n"
            "· 自定义描述、拖拽排序、当日签到记录。\n\n"
            "清理后程序将自动退出，下次启动需重新联网加载。"
        )
        text.setWordWrap(True)
        head.addWidget(icon)
        head.addWidget(text, 1)
        lay.addLayout(head)

        warn = QLabel("「全部删除」将清空本机所有数据（含账户凭据、描述、排序、缓存），不可恢复。")
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #ff6b6b;")
        lay.addWidget(warn)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_wipe = QPushButton("全部删除")
        btn_wipe.setObjectName("btn_wipe")
        btn_wipe.setStyleSheet(
            "#btn_wipe { color: #ff6b6b; border: 1px solid #ff6b6b;"
            " border-radius: 6px; padding: 6px 12px; }"
            "#btn_wipe:hover { background: #3a2226; }"
        )
        btn_yes = QPushButton("确认")
        btn_no = QPushButton("取消")
        row.addWidget(btn_wipe, 1)
        row.addWidget(btn_yes, 1)
        row.addWidget(btn_no, 1)
        lay.addLayout(row)

        btn_no.clicked.connect(dlg.reject)
        btn_yes.clicked.connect(dlg.accept)
        btn_wipe.clicked.connect(lambda: self._confirm_wipe_all(dlg))
        dlg.exec()

        if dlg.result() == QDialog.Accepted:
            main.mark_cache_pending_clear()
            QApplication.quit()

    def _confirm_wipe_all(self, parent: QDialog):
        """全部删除二次警告框: 确认则标记清空全部本地数据并退出。"""
        box = QMessageBox(self)
        box.setWindowTitle("全部删除")
        box.setText(
            "将删除本机全部数据，且不可恢复：\n"
            "· 账户登录凭据与已保存的全部账户；\n"
            "· 各吧缓存、自定义描述、拖拽排序、当日签到记录；\n"
            "· 头像、头像映射与离线快照。\n\n"
            "确认全部删除并退出？"
        )
        box.setIcon(QMessageBox.Warning)
        btn_yes = box.addButton("确认全部删除", QMessageBox.DestructiveRole)
        btn_no = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(btn_no)
        btns = box.findChild(QDialogButtonBox)
        if btns is not None and btns.layout() is not None:
            btns.layout().setAlignment(Qt.AlignCenter)
        box.exec()
        if box.clickedButton() is btn_yes:
            main.mark_wipe_all()
            parent.close()
            QApplication.quit()

    def on_help_account(self):
        """弹出切换账户操作指引。"""
        text = (
            "一、管理账户（添加 / 重新导入 / 删除）\n"
            "点 A 板块的「管理账户」：可添加新账户、重新导入所选账户、删除所选账户，最多同时保存 %d 个。\n"
            "账户登录态出问题时，选中它点「重新导入…」即可覆盖更新凭据，无需先删除再添加。\n"
            "方式 A · 浏览器登录导入（推荐）：\n"
            "1. 在管理账户对话框点「添加新账户…」（或「重新导入…」）→「浏览器登录导入…」；\n"
            "2. 在弹出的独立页面里登录你的贴吧账号；\n"
            "3. 登录成功后点「读取并导入」，程序自动读取 BDUSS/STOKEN 回填，再点「校验并添加 / 覆盖」。\n\n"
            "方式 B · 手动粘贴 Cookie：\n"
            "1. 在电脑浏览器（Chrome / Edge）打开并登录 https://tieba.baidu.com ；\n"
            "2. 按 F12 →「网络（Network）」面板刷新页面，任选一条发往 tieba.baidu.com 的请求，在请求头 Cookie 中找到；\n"
            "3. 复制 BDUSS 与 STOKEN 两项的值，粘贴到添加账户表单。\n\n"
            "二、切换账户\n"
            "1. 点 A 板块的「切换账户」；\n"
            "2. 下拉选择要使用的账户，点「切换」；程序校验该账户登录态，成功后重建会话并刷新列表；\n"
            "3. 校验失败会弹窗提示且不切换，需重新登录或提取 Cookie。\n\n"
            "三、勾选贴吧\n"
            "· 默认勾选全部关注吧，取消勾选即本次排除；\n"
            "· 按住 Alt 点击某吧的复选框，可只选定该吧（其余自动取消勾选）。\n\n"
            "四、说明\n"
            "· 内嵌浏览器为独立临时环境，不读取也不共享你本机浏览器的 Cookie；\n"
            "· 头像、描述等信息永久缓存到本机以加快加载；缺少信息的吧会在缓存加载后后台补取；\n"
            "· 各账户的元信息、清单快照、自定义描述、排序、当日签到记录分别保存，互不串号；头像全局共享；\n"
            "· Cookie 等同于账号登录凭证，仅保存在本机 config.json，请勿截图、外发或提交到远端仓库。"
            % main.MAX_ACCOUNTS
        )
        box = QMessageBox(self)
        box.setWindowTitle("如何切换账户")
        box.setText(text)
        box.setIcon(QMessageBox.Information)
        box.addButton("知道了", QMessageBox.AcceptRole)
        btns = box.findChild(QDialogButtonBox)
        if btns is not None and btns.layout() is not None:
            btns.layout().setAlignment(Qt.AlignCenter)
        box.exec()

    def _verify_credentials(self, bduss: str, stoken: str, cookies: dict = None):
        """校验凭据登录态; 返回 (ok, 提示)。"""
        if not bduss:
            return False, "BDUSS 为空。"
        try:
            sess = main.build_session({"BDUSS": bduss, "STOKEN": stoken, "cookies": cookies or {}})
            resp = sess.get(main.TBS_URL, timeout=10)
            data = resp.json()
            if int(data.get("is_login", 0)) != 1:
                return False, "登录态失效：BDUSS/STOKEN 可能已过期，请重新提取。"
            return True, "校验通过。"
        except Exception as e:
            return False, "校验异常：%s" % e

    def _add_account_dialog(self, prefill_label: str = ""):
        """录入账户凭据; 校验通过返回 (bduss, stoken, label, cookies), 否则 None。

        prefill_label: 重新导入时带回的原备注名。
        """
        dlg = QDialog(self)
        dlg.setWindowTitle("账户凭据导入")
        form = QFormLayout(dlg)
        ed_label = QLineEdit(); ed_label.setPlaceholderText("备注名（可空）")
        if prefill_label:
            ed_label.setText(prefill_label)
        ed_bduss = QLineEdit(); ed_bduss.setPlaceholderText("粘贴 BDUSS")
        ed_stoken = QLineEdit(); ed_stoken.setPlaceholderText("粘贴 STOKEN（可空）")
        form.addRow("备注", ed_label)
        form.addRow("BDUSS", ed_bduss)
        form.addRow("STOKEN", ed_stoken)

        btn_import = QPushButton("浏览器登录导入…")
        form.addRow("", btn_import)

        captured_cookies = {}

        def _open_import():
            nonlocal captured_cookies
            try:
                dlg_web = LoginImportDialog(dlg)
            except Exception as e:
                self._show_message("提示", "内嵌浏览器不可用：%s" % e, QMessageBox.Warning)
                return

            def _on_captured(bd, st, ck):
                ed_bduss.setText(bd)
                ed_stoken.setText(st)
                captured_cookies = ck

            dlg_web.captured.connect(_on_captured)
            dlg_web.exec()
        btn_import.clicked.connect(_open_import)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("校验并覆盖" if prefill_label else "校验并添加")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        form.addRow(btns)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        if dlg.exec() != QDialog.Accepted:
            return None
        bduss = ed_bduss.text().strip()
        stoken = ed_stoken.text().strip()
        label = ed_label.text().strip()
        ok, msg = self._verify_credentials(bduss, stoken, captured_cookies)
        if not ok:
            self._show_message("提示", msg, QMessageBox.Warning)
            return None
        return bduss, stoken, label, captured_cookies

    def _apply_account(self):
        """按当前配置重建会话/缓存状态, 清界面后离线快照 + 后台刷新。"""
        self.cfg = main.load_config()
        self.sess = None
        self.tbs = None
        self.cache = main.load_cache()
        self._has_success = False
        self._quit_clicks = 0
        self._apply_quit_style()
        self.lw.clear()
        self._append_log("==========", "white")
        self._load_snapshot_then_refresh()
        self._append_log("已切换到账户：%s" % self.cfg.get("account_label", ""))

    def on_manage_account(self):
        """管理账户: 添加新账户、删除账户, 上限 MAX_ACCOUNTS。"""
        if self.sign_worker and self.sign_worker.isRunning():
            return
        if self.fetch_worker and self.fetch_worker.isRunning():
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("管理账户")
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("已保存的账户（最多 %d 个）：双击「名称」可自定义改名。" % main.MAX_ACCOUNTS))

        tree = QTreeWidget()
        tree.setColumnCount(2)
        tree.setHeaderLabels(["序号", "名称"])
        tree.setRootIsDecorated(False)
        tree.setUniformRowHeights(True)
        tree.setEditTriggers(QTreeWidget.NoEditTriggers)
        tree.header().setStretchLastSection(True)
        tree.setColumnWidth(0, 90)
        lay.addWidget(tree, 1)

        rowbtns = QHBoxLayout()
        btn_add = QPushButton("添加新账户…")
        btn_reimport = QPushButton("重新导入…")
        btn_del = QPushButton("删除所选")
        rowbtns.addWidget(btn_add)
        rowbtns.addWidget(btn_reimport)
        rowbtns.addWidget(btn_del)
        rowbtns.addStretch(1)
        lay.addLayout(rowbtns)

        btns = QDialogButtonBox(QDialogButtonBox.Close)
        btns.button(QDialogButtonBox.Close).setText("关闭")
        lay.addWidget(btns)

        def _display_name(a):
            # 与切换账户下拉一致: 名称（6位标识码）
            return "%s（%s）" % (a.get("label") or "未命名", a.get("id", "")[:6])

        def _reload():
            accounts, current, _ = main.load_accounts()
            tree.clear()
            for idx, a in enumerate(accounts):
                item = QTreeWidgetItem()
                item.setText(0, "账户%d" % (idx + 1))
                name = _display_name(a)
                if a.get("id") == current:
                    name += "  · 当前"
                item.setText(1, name)
                item.setData(1, Qt.UserRole, a.get("id"))
                tree.addTopLevelItem(item)
            btn_add.setEnabled(len(accounts) < main.MAX_ACCOUNTS)

        def _begin_rename(item, _col):
            aid = item.data(1, Qt.UserRole)
            accounts, _, _ = main.load_accounts()
            acc = next((a for a in accounts if a.get("id") == aid), None)
            if acc is None:
                return
            edit = _RenameEdit(acc.get("label", ""))
            edit.setPlaceholderText("自定义名称")

            def _commit():
                main.rename_account(aid, edit.text())
                _reload()

            def _cancel():
                _reload()

            edit.commit.connect(_commit)
            edit.cancel.connect(_cancel)
            # 清除原树项文本, 避免与行内编辑器叠加重影
            item.setText(1, "")
            tree.setItemWidget(item, 1, edit)
            edit.setFocus()
            edit.selectAll()

        tree.itemDoubleClicked.connect(_begin_rename)

        def _add():
            accounts, _, _ = main.load_accounts()
            if len(accounts) >= main.MAX_ACCOUNTS:
                self._show_message("提示", "最多同时保存 %d 个账户，请先删除一个。" % main.MAX_ACCOUNTS,
                                   QMessageBox.Warning)
                return
            res = self._add_account_dialog()
            if not res:
                return
            bduss, stoken, label, cookies = res
            main.add_account(bduss, stoken, label, cookies)
            _reload()

        def _reimport():
            item = tree.currentItem()
            if not item:
                self._show_message("提示", "请先选择要重新导入的账户。", QMessageBox.Warning)
                return
            aid = item.data(1, Qt.UserRole)
            accounts, current, _ = main.load_accounts()
            acc = next((a for a in accounts if a.get("id") == aid), None)
            if acc is None:
                return
            res = self._add_account_dialog(prefill_label=acc.get("label", ""))
            if not res:
                return
            bduss, stoken, label, cookies = res
            ok, _, msg = main.reimport_account(aid, bduss, stoken, label, cookies)
            if not ok:
                self._show_message("提示", msg, QMessageBox.Warning)
                return
            _reload()
            if aid == current:
                self._apply_account()
            self._show_message("提示", msg, QMessageBox.Information)

        def _del():
            item = tree.currentItem()
            if not item:
                self._show_message("提示", "请先选择要删除的账户。", QMessageBox.Warning)
                return
            aid = item.data(1, Qt.UserRole)
            accounts, current, _ = main.load_accounts()
            if len(accounts) <= 1:
                self._show_message("提示", "至少保留一个账户，无法删除。", QMessageBox.Warning)
                return
            acc = next((a for a in accounts if a.get("id") == aid), None)
            name = (acc.get("label") or "未命名") if acc else "该账户"
            box = QMessageBox(self)
            box.setWindowTitle("删除账户")
            box.setText("确定删除账户「%s」？\n其本地缓存（清单/元信息/排序/描述/当日签到）将一并清除。" % name)
            box.setIcon(QMessageBox.Warning)
            btn_yes = box.addButton("删除", QMessageBox.DestructiveRole)
            btn_no = box.addButton("取消", QMessageBox.RejectRole)
            box.setDefaultButton(btn_no)
            btns_box = box.findChild(QDialogButtonBox)
            if btns_box is not None and btns_box.layout() is not None:
                btns_box.layout().setAlignment(Qt.AlignCenter)
            box.exec()
            if box.clickedButton() is not btn_yes:
                return
            main.delete_account(aid)
            _reload()
            if aid == current:
                self._apply_account()

        btn_add.clicked.connect(_add)
        btn_reimport.clicked.connect(_reimport)
        btn_del.clicked.connect(_del)
        btns.rejected.connect(dlg.reject)
        btns.accepted.connect(dlg.accept)
        _reload()
        dlg.exec()

    def on_switch_account(self):
        if self.sign_worker and self.sign_worker.isRunning():
            return
        if self.fetch_worker and self.fetch_worker.isRunning():
            return

        accounts, current, _ = main.load_accounts()
        dlg = QDialog(self)
        dlg.setWindowTitle("切换账户")
        lay = QVBoxLayout(dlg)
        combo = QComboBox()
        for a in accounts:
            combo.addItem("%s（%s）" % (a.get("label") or "未命名", a.get("id", "")[:6]), a.get("id"))
        for i in range(combo.count()):
            if combo.itemData(i) == current:
                combo.setCurrentIndex(i)
                break
        lay.addWidget(QLabel("选择要切换的账户："))
        lay.addWidget(combo)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("切换")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        lay.addWidget(btns)

        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        if dlg.exec() != QDialog.Accepted:
            return

        aid = combo.currentData()
        if not aid:
            self._show_message("提示", "没有可切换的账户，请先添加。", QMessageBox.Warning)
            return
        accounts, _, _ = main.load_accounts()
        acc = next((a for a in accounts if a.get("id") == aid), None)
        if acc is None:
            return
        ok, msg = self._verify_credentials(acc.get("BDUSS", ""), acc.get("STOKEN", ""))
        if not ok:
            self._show_message("提示", "该账户登录态失效：%s" % msg, QMessageBox.Warning)
            return
        main.save_accounts(accounts, aid)
        self._apply_account()

    def _apply_quit_style(self):
        """退出按钮样式: 未完成签到为浅色(三击退出), 有成功签到后为白色(单击退出)。"""
        if self._has_success:
            self.btn_quit.setStyleSheet("color: #f0f0f0;")
            self.btn_quit.setText("退出程序")
        else:
            self.btn_quit.setStyleSheet("color: #7d828c;")
            self.btn_quit.setText("退出程序")

    def on_restart(self):
        """重启程序: 拉起新进程后退出当前; 签到/拉取进行中不允许重启。"""
        if self.sign_worker and self.sign_worker.isRunning():
            self._show_message("提示", "正在签到中，请等待签到结束后再重启。")
            return
        if self.fetch_worker and self.fetch_worker.isRunning():
            self._show_message("提示", "正在获取贴吧信息，请稍候再重启。")
            return
        if getattr(sys, "frozen", False):
            prog, args = sys.executable, sys.argv[1:]
        else:
            prog, args = sys.executable, sys.argv
        QProcess.startDetached(prog, args)
        QApplication.quit()

    def on_quit(self):
        """退出: 有成功签到单击退出; 否则需三击确认。"""
        if self._has_success:
            QApplication.quit()
            return
        self._quit_clicks += 1
        left = 3 - self._quit_clicks
        if left > 0:
            self.btn_quit.setText("退出程序（再点 %d 次）" % left)
            self.lbl_status.setText("再点击 %d 次退出程序。" % left)
            self._append_log("退出需再点击 %d 次。" % left)
        else:
            QApplication.quit()

    def _show_message(self, title, text, icon=QMessageBox.Information):
        """单按钮提示框, 确认按钮水平居中。"""
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(icon)
        box.addButton("确定", QMessageBox.AcceptRole)
        btns = box.findChild(QDialogButtonBox)
        if btns is not None and btns.layout() is not None:
            btns.layout().setAlignment(Qt.AlignCenter)
        box.exec()

    def _load_snapshot_then_refresh(self):
        """启动先用本地快照离线填充界面, 再后台联网刷新更新。"""
        snapshot = main.load_list_snapshot()
        if snapshot:
            self._populate(snapshot)
            self.lbl_status.setText("已从本地缓存加载 %d 个贴吧。" % len(snapshot))
            self._append_log("已从本地缓存加载 %d 个贴吧，正在后台刷新…" % len(snapshot))
        self.on_refresh()

    # ---------- 刷新列表 ----------
    def on_refresh(self):
        if self.fetch_worker and self.fetch_worker.isRunning():
            self.lbl_status.setText("正在刷新中，请稍候…")
            self._append_log("正在刷新列表，请稍候…")
            return
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("刷新中…")
        self.lbl_status.setText("正在拉取关注列表…")
        self._append_log("开始刷新列表，正在联网获取…")
        self._append_log("关注的贴吧越多加载速度可能越慢哦……", "warn")
        self.fetch_worker = FetchWorker()
        self.fetch_worker.forums_ready.connect(self._on_forums)
        self.fetch_worker.failed.connect(self._on_fetch_failed)
        self.fetch_worker.start()

    def _on_forums(self, payload):
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("获取贴吧信息")
        if not isinstance(payload, dict):
            self.lbl_status.setText("拉取失败")
            self._append_log("错误：刷新返回数据格式异常，请重试。", "error")
            return
        forums = payload.get("forums", [])
        missing_desc = payload.get("missing_desc", [])
        missing_avatar = payload.get("missing_avatar", [])
        deltas = main.update_thread_counts(forums)
        for f in forums:
            if isinstance(f, dict):
                f["thread_delta"] = deltas.get(f.get("name"))
        self._populate(forums)
        self.lbl_status.setText("共 %d 个关注贴吧。" % len(forums))
        self._append_log("拉取到关注贴吧 %d 个。" % len(forums))
        if missing_desc:
            self._append_log("缺少描述、已尝试补取仍未获取：%s" % "、".join(missing_desc), "warn")
        if missing_avatar:
            self._append_log("缺少头像、已尝试补取仍未获取：%s" % "、".join(missing_avatar), "warn")

    def _on_fetch_failed(self, msg):
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("获取贴吧信息")
        self.lbl_status.setText("拉取失败")
        self._append_log("错误：" + msg, "error")
        self._show_message("提示", msg, QMessageBox.Warning)

    # ---------- 自动签到 ----------
    def _refresh_auto_btn_text(self):
        self.btn_auto.setText("自动签到：%s" % ("开" if self.btn_auto.isChecked() else "关"))

    def on_toggle_auto_sign(self, checked):
        main.set_auto_sign(checked)
        self._refresh_auto_btn_text()
        if checked:
            self._append_log("已开启自动签到：下次启动程序将自动签到。")
        else:
            self._append_log("已关闭自动签到。")

    def _maybe_auto_sign(self):
        """启动后按开关自动触发一次签到; 列表仍在刷新则稍后重试。"""
        if not main.get_auto_sign():
            return
        if self.sign_worker and self.sign_worker.isRunning():
            return
        if self.fetch_worker and self.fetch_worker.isRunning():
            QTimer.singleShot(1500, self._maybe_auto_sign)
            return
        if self.lw.count() == 0:
            return
        self._auto_run = True
        self.on_start()

    def _show_auto_exit_box(self):
        """自动签到结束后的 6 秒倒计时警告框: 点「取消」留下, 超时未点则退出。"""
        self._auto_run = False
        box = QMessageBox(self)
        box.setWindowTitle("签到完成")
        box.setIcon(QMessageBox.Warning)
        remain = 6
        btn_cancel = box.addButton("取消", QMessageBox.AcceptRole)
        box.setDefaultButton(btn_cancel)

        state = {"remain": remain}
        cancelled = {"v": False}
        timer = QTimer(box)

        def _force_quit():
            # 兜底: 6 秒到点无论对话框状态如何, 直接退出程序
            if not cancelled["v"]:
                QApplication.quit()

        def _tick():
            state["remain"] -= 1
            if state["remain"] <= 0:
                timer.stop()
                box.reject()  # 关闭对话框以结束 exec
                return
            box.setText("自动签到已完成。%d 秒内点击「取消」可留在程序，否则程序将自动退出。"
                        % state["remain"])

        box.setText("自动签到已完成。%d 秒内点击「取消」可留在程序，否则程序将自动退出。"
                    % remain)
        timer.timeout.connect(_tick)
        timer.start(1000)
        QTimer.singleShot(remain * 1000, _force_quit)
        box.exec()
        timer.stop()
        if box.clickedButton() is btn_cancel:
            cancelled["v"] = True
        else:
            QApplication.quit()

    # ---------- 开始签到 ----------
    def on_start(self):
        if self.sign_worker and self.sign_worker.isRunning():
            return

        auto = self._auto_run
        targets = self._checked_targets()
        if not targets:
            self._auto_run = False
            if auto:
                self._append_log("没有勾选任何贴吧，本次自动签到未执行。")
            else:
                self._show_message("提示", "没有勾选任何贴吧，请先勾选需要签到的吧。")
            return

        # 当日已签到的吧直接跳过, 不重复操作
        self.cache = main.load_cache()
        skipped = [t for t in targets if main.is_done_today(self.cache, t["name"])]
        todo = [t for t in targets if not main.is_done_today(self.cache, t["name"])]
        for t in skipped:
            self._append_log("[%s] 今日已签到，跳过。" % t["name"])
        if not todo:
            self._append_log("所选贴吧今日均已签到，无需操作。")
            self._has_success = True
            self._apply_quit_style()
            if auto:
                # 自动签到视为已完成: 弹 6 秒倒计时退出框, 不弹普通提示框
                self._show_auto_exit_box()
            else:
                self._show_message("提示", "所选贴吧今日均已签到。")
            return

        # 未刷新过列表时, 先在本地完成登录校验并取 tbs
        if self.sess is None or not self.tbs:
            try:
                self.cfg = main.load_config()
            except SystemExit:
                self._auto_run = False
                if auto:
                    self._append_log("自动签到未能开始：未找到配置文件，请先填写凭据。", "error")
                else:
                    self._show_message("提示", "未找到 config.json，请先填写凭据。", QMessageBox.Warning)
                return
            if not self.cfg.get("BDUSS"):
                self._auto_run = False
                if auto:
                    self._append_log("自动签到未能开始：BDUSS 为空，请先填入凭据。", "error")
                else:
                    self._show_message("提示", "BDUSS 为空，请先在 config.json 填入凭据。", QMessageBox.Warning)
                return
            self.sess = main.build_session(self.cfg)
            try:
                resp = self.sess.get(main.TBS_URL, timeout=10)
                data = resp.json()
                if int(data.get("is_login", 0)) != 1:
                    self._auto_run = False
                    if auto:
                        self._append_log("自动签到未能开始：登录态失效，请重新提取 Cookie。", "error")
                    else:
                        self._show_message("提示", "登录态失效，请重新提取 Cookie。", QMessageBox.Warning)
                    return
                self.tbs = data.get("tbs", "")
            except Exception as e:
                self._auto_run = False
                if auto:
                    self._append_log("自动签到未能开始：登录校验异常：%s" % e, "error")
                else:
                    self._show_message("提示", "登录校验异常：%s" % e, QMessageBox.Warning)
                return

        self._set_busy(True)
        self._append_log("开始签到，本次 %d 个贴吧。" % len(todo))
        self.sign_worker = SignWorker(self.cfg, self.sess, self.tbs, todo)
        self.sign_worker.log.connect(self._append_log)
        self.sign_worker.progress.connect(lambda p: self.lbl_status.setText(p))
        self.sign_worker.finished_run.connect(self._on_sign_done)
        self.sign_worker.start()

    def _set_busy(self, busy):
        self.btn_start.setEnabled(not busy)
        self.btn_refresh.setEnabled(not busy)
        self.btn_check_all.setEnabled(not busy)
        self.btn_uncheck_all.setEnabled(not busy)

    def _on_sign_done(self, stats, failures, risk, results):
        self._set_busy(False)
        # 本次有成功签到, 或所选吧今日均已签到 -> 退出按钮解锁为白色, 单击即可退出
        if stats.get("success", 0) >= 1 or stats.get("signed", 0) >= 1:
            self._has_success = True
            self._apply_quit_style()
        # 本次成功 / 已签到的吧写入当日缓存
        for kw, status in results:
            if status in ("success", "signed"):
                main.mark_done(self.cache, kw)
        self._refresh_done_hints()
        self.lbl_status.setText("签到结束")
        summary = "签到完成：成功 %d，已签到 %d，失败 %d。" % (
            stats["success"], stats["signed"], stats["failed"])
        self._append_log("=" * 30)
        self._append_log(summary)
        if failures:
            self._append_log("失败明细：", "warn")
            for kw, msg in failures:
                self._append_log("  - %s: %s" % (kw, msg), "error")
        if risk:
            summary += "\n本次因风控/验证码中止，未完成全部签到。"

        # 自动签到: 弹 6 秒倒计时退出框, 不展示常规汇总按钮框
        if self._auto_run:
            self._auto_run = False
            self._show_auto_exit_box()
            return

        box = QMessageBox(self)
        box.setWindowTitle("签到结束")
        box.setText(summary)
        box.setIcon(QMessageBox.Warning if (risk or stats["failed"] > 0)
                    else QMessageBox.Information)
        btn_quit = box.addButton("退出", QMessageBox.DestructiveRole)
        btn_ok = box.addButton("确定", QMessageBox.AcceptRole)
        box.setDefaultButton(btn_ok)
        box.exec()
        if box.clickedButton() is btn_quit:
            QApplication.quit()


def run():
    app = QApplication(sys.argv)
    # 退出时真正删盘: 无论点窗口关闭还是弹窗"退出", 都走此兜底清理
    app.aboutToQuit.connect(main.purge_pending_cache)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run()
