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
import math
import random
import json
import ssl
import shutil
import zipfile
import tempfile
import subprocess
import threading
from datetime import date, datetime
import urllib.request
import urllib.error
import urllib.parse

# 复用 certifi 根证书构造 TLS 上下文(与 requests 同源), 标准库发起 HTTPS 请求
try:
    import certifi
    _SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except Exception:
    _SSL_CONTEXT = ssl.create_default_context()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PYLIB_DIR = os.path.join(BASE_DIR, ".pylibs")
if os.path.isdir(PYLIB_DIR):
    sys.path.insert(0, PYLIB_DIR)
sys.path.insert(0, BASE_DIR)

import main  # 复用底层签到逻辑

from PySide6.QtCore import Qt, QThread, Signal, QSize, QPoint, QEvent, QTimer, QModelIndex, QUrl, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QPixmap, QPainter, QColor, QFont, QTextCursor, QTextCharFormat, QDesktopServices, QMovie, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QListWidget, QListWidgetItem, QTextBrowser,
    QMessageBox, QGroupBox, QCheckBox, QFrame, QLineEdit,
    QDialogButtonBox, QComboBox, QDialog, QFormLayout, QSplitter,
    QTreeWidget, QTreeWidgetItem, QStyle, QMenu, QFileDialog,
    QGraphicsOpacityEffect,
)


# 日志分隔线固定样式
SEP_LINE = "=====——====="

# 应用版本号(显示在右下角)
APP_VERSION = "v1.7.0"
# GitHub 仓库主页(最新版本提示框提供入口)
REPO_URL = "https://github.com/Jmjbi/tieba-sign"

# ---------- 界面文案双语字典 ----------
TRANS = {
    "zh": {
        "window_title": "贴吧自动签到",
        "f1_hint": "按 F1 显示使用说明",
        "alt_hint": "Alt+点击：勾选少则全选，多则单选",
        "clear_btn": "清理缓存",
        "cloud_btn": "云端补全",
        "cloud_checking": "正在从云端补全缺失信息…",
        "cloud_done": "云端补全完成：补全描述 %s 个、头像 %s 个。",
        "cloud_desc_list": "补全描述：%s",
        "cloud_avatar_list": "补全头像：%s",
        "cloud_none": "云端索引中没有可补全的信息。",
        "cloud_none_list": "仍缺少信息：%s",
        "cloud_error": "云端补全失败：%s",
        "cloud_network": "云端连接失败，请检查网络后重试。",
        "cloud_empty_list": "当前列表为空，暂无可补全的贴吧。",
        "auto_on": "自动签到：开",
        "auto_off": "自动签到：关",
        "auto_tip": "开启后：程序启动或切换账户时，都会自动签到一次。",
        "cloud_tip": "从云端公开索引，补全当前列表里缺失的描述与头像；纯只读下载，不上报凭据和关注清单，已有本地内容不会被覆盖。",
        "start_tip": "为当前已勾选的贴吧批量签到；移动接口优先，失败自动回退 PC 接口。签到中可点「停止签到」中止。",
        "quit_tip": "关闭程序。尚未完成签到时需连续点击确认；已有成功签到后单击即可退出。",
        "scheme_tip": "签到速度档位：极速 / 快速 / 均衡 / 稳健为并发同时签到（越快并发越高，依次 8 / 6 / 5 / 3 线程）；最末「串行」逐条签到，最不易触发风控，账号敏感时使用。",
        "scheme_label": "签到速度：",
        "scheme_lv1": "极速",
        "scheme_lv2": "快速",
        "scheme_lv3": "均衡",
        "scheme_lv4": "稳健",
        "scheme_lv5": "串行",
        "log_scheme": "签到方式已切换：%s",
        "group_a": "A · 关注的吧",
        "group_b": "B · 事件窗口",
        "refresh_btn": "获取贴吧信息",
        "cancel_btn": "取消",
        "cancelling": "取消中…",
        "fetch_cancelled": "已取消列表获取。",
        "threads_cancelled": "已取消新帖子获取。",
        "manage": "管理账户",
        "switch": "切换账户",
        "start": "开始签到",
        "stop": "停止签到",
        "quit": "退出程序",
        "check_update": "检查更新",
        "update_checking": "正在检查更新…",
        "update_latest": "当前已是最新版本（%s）。",
        "update_new": "发现新版本 %s（当前 %s）。\n前往 Release 页面下载更新。",
        "update_repo": "访问仓库",
        "update_error": "检查更新失败：%s",
        "update_network": "网络连接失败，请检查网络后重试。",
        "update_no_tag": "未能解析到版本号。",
        "update_download": "下载并更新",
        "update_later": "暂不",
        "update_downloading": "正在下载更新：%s / %s MB",
        "update_extracting": "正在解压更新包…",
        "update_ready": "更新包已就绪，即将重启并完成更新。",
        "update_fail": "更新下载失败：%s",
        "update_open_page": "前往 Release 页",
        "status_ready": "就绪",
        "menu_top": "移至最上方",
        "menu_up": "向上一行",
        "menu_down": "向下一行",
        "menu_bottom": "移至最下方",
        "acc_up_tip": "切换至上一账户",
        "acc_down_tip": "切换至下一账户",
        "menu_browse": "去吧里逛逛",
        "menu_new_top": "看新帖子",
        "menu_new_reset": "恢复顺序",
        "menu_new_threads": "查看新帖子",
        "menu_new_threads_one": "查看当前吧新帖子",
        "thread_cancel_op": "取消操作",
        "thread_fetching_one": "正在获取%s的新帖子中……",
        "avatar_refresh": "重新获取头像",
        "avatar_refresh_ok": "[%s] 头像已重新获取。",
        "avatar_refresh_fail": "[%s] 云端索引未取到头像。",
        "avatar_upload": "本地上传头像",
        "avatar_upload_ok": "[%s] 已使用本地图片作为头像。",
        "avatar_upload_fail": "[%s] 本地图片读取失败，或不是支持的图片格式。",
        "avatar_reset": "返回默认头像",
        "desc_reset": "返回默认描述",
        "avatar_file_filter": "图片文件 (*.jpg *.jpeg *.png *.gif *.webp)",
        "menu_refresh_desc": "重新获取简介",
        "menu_hide": "隐藏此吧",
        "menu_unhide": "取消隐藏此吧",
        "hint_toggle_hidden": "提示：按 Alt+Q 可显示 / 隐藏已隐藏的吧。",
        "desc_refresh_ok": "[%s] 简介已重新获取。",
        "desc_refresh_empty": "[%s] 该吧未填写简介。",
        "desc_refresh_fail": "[%s] 简介获取失败。",
        "desc_empty": "暂无描述",
        "desc_missing": "未获取到描述",
        "tip_threads": "帖子 %s",
        "tip_edit": "双击或按 F2 编辑描述",
        "exp": "当前经验 %s",
        "badge_done": "已签到",
        "badge_undone": "未签到",
        "thread_none": "无新帖子",
        "thread_delta": "较上次刷新 +%d 帖",
        "thread_fetching": "正在获取各贴吧新帖子中……",
        "log_new_threads": "有新帖子：%s",
        "link_hint": "点击去逛贴吧",
        "name_suffix": "%s 吧",
        "status_done": "今日状态：%s",
        "clear_title": "清理缓存",
        "clear_body": (
            "本次清理将删除以下本地缓存：\n"
            "· 本地头像文件与头像映射；\n"
            "· 各吧元信息缓存（帖子数、分类、头像链接等）；\n"
            "· 关注清单离线快照。\n\n"
            "以下内容会保留，不会被删除：\n"
            "· 账户登录凭据；\n"
            "· 自定义描述、拖拽排序、当日签到记录。\n\n"
            "清理后程序将自动退出，下次启动需重新联网加载。"
        ),
        "clear_warn": "「全部删除」将清空本机所有数据（含账户凭据、描述、排序、缓存），不可恢复。",
        "wipe": "全部删除",
        "confirm": "确认",
        "cancel": "取消",
        "wipe_title": "全部删除",
        "wipe_body": (
            "将删除本机全部数据，且不可恢复：\n"
            "· 账户登录凭据与已保存的全部账户；\n"
            "· 各吧缓存、自定义描述、拖拽排序、当日签到记录；\n"
            "· 头像、头像映射与离线快照。\n\n"
            "确认全部删除并退出？"
        ),
        "wipe_yes": "确认全部删除",
        "help_title": "如何切换账户",
        "help_ok": "知道了",
        "help_body": (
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
            "· 按住 Alt 点击复选框：当前勾选不超过一半则全选所有，超过一半则只选定当前吧。\n\n"
            "四、说明\n"
            "· 内嵌浏览器为独立临时环境，不读取也不共享你本机浏览器的 Cookie；\n"
            "· 头像、描述等信息永久缓存到本机以加快加载；缺少信息的吧会在缓存加载后后台补取；\n"
            "· 各账户的元信息、清单快照、自定义描述、排序、当日签到记录分别保存，互不串号；头像全局共享；\n"
            "· Cookie 等同于账号登录凭证，仅保存在本机 config.json，请勿截图、外发或提交到远端仓库。"
        ),
        "sc_help_title": "快捷键",
        "sc_help_body": (
            "F1　查看本快捷键说明\n"
            "F3　切换上一账户\n"
            "F4　切换下一账户\n"
            "F5　开启 / 关闭自动签到\n"
            "F6　开始 / 取消查看新帖子\n"
            "Alt+Q　显示 / 隐藏已隐藏的吧"
        ),
        "import_title": "账户凭据导入",
        "label_ph": "备注名（可空）",
        "bduss_ph": "粘贴 BDUSS",
        "stoken_ph": "粘贴 STOKEN（可空）",
        "label_row": "备注",
        "import_btn": "浏览器登录导入…",
        "ok_add": "校验并添加",
        "ok_overwrite": "校验并覆盖",
        "tip": "提示",
        "manage_title": "管理账户",
        "manage_hint": "已保存的账户（最多 %d 个）：双击「名称」可自定义改名。",
        "col_index": "序号",
        "col_name": "名称",
        "add": "添加新账户…",
        "reimport": "重新导入…",
        "del": "删除所选",
        "close": "关闭",
        "cur_mark": "  · 当前",
        "account_n": "账户%d",
        "unnamed": "未命名",
        "max_acc": "最多同时保存 %d 个账户，请先删除一个。",
        "select_reimport": "请先选择要重新导入的账户。",
        "select_del": "请先选择要删除的账户。",
        "keep_one": "至少保留一个账户，无法删除。",
        "del_title": "删除账户",
        "del_body": "确定删除账户「%s」？\n其本地缓存（清单/元信息/排序/描述/当日签到）将一并清除。",
        "del_yes": "删除",
        "switch_title": "切换账户",
        "switch_prompt": "选择要切换的账户：",
        "switch_ok": "切换",
        "no_account": "没有可切换的账户，请先添加。",
        "verify_ok": "校验通过。",
        "verify_empty": "BDUSS 为空。",
        "verify_expired": "登录态失效：BDUSS/STOKEN 可能已过期，请重新提取。",
        "verify_no_tbs": "登录态校验未返回有效令牌，请重新提取 Cookie。",
        "verify_err": "校验异常：%s",
        "msg_ok": "确定",
        "log_switched": "已切换到账户：%s",
        "account_banner": "── 账户：%s ──",
        "log_uncaught": "未捕获异常：%s",
        "log_progress": "(%d/%d) 正在签到：%s",
        "log_bonus": "本次签到 %s · 已连续签到 %s",
        "cont_day": "%s 天",
        "log_already": "今日已签到 · %s",
        "log_risk": "触发风控/验证码，为保护账号中止后续签到。",
        "log_skip": "[%s] 今日已签到，跳过。",
        "log_all_done": "所选贴吧今日均已签到，无需操作。",
        "log_start": "开始签到，本次 %d 个贴吧。",
        "log_summary": "签到完成：成功 %d，已签到 %d，失败 %d。",
        "log_stopped": "已手动停止签到，未完成的吧保留为未签到。",
        "log_total_wall": "本轮端到端总耗时：%s",
        "log_fail_detail": "失败明细：",
        "log_no_forum_auto": "没有勾选任何贴吧，本次自动签到未执行。",
        "log_no_forum_manual": "没有勾选任何贴吧，请先勾选需要签到的吧。",
        "log_no_config_auto": "自动签到未能开始：未找到配置文件，请先填写凭据。",
        "log_no_bduss_auto": "自动签到未能开始：BDUSS 为空，请先填入凭据。",
        "log_expired_auto": "自动签到未能开始：登录态失效，请重新提取 Cookie。",
        "log_verify_err_auto": "自动签到未能开始：登录校验异常：%s",
        "log_snapshot": "已从本地缓存加载 %d 个贴吧。",
        "log_snapshot2": "已从本地缓存加载 %d 个贴吧，正在后台刷新…",
        "refresh_busy": "正在刷新中，请稍候…",
        "busy_sign_or_fetch": "签到或列表拉取进行中，请稍候…",
        "fetching_list": "正在拉取关注列表…",
        "join_sep": "、",
        "log_refresh_start": "开始刷新列表，正在联网获取…",
        "log_slow": "关注的贴吧越多加载速度可能越慢哦……",
        "log_format_err": "错误：刷新返回数据格式异常，请重试。",
        "log_fetched": "共 %d 个关注贴吧。",
        "log_fetched2": "拉取到关注贴吧 %d 个。",
        "log_missing_info": "缺少信息、已尝试补取仍未获取：%s",
        "log_fetch_failed": "错误：%s",
        "log_auto_on": "已开启自动签到：下次启动程序将自动签到。",
        "log_auto_off": "已关闭自动签到。",
        "log_exit_clicks": "退出需再点击 %d 次。",
        "status_click_exit": "再点击 %d 次退出程序。",
        "quit_confirm": "退出程序（再点 %d 次）",
        "auto_exit_title": "签到完成",
        "auto_switch_text": "自动签到已完成。账户「%s」今日尚未签到，%d 秒内点击「取消」可留在程序，否则将自动切换到该账户并签到。",
        "auto_finish_text": "%d 秒内无操作将自动退出；点击「确定」关闭提示，点击「退出」退出程序。",
        "cross_review_title": "发现新增关注吧",
        "cross_review_text": "发现别的账户另有新增关注吧，是否签到？",
        "review_running": "正在复核其他账户的关注列表……",
        "review_found": "复核完成：发现 %d 个账户另有未签到的关注吧。",
        "review_none": "复核完成：其他账户今日均无新增关注吧。",
        "sign_done_title": "签到结束",
        "sign_stopped_title": "已停止签到",
        "sign_quit": "退出",
        "sign_ok": "确定",
        "risk_summary": "本次因风控/验证码中止，未完成全部签到。",
        "fetch_no_bduss": "config.json 中 BDUSS 为空，请先从浏览器 Cookie 提取填入。",
        "fetch_expired": "登录态失效：BDUSS/STOKEN 可能已过期，请重新提取 Cookie。",
        "fetch_no_tbs": "未获取到 tbs 令牌，返回：%s",
        "fetch_redirect": "登录会话不完整或已失效：被反复跳转至登录页（重定向超限），请在「管理账户」重新登录导入。",
        "fetch_exc": "拉取关注列表异常：%s",
        "import_dlg_title": "浏览器登录导入",
        "import_dlg_tip": "在下方页面登录你的贴吧账号；登录成功后点「读取并导入」。凭证仅保存在本机。",
        "import_wait": "尚未读取到登录凭证。",
        "import_read": "读取并导入",
        "import_detected": "检测到 BDUSS，可点「读取并导入」。",
        "import_no_bduss": "未读取到 BDUSS，请确认已在页面内登录成功后再试。",
        "import_done": "已读取到登录凭证。",
        "import_fail": "读取失败：%s",
        "import_unavailable": "内嵌浏览器不可用：%s",
        "reimport_ok": "重新导入成功。",
        "ri_not_found": "未找到原账户。",
        "ri_empty_bduss": "BDUSS 为空。",
        "ri_dup": "新登录态对应的账户已在列表中（%s），无需重复导入。",
        "fetch_failed_status": "拉取失败",
        "status_sign_done": "签到结束",
        "manual_no_config": "未找到 config.json，请先填写凭据。",
        "manual_no_bduss": "BDUSS 为空，请先在 config.json 填入凭据。",
        "manual_expired": "登录态失效，请重新提取 Cookie。",
        "manual_verify_err": "登录校验异常：%s",
        "manual_all_done": "所选贴吧今日均已签到。",
        "placeholder_custom": "自定义名称",
        "menu_copy": "复制",
        "menu_copy_link": "复制链接地址",
        "menu_select_all": "全选",
        "menu_clear_log": "清理屏幕输出",
    },
    "en": {
        "window_title": "Tieba Auto Sign",
        "f1_hint": "Press F1 for help",
        "alt_hint": "Alt+click: all when few checked, one when many",
        "clear_btn": "Clear cache",
        "cloud_btn": "Cloud fill",
        "cloud_checking": "Fetching missing info from cloud…",
        "cloud_done": "Cloud update done: %s desc(s), %s avatar(s) filled.",
        "cloud_desc_list": "Descriptions filled: %s",
        "cloud_avatar_list": "Avatars filled: %s",
        "cloud_none": "No matching info in the cloud index.",
        "cloud_none_list": "Still missing info: %s",
        "cloud_error": "Cloud update failed: %s",
        "cloud_network": "Cloud connection failed; check your network and retry.",
        "cloud_empty_list": "The list is empty; nothing to fill.",
        "auto_on": "Auto sign: On",
        "auto_off": "Auto sign: Off",
        "auto_tip": "When enabled, signs in automatically on startup and after switching accounts.",
        "cloud_tip": "Fill in missing descriptions and avatars for the current list from the public cloud index. Read-only; no credentials or followed list are uploaded, and existing local content is kept.",
        "start_tip": "Batch-sign the checked forums. Mobile API first, falling back to PC API on failure. Stop mid-way with Stop signing.",
        "quit_tip": "Quit the app. If signing has not finished, click again to confirm; once a forum signed successfully, a single click exits.",
        "group_a": "A · Followed forums",
        "group_b": "B · Event log",
        "refresh_btn": "Refresh info",
        "cancel_btn": "Cancel",
        "cancelling": "Cancelling…",
        "fetch_cancelled": "List fetch cancelled.",
        "threads_cancelled": "New post fetch cancelled.",
        "manage": "Manage accounts",
        "switch": "Switch account",
        "start": "Start signing",
        "stop": "Stop signing",
        "quit": "Exit",
        "check_update": "Check update",
        "update_checking": "Checking for updates…",
        "update_latest": "You're on the latest version (%s).",
        "update_new": "A new version %s is available (current %s).\nOpen the release page to download.",
        "update_repo": "Open repository",
        "update_error": "Failed to check for updates: %s",
        "update_network": "Network error; check your connection and try again.",
        "update_no_tag": "Could not parse the release version.",
        "update_download": "Download & Update",
        "update_later": "Later",
        "update_downloading": "Downloading update: %s / %s MB",
        "update_extracting": "Extracting update package…",
        "update_ready": "Update package ready. Restarting to finish the update.",
        "update_fail": "Update download failed: %s",
        "update_open_page": "Open release page",
        "status_ready": "Ready",
        "menu_top": "Move to top",
        "menu_up": "Move up",
        "menu_down": "Move down",
        "menu_bottom": "Move to bottom",
        "acc_up_tip": "Switch to previous account",
        "acc_down_tip": "Switch to next account",
        "menu_browse": "Open forum in browser",
        "menu_new_top": "View new posts",
        "menu_new_reset": "Restore order",
        "menu_new_threads": "View new posts",
        "menu_new_threads_one": "New posts in this forum",
        "thread_cancel_op": "Cancel",
        "thread_fetching_one": "Fetching new posts for %s...",
        "avatar_refresh": "Re-fetch avatar",
        "avatar_refresh_ok": "[%s] Avatar re-fetched.",
        "avatar_refresh_fail": "[%s] Avatar not found in cloud index.",
        "avatar_upload": "Upload local avatar",
        "avatar_upload_ok": "[%s] Local image set as avatar.",
        "avatar_upload_fail": "[%s] Failed to read the local image, or the format is unsupported.",
        "avatar_reset": "Restore default avatar",
        "desc_reset": "Restore default description",
        "avatar_file_filter": "Image files (*.jpg *.jpeg *.png *.gif *.webp)",
        "menu_refresh_desc": "Re-fetch description",
        "menu_hide": "Hide this forum",
        "menu_unhide": "Unhide this forum",
        "hint_toggle_hidden": "Tip: press Alt+Q to show / hide hidden forums.",
        "desc_refresh_ok": "[%s] Description re-fetched.",
        "desc_refresh_empty": "[%s] This forum has no description.",
        "desc_refresh_fail": "[%s] Failed to fetch description.",
        "desc_empty": "No description available",
        "desc_missing": "No description fetched",
        "tip_threads": "Posts %s",
        "tip_edit": "Double-click or press F2 to edit",
        "exp": "Current exp %s",
        "badge_done": "Signed",
        "badge_undone": "Unsigned",
        "thread_none": "No new posts",
        "thread_delta": "+%d posts since last refresh",
        "thread_fetching": "Fetching new posts for each forum...",
        "log_new_threads": "New posts: %s",
        "link_hint": "Click to open the forum",
        "name_suffix": "%s",
        "status_done": "Today: %s",
        "clear_title": "Clear cache",
        "clear_body": (
            "This will delete the following local cache:\n"
            "· Avatar files and avatar mapping;\n"
            "· Per-forum meta cache (posts, category, avatar link, etc.);\n"
            "· Offline snapshot of the followed-forum list.\n\n"
            "The following will be kept:\n"
            "· Account credentials;\n"
            "· Custom descriptions, drag order, today's sign records.\n\n"
            "The app exits after clearing; reload online on next launch."
        ),
        "clear_warn": "\"Delete all\" erases every local record (credentials, descriptions, order, cache) and cannot be undone.",
        "wipe": "Delete all",
        "confirm": "Confirm",
        "cancel": "Cancel",
        "wipe_title": "Delete all",
        "wipe_body": (
            "All local data will be deleted and cannot be recovered:\n"
            "· Credentials and all saved accounts;\n"
            "· Forum cache, custom descriptions, drag order, today's sign records;\n"
            "· Avatars, avatar mapping and offline snapshot.\n\n"
            "Delete everything and exit?"
        ),
        "wipe_yes": "Delete all",
        "help_title": "How to switch account",
        "help_ok": "Got it",
        "help_body": (
            "1. Manage accounts (add / re-import / delete)\n"
            "Click Manage accounts in panel A to add an account, re-import the selected one, or delete it; up to %d accounts can be saved.\n"
            "If a session goes stale, select it and click Re-import… to overwrite the credentials; no need to delete and re-add first.\n"
            "Method A · Import via browser (recommended):\n"
            "1. In the account dialog, click Add account… (or Re-import…) → Import via browser…;\n"
            "2. Log in to your Tieba account on the popup page;\n"
            "3. Once logged in, click Read & import; the app fills in BDUSS/STOKEN, then click Verify & add / overwrite.\n\n"
            "Method B · Paste Cookie manually:\n"
            "1. Open https://tieba.baidu.com and log in in your desktop browser (Chrome / Edge);\n"
            "2. Press F12 → Network panel, refresh, pick any request to tieba.baidu.com and find its Cookie header;\n"
            "3. Copy the BDUSS and STOKEN values and paste them into the add-account form.\n\n"
            "2. Switch account\n"
            "1. Click Switch account in panel A;\n"
            "2. Pick an account from the dropdown and click Switch; the app verifies the session, rebuilds it and refreshes the list;\n"
            "3. If verification fails, a prompt appears and the switch is aborted; log in or re-extract the Cookie.\n\n"
            "3. Select forums\n"
            "· All followed forums are checked by default; uncheck to exclude them this run;\n"
            "· Hold Alt and click a checkbox: select all when checked ≤ half, otherwise keep only the current forum.\n\n"
            "4. Notes\n"
            "· The embedded browser is an isolated temporary environment; it does not read or share your desktop browser's Cookie;\n"
            "· Avatars, descriptions and other info are cached locally for faster loading; forums missing info are fetched in the background after cache load;\n"
            "· Per-account meta, list snapshot, custom descriptions, order and today's sign records are stored separately and never mixed; avatars are shared globally;\n"
            "· Cookie is equivalent to login credentials; it stays in config.json on this device only — do not screenshot, share or push it to any remote repo."
        ),
        "sc_help_title": "Shortcuts",
        "sc_help_body": (
            "F1　Show this shortcut list\n"
            "F3　Switch to previous account\n"
            "F4　Switch to next account\n"
            "F5　Toggle auto sign-in\n"
            "F6　Start / cancel fetching new threads\n"
            "Alt+Q　Show / hide hidden forums"
        ),
        "import_title": "Import credentials",
        "label_ph": "Label (optional)",
        "bduss_ph": "Paste BDUSS",
        "stoken_ph": "Paste STOKEN (optional)",
        "label_row": "Label",
        "import_btn": "Import via browser…",
        "ok_add": "Verify & add",
        "ok_overwrite": "Verify & overwrite",
        "tip": "Notice",
        "manage_title": "Manage accounts",
        "manage_hint": "Saved accounts (max %d): double-click a name to rename it.",
        "col_index": "#",
        "col_name": "Name",
        "add": "Add account…",
        "reimport": "Re-import…",
        "del": "Delete selected",
        "close": "Close",
        "cur_mark": " · Current",
        "account_n": "Account %d",
        "unnamed": "Unnamed",
        "max_acc": "At most %d accounts can be saved; delete one first.",
        "select_reimport": "Select an account to re-import first.",
        "select_del": "Select an account to delete first.",
        "keep_one": "At least one account must remain.",
        "del_title": "Delete account",
        "del_body": "Delete account \"%s\"?\nIts local cache (list/meta/order/description/today's signs) will be removed too.",
        "del_yes": "Delete",
        "switch_title": "Switch account",
        "switch_prompt": "Choose an account:",
        "switch_ok": "Switch",
        "no_account": "No account available; add one first.",
        "verify_ok": "Verified.",
        "verify_empty": "BDUSS is empty.",
        "verify_expired": "Session expired: BDUSS/STOKEN may have expired; re-extract the Cookie.",
        "verify_no_tbs": "No valid token returned by verification; re-extract the Cookie.",
        "verify_err": "Verification error: %s",
        "msg_ok": "OK",
        "log_switched": "Switched to account: %s",
        "account_banner": "── Account: %s ──",
        "log_uncaught": "Uncaught error: %s",
        "log_progress": "(%d/%d) Signing: %s",
        "log_bonus": "+%s signed · %s-day streak",
        "cont_day": "%s",
        "log_already": "Already signed today · %s",
        "log_risk": "Risk control / captcha triggered; stopped to protect the account.",
        "log_skip": "[%s] Already signed today, skipped.",
        "log_all_done": "All selected forums already signed today; nothing to do.",
        "log_start": "Start signing: %d forums this run.",
        "log_summary": "Done: %d signed, %d already, %d failed.",
        "log_stopped": "Signing stopped manually; remaining forums left unsigned.",
        "log_total_wall": "Total time this run: %s",
        "log_fail_detail": "Failures:",
        "log_no_forum_auto": "No forum checked; auto sign skipped.",
        "log_no_forum_manual": "Check at least one forum first.",
        "log_no_config_auto": "Auto sign failed: config not found; enter credentials first.",
        "log_no_bduss_auto": "Auto sign failed: BDUSS is empty; enter credentials first.",
        "log_expired_auto": "Auto sign failed: session expired; re-extract the Cookie.",
        "log_verify_err_auto": "Auto sign failed: verification error: %s",
        "log_snapshot": "Loaded %d forums from local cache.",
        "log_snapshot2": "Loaded %d forums from local cache; refreshing in background…",
        "refresh_busy": "Refreshing, please wait…",
        "busy_sign_or_fetch": "Busy: signing in or fetching the list, please wait…",
        "fetching_list": "Fetching followed list…",
        "join_sep": ", ",
        "log_refresh_start": "Refreshing list, fetching online…",
        "log_slow": "More followed forums may load more slowly…",
        "log_format_err": "Error: malformed refresh data; please retry.",
        "log_fetched": "%d forums followed.",
        "log_fetched2": "Fetched %d followed forums.",
        "log_missing_info": "Missing info after retry: %s",
        "log_fetch_failed": "Error: %s",
        "log_auto_on": "Auto sign on: will sign on next launch.",
        "log_auto_off": "Auto sign off.",
        "scheme_tip": "Signing speed: Ultra fast / Fast / Balanced / Steady sign in concurrently (faster = more threads: 8 / 6 / 5 / 3). Safe serial signs one by one and is least likely to trigger risk control, for sensitive accounts.",
        "scheme_label": "Speed:",
        "scheme_lv1": "Ultra fast",
        "scheme_lv2": "Fast",
        "scheme_lv3": "Balanced",
        "scheme_lv4": "Steady",
        "scheme_lv5": "Safe serial",
        "log_scheme": "Signing mode switched: %s",
        "log_exit_clicks": "Click Exit %d more time(s).",
        "status_click_exit": "Click %d more time(s) to exit.",
        "quit_confirm": "Exit (%d more)",
        "auto_exit_title": "Signing done",
        "auto_switch_text": "Auto sign finished. Account \"%s\" is not signed today. Click Cancel within %d s to stay; otherwise it will be switched to and signed.",
        "auto_finish_text": "The app exits automatically in %d s if idle. Click OK to dismiss, or Exit to quit.",
        "cross_review_title": "New followed forums",
        "cross_review_text": "Other accounts have new followed forums not signed today. Sign them now?",
        "review_running": "Reviewing followed forums of other accounts…",
        "review_found": "Review done: %d account(s) have followed forums not signed today.",
        "review_none": "Review done: no new followed forums on other accounts today.",
        "sign_done_title": "Finished",
        "sign_stopped_title": "Stopped",
        "sign_quit": "Exit",
        "sign_ok": "OK",
        "risk_summary": "Aborted due to risk control; not all forums signed.",
        "fetch_no_bduss": "BDUSS is empty in config.json; extract it from the browser Cookie first.",
        "fetch_expired": "Session expired: BDUSS/STOKEN may have expired; re-extract the Cookie.",
        "fetch_no_tbs": "tbs token not obtained; response: %s",
        "fetch_redirect": "Session incomplete or expired: repeatedly redirected to the login page; re-import via Manage accounts.",
        "fetch_exc": "Failed to fetch followed list: %s",
        "import_dlg_title": "Import via browser",
        "import_dlg_tip": "Log in to your Tieba account on the page below; once logged in, click Read & import. Credentials stay on this device only.",
        "import_wait": "No login credentials read yet.",
        "import_read": "Read & import",
        "import_detected": "BDUSS detected; click Read & import.",
        "import_no_bduss": "No BDUSS read; make sure you logged in on the page first.",
        "import_done": "Credentials read.",
        "import_fail": "Read failed: %s",
        "import_unavailable": "Embedded browser unavailable: %s",
        "reimport_ok": "Re-import succeeded.",
        "ri_not_found": "Original account not found.",
        "ri_empty_bduss": "BDUSS is empty.",
        "ri_dup": "An account for this login already exists (%s); no need to import again.",
        "fetch_failed_status": "Fetch failed",
        "status_sign_done": "Finished",
        "manual_no_config": "config.json not found; enter credentials first.",
        "manual_no_bduss": "BDUSS is empty; enter it in config.json.",
        "manual_expired": "Session expired; re-extract the Cookie.",
        "manual_verify_err": "Verification error: %s",
        "manual_all_done": "All selected forums already signed today.",
        "placeholder_custom": "Custom name",
        "menu_copy": "Copy",
        "menu_copy_link": "Copy Link Location",
        "menu_select_all": "Select All",
        "menu_clear_log": "Clear output",
    },
}

# 状态栏打趣语句: 按状态分组, 语句内嵌颜文字; 主文案显示 3 秒后渐隐渐显切换到本条。
# 分组: idle=待命/取消回落 / signed=签到完成 / has_new=有新帖 / no_new=无新帖
#       review_found=复核有待签 / review_none=复核无新增 / update_latest=已是最新
#       update_new=发现新版本 / tap=双击状态栏互动句。
STATUS_TIPS = {
    "zh": {
        "idle": [
            "准备OK，就等你一声令下呀 (｡･ω･｡)",
            "程序就位啦，想签到随时招呼ね (˶ᵔ ᵕ ᵔ˶)",
            "今天清单已载入，静静待命中 ₍ᐢ.ˬ.ᐢ₎",
            "不打扰你，我在旁边候着 (´･ω･`)",
            "准备好了，想签到时点一下就行 (◍´꒳`◍)",
            "加载完毕，静待操作 (・ω・)ノ",
        ],
        "signed": [
            "今天签到全部搞定，安心歇着啦 ヽ(=´▽`=)ﾉ",
            "搞定！关注的吧都签好到咯 ( ´ ▽ ` )ﾉ",
            "一轮签到顺利结束，今天任务达成 (๑•̀ㅂ•́)و✧",
            "全部签完，今天份打卡稳稳的 (ﾉ*>∀<)ﾉ",
            "签到结束，剩下的交给时间就好 (´〜｀)",
            "辛苦啦，喝口水歇一歇 (´▽｀)",
        ],
        "has_new": [
            "有新帖冒头啦，快去看看 (・∀≦)",
            "抓到几条新帖子，清单已标好 (๑˃ᴗ˂)ﻭ",
        ],
        "no_new": [
            "翻了一遍，暂时没有新帖子 (´・ω・`)",
            "新帖空空如也，今天挺安静ね (￣ー￣)",
        ],
        "review_found": [
            "复核发现别的账户还有没签的关注吧 (；・∀・)",
            "别的账户关注列表里有新增，还没签到 (ﾟДﾟ)",
            "联网复核：还有待签关注吧，需要时再续签 Σ(ﾟДﾟ)",
        ],
        "review_none": [
            "复核完毕，其他账户今天也没有新增关注吧 (￣ー￣)",
            "联网核对过，今天所有账户都已签到 (´▽｀)",
            "无需重复操作，清单确认都签过啦 ( ´∀｀)",
        ],
        "update_latest": [
            "检查过啦，当前就是最新版本だね (´▽｀)",
            "版本很新，不用折腾更新 (￣▽￣)",
        ],
        "update_new": [
            "发现新版本，可以去更新看看 (๑•̀ㅂ•́)و",
            "有新版本待命，需要时再升级 (☆▽☆)",
        ],
        "tap": [
            "点我干嘛呀，我又不会跑 (｡･ω･｡)",
            "再点一下，我也还是这条状态栏 (˶ᵔ ᵕ ᵔ˶)",
            "被你戳中啦，痒痒的 (´• ω •`)",
            "别点啦，帖子又不会自己签好 (´･ω･`)",
            "双击我也变不出新功能哦 (・ω・)ノ",
            "哼，多点几下也不给你加分 (；・∀・)",
            "我就在这儿安安静静待着 (´〜｀)",
            "O0oiI！你这家伙点我点的挺开心的嘛(✿◡‿◡)",
            "戳一下状态栏，乐子+1 (≧▽≦)",
        ],
    },
    "en": {
        "idle": [
            "All set, just awaiting your command (｡･ω･｡)",
            "Program's ready, ping me whenever you like (˶ᵔ ᵕ ᵔ˶)",
            "Today's list loaded, standing by quietly ₍ᐢ.ˬ.ᐢ₎",
            "I'll stay out of your way and wait (´･ω･`)",
            "Ready, tap start whenever you feel like it (◍´꒳`◍)",
            "UI loaded, waiting for your move (・ω・)ノ",
        ],
        "signed": [
            "All signed today, you can relax now ヽ(=´▽`=)ﾉ",
            "Wrapping up! Every followed forum is signed ( ´ ▽ ` )ﾉ",
            "Round done smoothly, today's tasks are handled (๑•̀ㅂ•́)و✧",
            "All signed, today's check-in complete (ﾉ*>∀<)ﾉ",
            "Signing done, leave the rest to time (´〜｀)",
            "Nice work, take a sip and rest (´▽｀)",
        ],
        "has_new": [
            "New posts popped up, go take a look (・∀≦)",
            "Caught a few new posts, marked in the list (๑˃ᴗ˂)ﻭ",
        ],
        "no_new": [
            "Looked around, no new posts for now (´・ω・`)",
            "Nothing new today, quiet and calm (￣ー￣)",
        ],
        "review_found": [
            "Other accounts still have unsigned forums (；・∀・)",
            "Other accounts have new forums not yet signed (ﾟДﾟ)",
            "Online review: pending forums remain, sign again if needed Σ(ﾟДﾟ)",
        ],
        "review_none": [
            "Review done, no new forums on other accounts today (￣ー￣)",
            "Checked online, every account is signed today (´▽｀)",
            "No repeat needed, all forums confirmed signed ( ´∀｀)",
        ],
        "update_latest": [
            "Checked, you're on the latest version (´▽｀)",
            "Version is fresh, no update needed (￣▽￣)",
        ],
        "update_new": [
            "A new version is out, go update if you like (๑•̀ㅂ•́)و",
            "New version waiting, upgrade when ready (☆▽☆)",
        ],
        "tap": [
            "Why poke me, I'm not going anywhere (｡･ω･｡)",
            "Double-click all you want, I'm still the status bar (˶ᵔ ᵕ ᵔ˶)",
            "You got me, that tickles (´• ω •`)",
            "Stop poking, posts won't sign themselves (´･ω･`)",
            "Double-clicking won't summon new features (・ω・)ノ",
            "More clicks won't earn you points (；・∀・)",
            "I'm just chilling right here (´〜｀)",
            "Glad you're having fun poking me ( ´∀｀)",
            "Poke the bar, fun points +1 (≧▽≦)",
        ],
    },
}

# 长时待机(Te)链路: 50s Te-1 唤醒 -> 60s 起 18s 内 T-2-1/2 窗口活动 -> 82s 活动3 固定刷屏 -> 90s Te-3 倒数 10s -> Te-4 关闭提示退出
TE_TIPS = {
    "zh": {
        "te1": [
            "还在吗？稍微动一下鼠标呀 (｡･ω･｡)",
            "没怎么操作呢〜，别挂着离开呀 (・ω・)ノ",
            "谁？谁？快回来点一下 (｀・ω・´)",
        ],
        "t2_1": "窗口溜达一圈，活动活动筋骨ね (｡･ω･｡)",
        "t2_2": "轻轻晃一晃，不困吗？(・ω・)ノ",
        "act3": "还在吗？应我一声呀 (｀・ω・´)",
        # 活动3 配对: 状态栏颜文字 / 日志唤醒语, 等长按序号一一对应
        "kao": ["(｡･ω･｡)", "(・ω・)ノ", "(｀・ω・´)", "(￣▽￣)", "(´･ω･`)"],
        "wake": [
            "醒醒，这边还挂着呢 (；・∀・)",
            "等等〜，人还在吧 (・ω・)ノ",
            "应一声呀，别睡过去呀 (｀・ω・´)",
            "困了？再坚持一下下 (￣▽￣)",
            "看这边，还没到收工呢 (´･ω･`)",
        ],
        "countdown": "即将自动关闭，剩余 %d 秒",
        "te4": [
            "一直没等到你，程序先自己关掉啦 (￣▽￣)",
            "看你离开挺久了，即将退出 (´〜｀)",
            "奥亚斯米，程序这就关闭，下次再见 ( ´∀｀)",
        ],
        # Te-5 被唤醒反击链; 末句 %d 为 3 秒倒计时占位
        "te5": [
            "OO0ooiiiiiii！你这家伙搞什么搞吗？(╬ `▿´)",
            "害瓦达西提醒你这家伙好久〜( ꒪⌓꒪)",
            "本当にバカdesu",
            "我跟你爆了捏…… %d ( ˘ω˘ )",
        ],
    },
    "en": {
        "te1": [
            "You there? Move the mouse a bit (｡･ω･｡)",
            "No action for a while, don't leave it hanging (・ω・)ノ",
            "Hellooo? Come back and click something (｀・ω・´)",
        ],
        "t2_1": "Let the window stretch its legs (｡･ω･｡)",
        "t2_2": "A little shake, don't doze off (・ω・)ノ",
        "act3": "You still there? Say something (｀・ω・´)",
        "kao": ["(｡･ω･｡)", "(・ω・)ノ", "(｀・ω・´)", "(￣▽￣)", "(´･ω･`)"],
        "wake": [
            "Hey, you're still logged in here (；・∀・)",
            "Wait up, you still there? (・ω・)ノ",
            "Answer me, don't drift off (｀・ω・´)",
            "Sleepy? Hang on a little longer (￣▽￣)",
            "Look this way, we're not done yet (´･ω･`)",
        ],
        "countdown": "Closing automatically in %d second(s)",
        "te4": [
            "Didn't hear back, the app will close itself (￣▽￣)",
            "Looks like you've been away, exiting soon (´〜｀)",
            "Good night, closing the app. See you next time ( ´∀｀)",
        ],
        "te5": [
            "OO0ooiiiiiii! What are you doing there? (╬ `▿´)",
            "I've been waiting for you for ages~ ( ꒪⌓꒪)",
            "Seriously, you idiot deus",
            "I've had enough of you…… %d ( ˘ω˘ )",
        ],
    },
}

# Te 链路时间参数(秒, 自最后有效操作起算)
TE_WAKE_TE1 = 50        # 满 50s 出 Te-1 唤醒(三选一)
TE_T2_START = 60        # 满 60s 开始派发 T-2 窗口活动
TE_T2_WINDOW = 18       # T-2-1/2 在 60s 之后 18s 内入队
TE_ACT3_FIXED = 82      # 活动3(颜文字刷屏)固定 82s 开始
TE_COUNTDOWN_START = 90  # 满 90s 进入 Te-3 倒数
TE_COUNTDOWN_SECS = 10  # 倒数秒数
TE_KAO_ROUNDS = 6       # 活动3 颜文字刷屏轮数(贴近版本号尾数, 可调)
TE_ACT_MOVE_MS = 3000   # 活动1/2 持续时长
TE5_GAP_MS = 1500       # Te-5 反击句之间间隔(不含逐字/渐变显示时长)
TE5_COUNTDOWN_SECS = 3  # Te-5 末句嵌入的倒数秒数


def _tr(lang: str, key: str, *a, **kw) -> str:
    s = TRANS.get(lang, {}).get(key) or TRANS["zh"].get(key, key)
    try:
        if a:
            s = s % a
        elif kw:
            s = s % kw
    except Exception:
        pass
    return s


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
        self.setText(orig)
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

    def __init__(self, parent=None, lang="zh"):
        super().__init__(parent)
        self.lang = lang
        self.setWindowTitle(_tr(lang, "import_dlg_title"))
        self.resize(960, 700)
        # cookieStore 不提供全量读取接口, 在 cookieAdded 信号里累积 name->value
        self._cookies = {}

        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage

        lay = QVBoxLayout(self)
        tip = QLabel(_tr(lang, "import_dlg_tip"))
        tip.setWordWrap(True)
        lay.addWidget(tip)

        # 独立内存 profile, 不共享本机浏览器的 Cookie/缓存; profile 挂在 page 上
        self.profile = QWebEngineProfile("", self)
        self.view = QWebEngineView()
        self.page = QWebEnginePage(self.profile, self.view)
        self.view.setPage(self.page)
        self.view.setUrl("https://tieba.baidu.com")
        lay.addWidget(self.view, 1)

        self.status = QLabel(_tr(lang, "import_wait"))
        lay.addWidget(self.status)

        btns = QHBoxLayout()
        self.btn_read = QPushButton(_tr(lang, "import_read"))
        self.btn_cancel = QPushButton(_tr(lang, "cancel"))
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
            self.status.setText(_tr(self.lang, "import_detected"))

    def _on_cookie_removed(self, cookie):
        self._cookies.pop(self._cookie_name(cookie), None)

    def _read(self):
        try:
            bduss = self._cookies.get("BDUSS", "")
            stoken = self._cookies.get("STOKEN", "")
            if not bduss:
                self.status.setText(_tr(self.lang, "import_no_bduss"))
                return
            self.status.setText(_tr(self.lang, "import_done"))
            self.captured.emit(bduss, stoken, dict(self._cookies))
            self.accept()
        except Exception as e:  # 槽内异常不要被 Qt 静默吞掉, 回显到状态行
            self.status.setText(_tr(self.lang, "import_fail", e))


class ForumRow(QFrame):
    """单个贴吧卡片: 头像 | 名字(原名+ 吧) | 描述(可双击/F2 编辑) | 勾选框。"""

    alt_selected = Signal(object)
    context_requested = Signal(object, object)  # row, 全局坐标(排序菜单)
    avatar_requested = Signal(object, object)  # row, 全局坐标(头像菜单)
    desc_requested = Signal(object, object)  # row, 全局坐标(简介菜单)

    def __init__(self, name, avatar="", desc="", threads="",
                 category="", exp="", level="", title="", thread_delta=None,
                 desc_en="", category_en="", lang="zh", parent=None):
        super().__init__(parent)
        self.name = name
        self.lang = lang
        self.desc_zh = desc or ""
        self.desc_en = desc_en or ""
        self.category_zh = category or ""
        self.category_en = category_en or ""
        self.threads = threads
        self.exp = exp
        self.level = level
        self.title = title
        self.thread_delta = thread_delta
        self._done = None
        self._editing = False
        self._movie = None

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

        # 新帖角标: 叠加在头像右上角, 仅较上次刷新有新增帖数时显示
        self.badge_thread = QLabel(self.avatar_label)
        self.badge_thread.setFixedSize(30, 16)
        self.badge_thread.setAlignment(Qt.AlignCenter)
        self.badge_thread.setStyleSheet(
            "QLabel { border-radius: 8px; font-size: 9pt; font-weight: bold;"
            " background: #ffb74d; color: #3d2700; }")
        self.badge_thread.hide()

        # 隐藏标识: 叠加在头像左下角的蓝色圆点, 跟随持久隐藏态(与 Alt+Q 临时显隐无关)
        self.badge_hidden = QLabel(self.avatar_label)
        self.badge_hidden.setFixedSize(10, 10)
        self.badge_hidden.setStyleSheet(
            "QLabel { border-radius: 5px; background: #2f7bff; }")
        self.badge_hidden.hide()

        lay.addWidget(_vline())

        # 名字 / 描述板块: 水平 splitter, 可拖拽分隔条调整两栏宽度, 初始统一比例 1:2
        self._field_splitter = QSplitter(Qt.Horizontal)
        self._field_splitter.setChildrenCollapsible(False)
        self._field_splitter.setHandleWidth(6)

        # 名字板块: 原名(中文界面带“吧”后缀, 英文界面仅显示原名)
        self.name_label = QLabel(_tr(self.lang, "name_suffix", name))
        self.name_label.setMinimumWidth(110)
        self.name_label.installEventFilter(self)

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

        # 勾选框: 悬停时以原生 tooltip 显示 Alt 勾选操作说明(非常驻悬浮条)
        self.check = QCheckBox()
        self.check.setToolTip(_tr(self.lang, "alt_hint"))
        self.check.installEventFilter(self)
        lay.addWidget(self.check)

        self.check.setChecked(True)
        self._refresh_desc()
        self.set_avatar(avatar)
        self._refresh_thread_badge()

    # ---------- 描述编辑 ----------
    def _cur_default_desc(self) -> str:
        return self.desc_en if self.lang == "en" and self.desc_en else self.desc_zh

    def _cur_category(self) -> str:
        return self.category_en if self.lang == "en" and self.category_en else self.category_zh

    def _current_desc(self) -> str:
        custom = main.load_custom_desc(self.name)
        return custom or self._cur_default_desc()

    def _desc_state(self) -> str:
        """简介状态: text=有文字 / empty=成功无文字哨兵 / none=失败或未获取。"""
        d = self._current_desc()
        if main._desc_is_empty_ok(d):
            return "empty"
        return "text" if str(d or "").strip() else "none"

    def _desc_placeholder(self) -> str:
        # 成功无文字 -> 暂无描述; 获取失败/未获取 -> 未获取到描述
        return _tr(self.lang, "desc_empty" if self._desc_state() == "empty" else "desc_missing")

    def _refresh_desc(self):
        disp = self._current_desc()
        if main._desc_is_empty_ok(disp):
            disp = ""
        self.desc_label.setText(disp or self._desc_placeholder())
        tip = []
        if self.threads:
            tip.append(_tr(self.lang, "tip_threads", self.threads))
        if self._cur_category():
            tip.append(self._cur_category())
        tip.append(_tr(self.lang, "tip_edit"))
        self.desc_label.setToolTip(" · ".join(tip))

    def eventFilter(self, obj, event):
        # 名字区域右键: 弹出排序菜单(由主窗口接收坐标并构建菜单)。
        if obj is getattr(self, "name_label", None) and event.type() == QEvent.ContextMenu:
            self.context_requested.emit(self, event.globalPos())
            return True
        # 头像区域右键: 弹出头像菜单(重新获取 / 去吧里逛逛 / 查看当前吧新帖子)。
        if obj is self.avatar_label and event.type() == QEvent.ContextMenu:
            self.avatar_requested.emit(self, event.globalPos())
            return True
        # Alt + 点击复选框: 触发全选/单选切换(逻辑见主窗口 _on_alt_select)。修饰键同时取事件携带值与全局键盘状态,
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
            if event.type() == QEvent.ContextMenu:
                self.desc_requested.emit(self, event.globalPos())
                return True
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
        default = self._cur_default_desc()
        if main._desc_is_empty_ok(default):
            default = ""
        self.desc_edit.setText(main.load_custom_desc(self.name) or default)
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
    def _stop_movie(self):
        """停掉并解绑当前头像动图, 释放旧 QMovie。"""
        if self._movie is not None:
            self._movie.stop()
            self.avatar_label.setMovie(None)
            self._movie = None

    def set_avatar(self, path: str):
        # path 为本地缓存头像文件路径; 缺失/损坏时回退首字占位图
        self._stop_movie()
        if path and os.path.exists(path):
            ext = os.path.splitext(path)[1].lower()
            if ext == ".gif":
                movie = QMovie(path)
                if movie.isValid():
                    movie.setCacheMode(QMovie.CacheAll)
                    movie.setScaledSize(QSize(40, 40))
                    self.avatar_label.setMovie(movie)
                    movie.start()
                    self._movie = movie
                    return
            pm = QPixmap()
            if pm.load(path):
                self.avatar_label.setPixmap(pm)
                return
        self.avatar_label.setPixmap(_placeholder_pixmap(self.name))

    def _thread_hint_text(self) -> str:
        if self.thread_delta is None:
            return _tr(self.lang, "thread_none")
        if self.thread_delta > 0:
            return _tr(self.lang, "thread_delta", self.thread_delta)
        return _tr(self.lang, "thread_none")

    def set_hidden_mark(self, hidden: bool):
        """左下角蓝色圆点标识: 跟随持久隐藏态; Alt+Q 仅临时显示, 不改变该标识。"""
        if hidden:
            self.badge_hidden.move(1, self.avatar_label.height() - self.badge_hidden.height() - 1)
            self.badge_hidden.show()
            self.badge_hidden.raise_()
        else:
            self.badge_hidden.hide()

    def _refresh_thread_badge(self):
        """头像右上角常驻 +N 角标; 无基准或无新增时隐藏。"""
        delta = self.thread_delta
        if delta is not None and delta > 0:
            badge_txt = "99+" if delta > 99 else "+%d" % delta
            self.badge_thread.setText(badge_txt)
            self.badge_thread.move(self.avatar_label.width() - self.badge_thread.width(), 0)
            self.badge_thread.show()
            self.badge_thread.raise_()
        else:
            self.badge_thread.hide()

    def _refresh_name_tooltip(self):
        lines = [_tr(self.lang, "name_suffix", self.name)]
        if self._done is not None:
            lines.append(_tr(self.lang, "status_done",
                             _tr(self.lang, "badge_done" if self._done else "badge_undone")))
        lines.append(self._thread_hint_text())
        self.name_label.setToolTip("\n".join(lines))

    def update_threads(self, threads, delta):
        """单吧刷新后就地更新帖数/差额角标与提示, 不重绘整表。"""
        self.threads = threads
        self.thread_delta = delta
        self._refresh_desc()
        self._refresh_thread_badge()
        self._refresh_name_tooltip()

    def set_done_hint(self, done: bool):
        self._done = done
        state = _tr(self.lang, "badge_done" if done else "badge_undone")
        self._refresh_name_tooltip()
        # 已签到: 绿色; 未签到: 橙色
        bg, fg = ("#4caf50", "#0f2e12") if done else ("#ffb74d", "#3d2700")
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


class _LangWorker(QThread):
    """带语言标记的 QThread 公共基类。"""

    def __init__(self, lang="zh", parent=None):
        super().__init__(parent)
        self.lang = lang


class FetchWorker(_LangWorker):
    """后台拉取关注列表; 支持中途取消(逐吧粒度, 取消不落半成品快照)。"""

    forums_ready = Signal(dict)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, lang="zh", parent=None):
        super().__init__(lang, parent)
        self._stop = False

    def request_stop(self):
        """请求停止: 循环在下一个吧之前退出, 不写半成品快照/缓存。"""
        self._stop = True

    def run(self):
        try:
            cfg = main.load_config()
            if not cfg.get("BDUSS"):
                self.failed.emit(_tr(self.lang, "fetch_no_bduss"))
                return
            sess = main.build_session(cfg)
            resp = sess.get(main.TBS_URL, timeout=10)
            data = resp.json()
            if int(data.get("is_login", 0)) != 1:
                self.failed.emit(_tr(self.lang, "fetch_expired"))
                return
            if not data.get("tbs"):
                self.failed.emit(_tr(self.lang, "fetch_no_tbs", data))
                return
            stub = _LogStub(lambda m: None)
            forums = main.fetch_followed(sess, stub, lang=self.lang)

            # 上次快照作为兜底: 本次联网未取到的字段沿用旧缓存
            snap = {f["name"]: f for f in main.load_list_snapshot()}
            # 元信息缓存一次性读入内存, 逐吧查/改内存对象, 结束后统一回写, 避免逐吧全量读写盘
            meta_mp = main.load_meta_cache()
            # 清理历史误存的默认占位图头像(旧版本未识别默认图, 曾把占位图落盘)
            main.purge_default_avatars()
            # 头像映射同样一次性读入内存, 结束后统一回写
            avatar_mp = main.load_avatar_meta()
            # 翻译缓存(en 界面)同样批量复用, 避免逐吧全量读写盘
            tcache = main.load_translate_cache()
            missing_info = []
            done_cache = main.load_cache()
            for f in forums:
                if self._stop:
                    break
                # 获取信息只补元信息(头像/简介/分类/经验等级称号), 不联网拉帖数、不算新帖差额;
                # 帖数与新帖运算完全由「查看新帖子」链路(ThreadCountWorker)独立完成
                meta = main.fetch_forum_meta(
                    sess, f["name"], meta_mp=meta_mp, fetch_threads=False,
                    keep_desc=bool(main.load_custom_desc(f["name"])))
                meta["name"] = f["name"]
                main.localize_meta(meta, self.lang, tcache=tcache)
                f["desc"] = meta.get("desc", "")
                f["desc_en"] = meta.get("desc_en", "")
                f["threads"] = meta.get("threads", "")
                f["category"] = meta.get("category", "")
                f["category_en"] = meta.get("category_en", "")
                f["avatar"] = main.ensure_avatar(
                    sess, f["name"], meta["fpic"], stub, avatar_mp=avatar_mp) or ""

                old = snap.get(f["name"], {})
                if not f["desc"] and old.get("desc"):
                    f["desc"] = old["desc"]
                if not f["desc_en"] and old.get("desc_en"):
                    f["desc_en"] = old["desc_en"]
                if not f["threads"] and old.get("threads"):
                    f["threads"] = old["threads"]
                if not f["category"] and old.get("category"):
                    f["category"] = old["category"]
                if not f["category_en"] and old.get("category_en"):
                    f["category_en"] = old["category_en"]
                if not f["avatar"] and old.get("avatar"):
                    f["avatar"] = old["avatar"]
                # 经验/等级/称号同样以本次联网为准; 本次解析为空时沿用旧快照, 避免空值覆盖
                if not str(f.get("exp", "")).strip() and old.get("exp"):
                    f["exp"] = old["exp"]
                if not str(f.get("level", "")).strip() and old.get("level"):
                    f["level"] = old["level"]
                if not str(f.get("title", "")).strip() and old.get("title"):
                    f["title"] = old["title"]

                # 签前经验/等级/称号基准: 今日未签时本次联网即为签前状态, 用有效
                # 当前值刷新陈旧基准, 避免首次收录后等级上涨、基准被永久冻结;
                # 今日已签的吧页面是签后值, 不据此覆盖签前基准, 防止污染对照
                entry = meta_mp.setdefault(f["name"], {})
                if not main.is_done_today(done_cache, f["name"]):
                    for _k in ("exp", "level", "title"):
                        if str(f.get(_k, "")).strip():
                            entry[_k] = f.get(_k, "")

                # 仅头像缺失列入待补名单; 简介无论有文字/成功无文字/失败/未获取, 均不按简介缺失计入
                if not f["avatar"]:
                    missing_info.append(f["name"])

            if self._stop:
                # 取消: 不写快照/缓存, 直接通知界面恢复按钮
                self.cancelled.emit()
                return
            main.save_list_snapshot(forums)
            main.save_meta_cache(meta_mp)
            main.save_avatar_meta(avatar_mp)
            main.save_translate_cache(tcache)
            self.forums_ready.emit({"forums": forums,
                                    "missing_info": missing_info})
        except Exception as e:
            msg = str(e)
            if type(e).__name__ == "TooManyRedirects":
                msg = _tr(self.lang, "fetch_redirect")
            self.failed.emit(_tr(self.lang, "fetch_exc", msg))


class SignWorker(_LangWorker):
    """后台执行签到, 通过信号回传日志/进度/汇总。"""

    log = Signal(str)
    progress = Signal(str)
    finished_run = Signal(dict, list, bool, list)

    def __init__(self, cfg, sess, tbs, targets, lang="zh", account_label="", parent=None):
        super().__init__(lang, parent)
        self.cfg = cfg
        self.sess = sess
        self.tbs = tbs
        self.targets = targets
        self.account_label = str(account_label or "")
        # 文件日志: 逐条耗时与端到端总耗时落盘, 便于复盘签到速度曲线
        self.file_log, self.log_path = main.make_file_logger("sign")
        self.run_t0 = time.perf_counter()
        self.total_wall_ms = 0.0
        # 手动停止标志: 置位后当前这条签完即跳出循环, 间隔等待可被立即唤醒
        self._stop_event = threading.Event()
        self.stopped = False

    def stop(self):
        """请求停止签到: 下一条吧之前中断, 正在进行的单次签到不强制打断。"""
        self._stop_event.set()

    def _status_parts(self, exp, level, title) -> str:
        parts = [_tr(self.lang, "exp", main.format_exp_progress(level, exp))]
        if str(level or "").strip():
            parts.append("Lv.%s" % level)
        if str(title or "").strip():
            parts.append(title)
        return " · ".join(parts)

    def _loc_msg(self, msg: str) -> str:
        """失败/接口原始消息: 英文版在线译为英文, 失败回退原文。"""
        msg = str(msg or "")
        if self.lang == "en" and msg:
            return main.translate_text(msg, "en")
        return msg

    @staticmethod
    def _estimate_exp(old_exp, bonus) -> str:
        """用签前累计经验 + 本次签到增量估算签后经验。"""
        try:
            return str(int(str(old_exp).strip()) + int(str(bonus).strip()))
        except Exception:
            return str(old_exp or "").strip()

    @staticmethod
    def _exp_num(v):
        """解析经验文本分子(兼容 '7/15' 或纯数字), 不可解析返回 None。"""
        try:
            return int(str(v).strip().split("/")[0])
        except Exception:
            return None

    def _exp_gt(self, a, b) -> bool:
        """经验 a 是否严格高于 b; 任一不可解析视为否。"""
        na, nb = self._exp_num(a), self._exp_num(b)
        return na is not None and nb is not None and na > nb

    def run(self):
        stats = {"success": 0, "signed": 0, "failed": 0}
        failures = []
        results = []
        risk_state = {"hit": False}
        stub = _LogStub(lambda m: self.log.emit(m))
        total = len(self.targets)
        # 轮签账户横幅: 本轮签到归属的账户分界, 避免多账户同吧输出混排难以区分
        if self.account_label:
            self.log.emit(_tr(self.lang, "account_banner", self.account_label))
        state = {"latest_map": None}  # 签后重拉整份列表缓存, 整轮惰性拉取一次复用
        lock = threading.Lock()  # C 并发档: 聚合 stats/failures/results 与惰性拉取的互斥锁
        render_lock = threading.Lock()  # 单吧日志块保序: 同一吧的几行连续发出, 不被其他线程插入
        scheme = self.cfg.get("scheme", "B")
        workers = max(1, int(self.cfg.get("concurrency", 3)))

        def _fallback(t):
            # 以本次联网取到的当前值为准; 当前字段缺失时, 才回退永久缓存里的
            # 签前基准快照兜底, 避免陈旧基准覆盖已经取到的当前等级/经验
            cached = main.get_cached_exp(t["name"])
            for _k in ("exp", "level", "title"):
                cur = str(t.get(_k, "") or "").strip()
                if not cur:
                    cv = str(cached.get(_k, "") or "").strip()
                    if cv:
                        t[_k] = cv

        def _render(idx, t, status, msg, info):
            kw = t["name"]
            self.progress.emit(_tr(self.lang, "log_progress", idx, total, kw))
            before = self._status_parts(t.get("exp", ""), t.get("level", ""), t.get("title", ""))
            # 先在锁外算好本行各段文本(含签后惰性重拉), 持锁只做连续 emit:
            # 单吧的几行作为整块发出不被其他线程拆开; 拉取阻塞不持有日志锁。
            lines = ["[%s] %s" % (kw, before)]

            if status == "success":
                bonus = str(info.get("sign_bonus_point", "") or "").strip()
                # 固化签前快照(A-1 基准), 避免被签后重拉/估算回写影响
                old_exp = str(t.get("exp", "") or "").strip()
                old_lv = str(t.get("level", "") or "").strip()
                old_title = str(t.get("title", "") or "").strip()
                # 签后即时反馈按「签前值 + 本次增量」估算; 整轮惰性重拉一次整份列表,
                # 仅当服务端已入账、新值确实高于估算时采纳; 入账延迟下重拉仍是旧值, 不回退覆盖估算。
                est_exp = self._estimate_exp(old_exp, bonus)
                if state["latest_map"] is None:
                    with lock:
                        if state["latest_map"] is None:
                            state["latest_map"] = {}
                            try:
                                state["latest_map"] = {r["name"]: r
                                                      for r in main.fetch_followed(self.sess, stub, lang=self.lang)}
                            except Exception:
                                state["latest_map"] = {}
                row = state["latest_map"].get(kw, {})
                row_exp = str(row.get("exp", "") or "").strip()
                new_exp = row_exp if self._exp_gt(row_exp, est_exp) else est_exp
                new_lv = str(row.get("level", "") or "").strip() or old_lv
                new_title = str(row.get("title", "") or "").strip() or old_title
                after = self._status_parts(new_exp, new_lv, new_title)

                cont = str(info.get("cont_sign_num", "") or "").strip()
                bonus_txt = "+%s" % bonus if bonus else "-"
                cont_txt = _tr(self.lang, "cont_day", cont) if cont else "-"
                lines.append("[%s] %s" % (kw, after))
                lines.append("[%s] %s" % (kw, _tr(self.lang, "log_bonus", bonus_txt, cont_txt)))

            elif status == "signed":
                lines.append("[%s] %s" % (kw, _tr(self.lang, "log_already", before)))
            else:
                lines.append("[%s] -> %s" % (kw, self._loc_msg(msg)))

            with render_lock:
                # 整块一次投递: 单吧三行合并为一条多行消息, 减少跨线程槽往返与界面重绘次数
                self.log.emit("\n".join(lines))

        def _sign_one(idx, t):
            # 派发前置: 已手动停止或风控命中则不再发起签到
            if self._stop_event.is_set() or risk_state["hit"]:
                return
            kw = t["name"]
            _fallback(t)
            t1 = time.perf_counter()
            try:
                status, msg, risk, info = main.do_sign(
                    self.sess, self.cfg, self.tbs, kw, stub, lang=self.lang)
            except Exception as e:
                status, msg, risk, info = "failed", _tr(self.lang, "log_uncaught", e), False, {}
            elapsed = (time.perf_counter() - t1) * 1000
            with lock:
                stats[status] = stats.get(status, 0) + 1
                if status == "failed":
                    failures.append((kw, msg))
                results.append((kw, status))
                self.file_log.info("(%d/%d) [%s] %s %.0f ms", idx, total, kw, status, elapsed)
                if risk:
                    risk_state["hit"] = True
            _render(idx, t, status, msg, info)

        if scheme == "C":
            # 方案 C: 有限并发并行签到; 共享会话, 聚合经锁互斥, 日志随完成交错输出
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futures = [ex.submit(_sign_one, idx, t)
                           for idx, t in enumerate(self.targets, start=1)]
                for f in futures:
                    f.result()
            if risk_state["hit"]:
                self.log.emit(_tr(self.lang, "log_risk"))
        else:
            # 方案 B: 激进串行, 吧间随机间隔
            for idx, t in enumerate(self.targets, start=1):
                if self._stop_event.is_set():
                    self.stopped = True
                    break
                _sign_one(idx, t)
                if risk_state["hit"]:
                    self.log.emit(_tr(self.lang, "log_risk"))
                    break
                if idx < total:
                    self.log.emit(SEP_LINE)
                    # 间隔等待可被停止请求立即唤醒
                    if self._stop_event.wait(random.uniform(self.cfg["min_delay"],
                                                            self.cfg["max_delay"])):
                        self.stopped = True
                        break

        if self._stop_event.is_set():
            self.stopped = True
        stats["stopped"] = self.stopped
        self.total_wall_ms = (time.perf_counter() - self.run_t0) * 1000
        self.file_log.info("端到端总耗时: %.2f s", self.total_wall_ms / 1000)
        self.file_log.info("汇总: 成功 %d, 已签到 %d, 失败 %d%s",
                           stats["success"], stats["signed"], stats["failed"],
                           ", 手动停止" if self.stopped else "")
        self.finished_run.emit(stats, failures, risk_state["hit"], results)


class UpdateWorker(_LangWorker):
    """后台检索 GitHub 最新 Release, 与本地版本号对比。"""

    result = Signal(dict)

    PAGE_URL = "https://github.com/Jmjbi/tieba-sign/releases/latest"
    API_URL = "https://api.github.com/repos/Jmjbi/tieba-sign/releases/latest"

    @staticmethod
    def _parse_ver(tag):
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", str(tag or ""))
        return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)

    @staticmethod
    def _tag_from_url(u):
        m = re.search(r"/releases/tag/([^/?#]+)", str(u or ""))
        return m.group(1) if m else ""

    @classmethod
    def _error_detail(cls, e):
        code = getattr(e, "code", None)
        detail = f"HTTP {code}" if code is not None else type(e).__name__
        body = ""
        try:
            body = e.read().decode("utf-8", "ignore")
        except Exception:
            pass
        if body:
            try:
                msg = json.loads(body).get("message", "")
                if msg:
                    detail = f"{detail}：{msg}"
            except Exception:
                pass
        reset = None
        try:
            reset = e.headers.get("X-RateLimit-Reset")
        except Exception:
            pass
        if reset:
            try:
                rtime = datetime.fromtimestamp(int(reset)).strftime("%H:%M")
                detail += f"（约 {rtime} 后恢复）"
            except Exception:
                pass
        return detail

    def _fetch_html(self):
        """走 releases/latest 页面: GitHub 302 跳到具体 tag 页, 不占用 API 限额。"""
        req = urllib.request.Request(
            self.PAGE_URL,
            headers={"User-Agent": main.HEADERS["User-Agent"], "Accept": "text/html"},
        )
        with urllib.request.urlopen(req, timeout=10, context=_SSL_CONTEXT) as resp:
            final = resp.url
        return self._tag_from_url(final), final or self.PAGE_URL

    def _fetch_api(self):
        req = urllib.request.Request(
            self.API_URL,
            headers={
                "User-Agent": main.HEADERS["User-Agent"],
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(req, timeout=10, context=_SSL_CONTEXT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        tag = str(data.get("tag_name", "")).strip()
        return tag, data.get("html_url") or self.PAGE_URL

    def run(self):
        try:
            try:
                tag, url = self._fetch_html()
            except Exception:
                # 页面通道被限时回退 API(可能仍受未认证限流, 错误详情会一并展示)
                tag, url = self._fetch_api()
            if not tag:
                self.result.emit({"status": "error", "detail": _tr(self.lang, "update_no_tag")})
                return
            remote = self._parse_ver(tag)
            local = self._parse_ver(APP_VERSION)
            if remote > local:
                self.result.emit({"status": "new", "version": tag, "url": url})
            else:
                self.result.emit({"status": "latest", "version": tag or APP_VERSION})
        except urllib.error.HTTPError as e:
            self.result.emit({"status": "error", "detail": self._error_detail(e)})
        except Exception as e:
            self.result.emit({"status": "error", "detail": str(e)})


class UpdateDownloadWorker(_LangWorker):
    """下载对应语言的 Release 完整包并解压校验, 供本地静默替换。"""

    progress = Signal(float, float)  # 已下载 MB, 总 MB(未知为 0)
    done = Signal(str)             # 解压后的新包根目录(含 TiebaSign.exe)
    failed = Signal(str)

    def __init__(self, tag, lang="zh", parent=None):
        super().__init__(lang, parent)
        self.tag = tag
        self._stop = False

    def stop(self):
        self._stop = True

    def _asset_name(self):
        suffix = "en" if self.lang == "en" else "zh"
        return f"TiebaSign-{self.tag}-windows-x64-{suffix}.zip"

    def _download_url(self):
        owner = main.CLOUD_REPO_OWNER
        name = main.CLOUD_REPO_NAME
        return f"https://github.com/{owner}/{name}/releases/download/{self.tag}/{self._asset_name()}"

    @staticmethod
    def _cleanup(workdir: str) -> None:
        """下载失败/中断后清理临时解压目录; 成功目录保留给外部替换脚本消费。"""
        shutil.rmtree(workdir, ignore_errors=True)

    def run(self):
        workdir = os.path.join(tempfile.gettempdir(), "TiebaSign-update", self.tag)
        try:
            if os.path.exists(workdir):
                shutil.rmtree(workdir, ignore_errors=True)
            os.makedirs(workdir, exist_ok=True)
            zip_path = os.path.join(workdir, self._asset_name())

            req = urllib.request.Request(
                self._download_url(),
                headers={
                    "User-Agent": main.HEADERS["User-Agent"],
                    "Accept": "application/zip",
                },
            )
            downloaded = 0
            total = 0
            with urllib.request.urlopen(req, timeout=30, context=_SSL_CONTEXT) as resp:
                cl = resp.headers.get("Content-Length")
                total = int(cl) if cl and cl.isdigit() else 0
                with open(zip_path, "wb") as f:
                    while not self._stop:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        self.progress.emit(downloaded / 1048576, total / 1048576)
            if self._stop:
                self._cleanup(workdir)
                self.failed.emit(_tr(self.lang, "update_fail", "stopped"))
                return
            if downloaded == 0:
                raise ValueError("downloaded 0 bytes")

            extract_dir = os.path.join(workdir, "new")
            os.makedirs(extract_dir, exist_ok=True)
            with zipfile.ZipFile(zip_path) as z:
                bad = z.testzip()
                if bad:
                    raise ValueError(f"zip corrupt: {bad}")
                z.extractall(extract_dir)
            pkg_root = os.path.join(extract_dir, "TiebaSign")
            if not os.path.exists(os.path.join(pkg_root, "TiebaSign.exe")):
                raise ValueError("package missing TiebaSign.exe")
            self.done.emit(pkg_root)
        except Exception as e:
            self._cleanup(workdir)
            self.failed.emit(f"{type(e).__name__}: {str(e)[:160]}")


class CloudMetaWorker(_LangWorker):
    """后台拉取云端公开索引, 为本地缺失的描述/头像补缺; 纯只读下载, 不上报本机信息。"""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, forums, lang="zh", parent=None):
        super().__init__(lang, parent)
        self.forums = forums

    def run(self):
        try:
            index = main.fetch_cloud_index()
            if index is None:
                err = getattr(main, "_LAST_CLOUD_ERROR", "") or ""
                if err:
                    self.failed.emit(_tr(self.lang, "cloud_error", err))
                else:
                    self.failed.emit(_tr(self.lang, "cloud_network"))
                return
            stub = _LogStub(lambda m: None)
            stats = main.apply_cloud_meta(self.forums, index, stub)
            self.done.emit({"forums": self.forums, "stats": stats})
        except Exception as e:
            self.failed.emit(_tr(self.lang, "cloud_error", str(e)))


class ThreadCountWorker(_LangWorker):
    """后台逐吧联网取帖子总数并回填 threads; 不补头像/描述/分类; 支持中途取消。"""

    done = Signal(list)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, forums, sess, lang="zh", parent=None):
        super().__init__(lang, parent)
        self.forums = forums
        self.sess = sess
        self._stop = False

    def request_stop(self):
        """请求停止: 循环在下一个吧之前退出, 不回填/不刷新列表。"""
        self._stop = True

    def run(self):
        try:
            for f in self.forums:
                if self._stop:
                    break
                if not isinstance(f, dict):
                    continue
                name = f.get("name")
                if not name:
                    continue
                old = str(f.get("threads") or "")
                f["threads"] = main.fetch_thread_num(self.sess, name, old)
            if self._stop:
                self.cancelled.emit()
                return
            self.done.emit(self.forums)
        except Exception as e:
            self.failed.emit(_tr(self.lang, "cloud_error", str(e)))


class CrossAccountReviewWorker(_LangWorker):
    """本地判当日全部签完后, 联网复核其他账户是否存在新增(未签)关注吧。

    逐账户用其凭据拉取最新关注列表, 比对当日已签集合; 存在未签吧即视为待签账户。
    单个账户登录失效/拉取失败则跳过, 不影响其他账户复核。
    """

    pending_found = Signal(list)
    failed = Signal(str)

    def __init__(self, accounts, current_id, attempted, lang="zh", parent=None):
        super().__init__(lang, parent)
        self._accounts = accounts
        self._current_id = current_id
        self._attempted = set(attempted or [])
        self._stop = False

    def request_stop(self):
        """请求停止: 循环在下一个账户之前退出。"""
        self._stop = True

    def run(self):
        try:
            pending = []
            for a in self._accounts:
                if self._stop:
                    break
                aid = a.get("id")
                if not aid or aid == self._current_id or aid in self._attempted:
                    continue
                bduss = a.get("BDUSS", "")
                if not bduss:
                    continue
                try:
                    sess = main.build_session({
                        "BDUSS": bduss,
                        "STOKEN": a.get("STOKEN", ""),
                        "cookies": a.get("cookies") or {},
                    })
                    stub = _LogStub(lambda m: None)
                    forums = main.fetch_followed(sess, stub, lang=self.lang)
                    done = main.account_done_today(aid)
                    if any(isinstance(f, dict) and f.get("name")
                           and f["name"] not in done for f in forums):
                        pending.append(a)
                except Exception:
                    continue
            self.pending_found.emit(pending)
        except Exception as e:
            self.failed.emit(_tr(self.lang, "cloud_error", str(e)))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = None
        self.sess = None
        self.tbs = None
        self.lang = main.get_lang()
        # 先加载配置以确定当前账户目录, 再读当日签到缓存; 否则会读到 default 账户的缓存
        try:
            self.cfg = main.load_config()
        except SystemExit:
            self.cfg = None
        self.cache = main.load_cache()
        self.fetch_worker = None
        self.sign_worker = None
        self._sign_busy = False   # 签到派发中标志: 拦截 on_start 重入窗口(worker 尚未 start 前)
        self.update_worker = None
        self.update_dl_worker = None
        self.cloud_worker = None
        self.thread_worker = None
        self.review_worker = None
        self._thread_target = None  # 本次新帖运算的单吧名; None 表示全量
        self._forums = []
        # 清单是否已是当前账户一次成功联网拉取的结果; 离线快照填充为 False, 联网就绪才为 True。
        # 签到派发据此避免用陈旧/上一账户清单判重, 漏掉新关注的吧。
        self._forums_loaded = False
        self._has_success = False   # 本次会话是否有成功签到
        self._quit_clicks = 0       # 未完成时退出按钮点击计数(三击退出)
        self._auto_run = False      # 本次是否由自动签到触发(结束后弹倒计时退出框)
        self._auto_attempted = set()  # 本次自动轮签流程已尝试切换过的账户 id, 防止失败账户反复死循环
        self._last_tip_text = ""      # 上一条状态栏打趣语, 避免连续两次抽到同一条
        self._quip_timer = None       # 主文案停留 3 秒后切换打趣语的定时器
        self._quip_fade = None        # 打趣语渐隐/渐显动画
        self._pending_quip = ""       # 待切换的打趣语
        self._pending_quip_base = None  # 打趣语对应的主文案(被新状态覆盖则放弃切换)
        self._status_effect_obj = None  # 状态栏透明度特效(懒加载)
        self._status_float = None      # 悬浮上下飘动动画
        self._status_float_y0 = 0      # 悬浮动画起始 y 坐标
        self._type_timer = None        # 反应句逐字渐显定时器
        self._type_delay = None        # 颜文字先出后的逐字延迟定时器
        self._type_words = ""          # 待逐字显示的文字部分
        self._type_kao = ""            # 句尾颜文字部分(先显示)
        self._type_sep = ""            # 文字与颜文字间分隔符
        self._type_index = 0           # 逐字已出字符数
        self._type_done_callback = None  # 逐字动画完成后的回调(一次性)
        self._grow_timer = None        # 单击平滑放大定时器
        self._grow_start = 0.0         # 单击放大起始时刻
        self._base_pt = 0.0            # 基准字号(磅)
        self._click_lock_until = 0.0   # 双击后 0.3s 冷却截止时刻
        # Te 长时待机关闭链路
        self._te_last_active = time.monotonic()  # 最后一次有效操作时刻
        self._te_stage = 0             # 0=未触发 1=Te-1 已出 2=T-2 活动中 3=倒数退出中
        self._te_monitor = None        # 1s 闲置监控定时器
        self._te_sched = []            # 活动 singleShot 定时器
        self._te_queue = []            # 待跑活动队列(排队执行, busy 不丢弃)
        self._te_t2_scheduled = False  # T-2-1/2 是否已入队
        self._te_act3_done = False     # 活动3(82s 固定)是否已跑
        self._te_activity_busy = False # 活动阻隔: 同一时间只跑一个窗口活动
        self._te_act_timer = None      # 活动2/3 节拍定时器
        self._te_act_anim = None       # 活动1 位置动画引用(防回收)
        self._te_win_pos0 = None       # 活动前窗口位置
        self._te_kao_left = 0          # 活动3 剩余刷屏轮数
        self._te_kao_idx = 0
        self._te_count_timer = None    # 倒数定时器
        self._te_count_left = 0
        self._te_quit_timer = None     # 倒数结束后延迟退出定时器
        # Te-5 被唤醒反击链(倒数中被单击/双击触发)
        self._te5_active = False       # 是否处于 Te-5 链(屏蔽普通 Te 监控)
        self._te5_queue = []           # 待输出的反击句队列
        self._te5_step_timer = None    # 句间 1.5s 间隔定时器
        self._te5_count_timer = None   # 末句 3s 倒数定时器
        self._te5_count_left = 0
        self._te5_template = ""        # 末句模板(含 %d 占位)
        self._te5_fade = None          # Te-5 渐隐/渐显动画引用(防回收)
        self._review_startup = False  # 本次复核是否为启动后 D 链路(不弹自动结束框)
        self._startup_review_done = False  # 启动 D 复核是否已触发过(仅一次)
        self._forum_names = set()    # 当前列表吧名, 用于日志中把吧名标白
        self._hidden = set(main.load_hidden().keys())  # 已隐藏吧名(仍签到, 不进日志, 不参与新帖)
        self._show_hidden = False   # Alt+Q 临时开关: 是否在列表显示隐藏吧(仅内存, 不持久化)
        self._forum_names_sorted = []  # 按长度降序排序的吧名缓存, 避免每行日志重复排序
        # 全选/全不选逻辑态覆盖: None=各行以控件实际状态为准; True/False=逻辑上整体选中/未选,
        # 可视区外的勾选框暂不刷新视觉, 滚动进入视野时再补绘, 以此缓解批量绘制压力。
        self._select_all_override = None
        self._new_view = False         # 是否处于"新帖置顶"临时视图(仅内存)
        self._preserved_order = None   # 临时视图前的原始顺序(吧名列表)
        self._build_ui()
        self._load_snapshot_then_refresh()
        # 启动后延迟触发一次自动签到(等待本地快照填充到列表)
        if main.get_auto_sign():
            QTimer.singleShot(1000, self._maybe_auto_sign)
        # 每天首次启动自动检查一次更新; 当天内再次启动不再自动检查
        self._update_auto = False
        if main.get_last_update_check() != date.today().isoformat():
            main.set_last_update_check(date.today().isoformat())
            QTimer.singleShot(1500, lambda: self.on_check_update(auto=True))
        self._te_start_monitor()

    def t(self, key: str, *a, **kw) -> str:
        return _tr(self.lang, key, *a, **kw)

    def _pick_status_tip(self, group: str) -> str:
        """从指定分组随机取一条打趣语; 与上一条重复则重抽一次。"""
        pool = STATUS_TIPS.get(self.lang, STATUS_TIPS["zh"]).get(group, [])
        if not pool:
            return ""
        pick = random.choice(pool)
        if len(pool) > 1 and pick == self._last_tip_text:
            pick = random.choice(pool)
        self._last_tip_text = pick
        return pick

    def _get_status_effect(self) -> QGraphicsOpacityEffect:
        """懒加载状态栏透明度特效。"""
        if self._status_effect_obj is None:
            self._status_effect_obj = QGraphicsOpacityEffect(self.lbl_status)
            self.lbl_status.setGraphicsEffect(self._status_effect_obj)
            self._status_effect_obj.setOpacity(1.0)
        return self._status_effect_obj

    def _cancel_quip(self) -> None:
        """取消尚未执行的打趣语切换, 复位透明度。"""
        if self._quip_timer is not None:
            self._quip_timer.stop()
            self._quip_timer = None
        if self._quip_fade is not None:
            self._quip_fade.stop()
            self._quip_fade = None
        self._stop_type()
        self._pending_quip = ""
        self._pending_quip_base = None
        if self._status_effect_obj is not None:
            self._status_effect_obj.setOpacity(1.0)

    def _set_status_tail(self, base: str, group: str) -> None:
        """先显示与日志相符的主文案, 3 秒后经两次 0.5 秒渐隐/渐显切到打趣语。"""
        self._cancel_quip()
        self.lbl_status.setText(base)
        quip = self._pick_status_tip(group)
        if not quip:
            return
        self._pending_quip = quip
        self._pending_quip_base = base if base else None
        self._quip_timer = QTimer(self)
        self._quip_timer.setSingleShot(True)
        self._quip_timer.timeout.connect(self._begin_quip_fade)
        self._quip_timer.start(3000)

    def _begin_quip_fade(self) -> None:
        """主文案停留 3 秒后渐隐; 若已被新状态覆盖则放弃切换。"""
        if self._pending_quip_base is not None and self.lbl_status.text() != self._pending_quip_base:
            self._cancel_quip()
            return
        eff = self._get_status_effect()
        self._quip_fade = QPropertyAnimation(eff, b"opacity", self)
        self._quip_fade.setDuration(500)
        self._quip_fade.setEasingCurve(QEasingCurve.InOutQuad)
        self._quip_fade.setStartValue(1.0)
        self._quip_fade.setEndValue(0.0)
        self._quip_fade.finished.connect(self._swap_to_quip)
        self._quip_fade.start()

    def _swap_to_quip(self) -> None:
        """渐隐结束后换打趣语: 颜文字先出, 文字延迟后逐字渐显, 再渐显。"""
        self._render_quip(self._pending_quip)
        eff = self._get_status_effect()
        self._quip_fade = QPropertyAnimation(eff, b"opacity", self)
        self._quip_fade.setDuration(500)
        self._quip_fade.setEasingCurve(QEasingCurve.InOutQuad)
        self._quip_fade.setStartValue(0.0)
        self._quip_fade.setEndValue(1.0)
        self._quip_fade.finished.connect(lambda: setattr(self, "_quip_fade", None))
        self._quip_fade.start()
        self._pending_quip = ""
        self._pending_quip_base = None

    @staticmethod
    def _is_text_char(ch: str) -> bool:
        """判断是否为句子主体文字字符(汉字/ASCII 字母数字/文字标点); 括号假名希腊符号归颜文字。"""
        o = ord(ch)
        if 0x4e00 <= o <= 0x9fff:
            return True
        if ch.isascii() and ch.isalnum():
            return True
        return ch in "，。！？、；：“”‘’《》…—·〜～~,!.?':\""

    @classmethod
    def _split_kaomoji(cls, text: str):
        """把一句拆成 (文字部分, 句尾颜文字部分); 无颜文字时后者为空。"""
        last = -1
        for i, ch in enumerate(text):
            if cls._is_text_char(ch):
                last = i
        if last < 0:
            return "", text.strip()
        words = text[:last + 1].rstrip()
        kao = text[last + 1:].strip()
        return words, kao

    def _render_quip(self, text: str) -> None:
        """颜文字先正常显示, 0.3 秒后文字部分逐字从左至右渐显。"""
        self._stop_type()
        words, kao = self._split_kaomoji(text)
        self._type_words = words
        self._type_kao = kao
        self._type_sep = " " if words and kao else ""
        self._type_index = 0
        self.lbl_status.setText(kao)
        self._type_delay = QTimer(self)
        self._type_delay.setSingleShot(True)
        self._type_delay.timeout.connect(self._start_type)
        self._type_delay.start(300)

    def _start_type(self) -> None:
        if not self._type_words:
            return
        self._type_timer = QTimer(self)
        self._type_timer.timeout.connect(self._type_next)
        self._type_timer.start(45)

    def _type_next(self) -> None:
        self._type_index += 1
        partial = self._type_words[:self._type_index]
        self.lbl_status.setText(partial + self._type_sep + self._type_kao)
        if self._type_index >= len(self._type_words):
            self._stop_type()

    def _stop_type(self) -> None:
        for attr in ("_type_delay", "_type_timer"):
            t = getattr(self, attr, None)
            if t is not None:
                t.stop()
                setattr(self, attr, None)
        cb = self._type_done_callback
        self._type_done_callback = None
        if cb is not None:
            cb()

    def eventFilter(self, obj, event):
        """状态栏悬浮飘动; 单击平滑放大; 双击切互动打趣句; 应用级有效操作重置 Te 闲置。"""
        et = event.type()
        if et in (QEvent.MouseButtonPress, QEvent.KeyPress) and self._is_valid_action(obj, event):
            self._te_reset_active()
        if obj is self.lbl_status:
            if et == QEvent.Enter:
                self._status_hover(True)
            elif et == QEvent.Leave:
                self._status_hover(False)
            elif et in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
                if self._te5_active:
                    # Te-5 反击链进行中: 单击/双击均不响应(不放大、不切句、不设冷却)
                    return super().eventFilter(obj, event)
                elif self._te_stage == 3:
                    # 倒数中被单击/双击: 撤回关闭计时, 进入 Te-5 反击链
                    self._te5_activate()
                elif et == QEvent.MouseButtonPress:
                    if event.button() == Qt.LeftButton and not self._click_locked():
                        self._animate_grow()
                else:
                    if not self._click_locked():
                        self._show_tap_quip()
                        self._click_lock_until = time.monotonic() + 0.3
        return super().eventFilter(obj, event)

    _INTERACTIVE_WIDGETS = {"QPushButton", "QCheckBox", "QComboBox", "QLineEdit",
                            "QListWidget", "QSpinBox", "QRadioButton", "QMenu"}

    def _is_valid_action(self, obj, event) -> bool:
        """判断是否为程序内有效操作(无功能区点击不计入闲置重置)。"""
        if event.type() == QEvent.KeyPress:
            return True
        if event.type() == QEvent.MouseButtonPress:
            return obj is not None and type(obj).__name__ in self._INTERACTIVE_WIDGETS
        return False

    def _click_locked(self) -> bool:
        return time.monotonic() < self._click_lock_until

    def _animate_grow(self) -> None:
        """单击: 1 秒内平滑放大到 1.15 倍(ease-out)。"""
        if self._grow_timer is not None:
            return
        if self._base_pt <= 0:
            f = self.lbl_status.font()
            self._base_pt = f.pointSizeF() if f.pointSizeF() > 0 else 9.0
        self._grow_start = time.monotonic()
        self._grow_timer = QTimer(self)
        self._grow_timer.timeout.connect(self._grow_tick)
        self._grow_timer.start(16)

    def _grow_tick(self) -> None:
        t = (time.monotonic() - self._grow_start) / 1.0
        if t >= 1:
            t = 1.0
            self._grow_timer.stop()
            self._grow_timer = None
        ease = 1.0 - (1.0 - t) ** 2
        self._apply_grow(1.0 + 0.15 * ease)

    def _apply_grow(self, v: float) -> None:
        f = self.lbl_status.font()
        f.setPointSizeF(self._base_pt * v)
        self.lbl_status.setFont(f)

    def _status_hover(self, enter: bool) -> None:
        """悬浮时不改变字号/字重, 仅做小幅上下飘动动画; 离开停止并复位。"""
        lbl = self.lbl_status
        if enter:
            self._status_float_y0 = lbl.y()
            if self._status_float is not None:
                self._status_float.stop()
            self._status_float = QPropertyAnimation(lbl, b"pos", self)
            self._status_float.setDuration(1200)
            self._status_float.setLoopCount(-1)
            self._status_float.setEasingCurve(QEasingCurve.InOutQuad)
            x = lbl.x()
            y0 = self._status_float_y0
            self._status_float.setKeyValueAt(0.0, QPoint(x, y0))
            self._status_float.setKeyValueAt(0.5, QPoint(x, y0 - 2))
            self._status_float.setKeyValueAt(1.0, QPoint(x, y0))
            self._status_float.start()
        else:
            if self._status_float is not None:
                self._status_float.stop()
                self._status_float = None
            lbl.move(lbl.x(), self._status_float_y0)

    def _show_tap_quip(self) -> None:
        """双击状态栏: 取消待切换, 逐字显示一条互动打趣句。"""
        self._cancel_quip()
        quip = self._pick_status_tip("tap")
        if quip:
            self._render_quip(quip)

    # ---------------- Te 长时待机关闭链路 ----------------
    def _te_tip(self, key: str) -> str:
        pool = TE_TIPS.get(self.lang, TE_TIPS["zh"]).get(key, "")
        if isinstance(pool, list):
            return random.choice(pool) if pool else ""
        return pool

    def _te_pool(self, key: str) -> list:
        """取原始列表(用于按序号配对, 不做随机抽取)。"""
        pool = TE_TIPS.get(self.lang, TE_TIPS["zh"]).get(key, [])
        return pool if isinstance(pool, list) else []

    def _te_busy(self) -> bool:
        """后台是否有任务在跑; 忙碌期间不推进待机退出。"""
        for w in (self.sign_worker, self.fetch_worker, self.thread_worker,
                  self.cloud_worker, self.review_worker, self.update_worker,
                  self.update_dl_worker):
            if w is not None and getattr(w, "isRunning", lambda: False)():
                return True
        return bool(self._sign_busy)

    def _te_start_monitor(self) -> None:
        if self._te_monitor is None:
            self._te_monitor = QTimer(self)
            self._te_monitor.timeout.connect(self._te_tick)
            self._te_monitor.start(1000)

    def _te_reset_active(self) -> None:
        """有效操作: 刷新闲置计时; Te 已触发则整条撤回。Te-5 链中不打断。"""
        if self._te5_active:
            return
        if self._te_stage != 0:
            self._te_cancel()
        self._te_last_active = time.monotonic()

    def _te_tick(self) -> None:
        if self._te5_active:
            return
        if self._te_busy():
            self._te_last_active = time.monotonic()
            return
        idle = time.monotonic() - self._te_last_active
        # Te-1: 满 50s 随机一条唤醒语
        if self._te_stage == 0 and idle >= TE_WAKE_TE1:
            self._te_trigger_te1()
        # T-2-1/2: 满 60s 起 18s 窗口内随机入队
        if not self._te_t2_scheduled and idle >= TE_T2_START:
            self._te_schedule_t2()
        # 活动3: 固定 82s 入队(排队执行, 不丢弃)
        if not self._te_act3_done and idle >= TE_ACT3_FIXED:
            self._te_enqueue(3)
            self._te_act3_done = True
        # Te-3: 满 90s 进入 10s 倒数
        if self._te_stage < 3 and idle >= TE_COUNTDOWN_START:
            self._te_enter_countdown()

    def _te_trigger_te1(self) -> None:
        self._te_stage = 1
        self._cancel_quip()
        msg = self._te_tip("te1")
        self.lbl_status.setText(msg)
        self._append_log(msg, "warn")

    def _te_schedule_t2(self) -> None:
        """T-2-1/2 随机顺序, 在 60s 之后 0~18s 内随机延迟入队。"""
        self._te_t2_scheduled = True
        order = [1, 2]
        random.shuffle(order)
        delays = sorted(random.sample(range(0, TE_T2_WINDOW + 1), 2))
        for act, delay in zip(order, delays):
            t = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(lambda a=act: self._te_enqueue(a))
            t.start(delay * 1000)
            self._te_sched.append(t)
        self._te_stage = 2

    def _te_enqueue(self, act: int) -> None:
        """活动入队; 已进倒数则不再加入。"""
        if self._te_stage >= 3:
            return
        if act not in self._te_queue:
            self._te_queue.append(act)
        self._te_run_next()

    def _te_run_next(self) -> None:
        """队列取出下一个活动; busy/后台忙时留在队列, 不丢弃。"""
        if self._te_activity_busy or not self._te_queue:
            return
        if self._te_busy():
            return
        act = self._te_queue.pop(0)
        self._te_activity_busy = True
        self._te_win_pos0 = self.pos()
        if act == 1:
            self._te_act_move()
        elif act == 2:
            self._te_act_shake()
        else:
            self._te_act_kao()

    def _te_activity_done(self) -> None:
        self._te_activity_busy = False
        self._te_act_anim = None
        if self._te_win_pos0 is not None:
            self.move(self._te_win_pos0)
        self._te_run_next()

    def _te_act_move(self) -> None:
        """活动1(T-2-1): 四向移动 3s 后回到原位。"""
        x0, y0 = self._te_win_pos0.x(), self._te_win_pos0.y()
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(TE_ACT_MOVE_MS)
        anim.setEasingCurve(QEasingCurve.InOutQuad)
        anim.setKeyValueAt(0.0, QPoint(x0, y0))
        anim.setKeyValueAt(0.25, QPoint(x0 + 24, y0 - 18))
        anim.setKeyValueAt(0.5, QPoint(x0 - 24, y0 + 18))
        anim.setKeyValueAt(0.75, QPoint(x0 - 18, y0 - 14))
        anim.setKeyValueAt(1.0, QPoint(x0, y0))
        anim.finished.connect(self._te_activity_done)
        self._te_act_anim = anim
        self.lbl_status.setText(self._te_tip("t2_1"))
        anim.start()

    def _te_act_shake(self) -> None:
        """活动2(T-2-2): 上下震动 3s。"""
        self.lbl_status.setText(self._te_tip("t2_2"))
        self._te_shake_t = 0
        self._te_act_timer = QTimer(self)
        self._te_act_timer.timeout.connect(self._te_shake_tick)
        self._te_act_timer.start(30)

    def _te_shake_tick(self) -> None:
        self._te_shake_t += 30
        x0, y0 = self._te_win_pos0.x(), self._te_win_pos0.y()
        if self._te_shake_t >= TE_ACT_MOVE_MS:
            self.move(x0, y0)
            self._te_act_timer.stop()
            self._te_act_timer = None
            self._te_activity_done()
            return
        dy = int(5 * math.sin(self._te_shake_t / 60.0))
        self.move(x0, y0 + dy)

    def _te_act_kao(self) -> None:
        """活动3(82s 固定): 状态栏轮换颜文字, 日志隔行刷唤醒语, 共 N 轮。"""
        self.lbl_status.setText(self._te_tip("act3"))
        self._te_kao_left = TE_KAO_ROUNDS
        self._te_kao_idx = 0
        self._te_act_timer = QTimer(self)
        self._te_act_timer.timeout.connect(self._te_kao_tick)
        self._te_act_timer.start(500)

    def _te_kao_tick(self) -> None:
        if self._te_kao_left <= 0:
            self._te_act_timer.stop()
            self._te_act_timer = None
            self._te_activity_done()
            return
        kao_pool = self._te_pool("kao")
        wake_pool = self._te_pool("wake")
        idx = self._te_kao_idx % len(kao_pool)
        self.lbl_status.setText(kao_pool[idx])
        self._te_kao_idx += 1
        try:
            self._append_log(wake_pool[idx % len(wake_pool)])
            self._append_log("")  # 隔行输出唤醒语
        except Exception:
            pass
        self._te_kao_left -= 1

    def _te_enter_countdown(self) -> None:
        self._te_stage = 3
        self._te_cancel_sched()
        self._te_queue = []
        self._te_count_left = TE_COUNTDOWN_SECS
        self._te_refresh_countdown()
        self._te_count_timer = QTimer(self)
        self._te_count_timer.timeout.connect(self._te_count_tick)
        self._te_count_timer.start(1000)

    def _te_refresh_countdown(self) -> None:
        self.lbl_status.setText(self._te_tip("countdown") % self._te_count_left)

    def _te_count_tick(self) -> None:
        self._te_count_left -= 1
        if self._te_count_left > 0:
            self._te_refresh_countdown()
            return
        self._te_count_timer.stop()
        self._te_count_timer = None
        msg = self._te_tip("te4")
        self.lbl_status.setText(msg)
        self._append_log(msg, "warn")
        self._te_quit_timer = QTimer(self)
        self._te_quit_timer.setSingleShot(True)
        self._te_quit_timer.timeout.connect(self._te_shutdown)
        self._te_quit_timer.start(1000)

    def _te_shutdown(self) -> None:
        QApplication.quit()

    def _te_cancel_sched(self) -> None:
        for t in self._te_sched:
            t.stop()
        self._te_sched = []

    def _te_cancel(self) -> None:
        """撤回整条 Te 链路: 停定时器/活动, 复位窗口位置, 监控继续计时。"""
        self._te_cancel_sched()
        self._te_queue = []
        if self._te_act_timer is not None:
            self._te_act_timer.stop()
            self._te_act_timer = None
        if self._te_act_anim is not None:
            self._te_act_anim.stop()
            self._te_act_anim = None
        if self._te_count_timer is not None:
            self._te_count_timer.stop()
            self._te_count_timer = None
        if self._te_quit_timer is not None:
            self._te_quit_timer.stop()
            self._te_quit_timer = None
        if self._te_win_pos0 is not None:
            self.move(self._te_win_pos0)
        self._te_activity_busy = False
        self._te_t2_scheduled = False
        self._te_act3_done = False
        self._te_stage = 0

    # ---------------- Te-5 被唤醒反击链 ----------------
    def _te5_activate(self) -> None:
        """倒数中被单击/双击: 撤回原关闭计时 -> 放大 -> 1s 渐隐渐显 -> 反击链。"""
        if self._te5_active:
            return
        self._te5_active = True
        self._te_cancel()          # 停掉普通 Te 的倒数/退出/活动
        self._cancel_quip()
        self._animate_grow()       # 先触发单击放大
        self._te5_queue = list(self._te_pool("te5"))
        # 1s 渐隐(0.5s) -> 渐显(0.5s), 结束后出第一句
        eff = self._get_status_effect()
        eff.setOpacity(1.0)
        fade_out = QPropertyAnimation(eff, b"opacity", self)
        fade_out.setDuration(500)
        fade_out.setEasingCurve(QEasingCurve.InOutQuad)
        fade_out.setStartValue(1.0)
        fade_out.setEndValue(0.0)
        fade_out.finished.connect(self._te5_fade_in)
        self._te5_fade = fade_out
        fade_out.start()

    def _te5_fade_in(self) -> None:
        eff = self._get_status_effect()
        fade_in = QPropertyAnimation(eff, b"opacity", self)
        fade_in.setDuration(500)
        fade_in.setEasingCurve(QEasingCurve.InOutQuad)
        fade_in.setStartValue(0.0)
        fade_in.setEndValue(1.0)
        fade_in.finished.connect(self._te5_step)
        self._te5_fade = fade_in
        fade_in.start()

    def _te5_step(self) -> None:
        if not self._te5_queue:
            return
        text = self._te5_queue.pop(0)
        is_last = len(self._te5_queue) == 0
        if is_last:
            self._te5_template = text
            self._render_quip(text % TE5_COUNTDOWN_SECS)
            self._type_done_callback = self._te5_last_done
        else:
            self._render_quip(text)
            self._type_done_callback = self._te5_schedule_next

    def _te5_schedule_next(self) -> None:
        """上一句动画完成后, 间隔 1.5s 出下一句(间隔不含渐变/逐字时长)。"""
        self._te5_step_timer = QTimer(self)
        self._te5_step_timer.setSingleShot(True)
        self._te5_step_timer.timeout.connect(self._te5_step)
        self._te5_step_timer.start(TE5_GAP_MS)

    def _te5_last_done(self) -> None:
        """末句逐字动画完成, 启动 3s 倒数; 倒数结束自动退出。"""
        self._te5_count_left = TE5_COUNTDOWN_SECS
        self._te5_refresh_count()
        self._te5_count_timer = QTimer(self)
        self._te5_count_timer.timeout.connect(self._te5_count_tick)
        self._te5_count_timer.start(1000)

    def _te5_refresh_count(self) -> None:
        self.lbl_status.setText(self._te5_template % self._te5_count_left)

    def _te5_count_tick(self) -> None:
        self._te5_count_left -= 1
        if self._te5_count_left > 0:
            self._te5_refresh_count()
            return
        self._te5_count_timer.stop()
        self._te5_count_timer = None
        self._te_shutdown()

    def _build_ui(self):
        self.setWindowTitle(self.t("window_title"))
        self.resize(880, 560)
        self.setStyleSheet(
            "QGroupBox { font-weight: bold; border: 1px solid #555;"
            " border-radius: 6px; margin-top: 12px; padding-top: 10px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }"
            "QWidget#switchHost { border: 1px solid #4a4f5a; border-radius: 6px; background: #262a33; }"
            "QWidget#switchHost QPushButton { border: none; background: transparent; color: #e6e9ef; }"
            "QWidget#switchHost QPushButton:hover { background: #333844; border-radius: 4px; }"
        )

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(10)

        # 顶部工具栏: 左侧 F1 使用说明提示, 右侧自动签到(同一行)
        topbar = QHBoxLayout()
        self.lbl_f1_hint = QLabel(self.t("f1_hint"))
        self.lbl_f1_hint.setStyleSheet("color: #9aa0ab;")
        topbar.addWidget(self.lbl_f1_hint)
        topbar.addStretch(1)
        self.lbl_scheme = QLabel(self.t("scheme_label"))
        self.lbl_scheme.setStyleSheet("color: #9aa0ab;")
        topbar.addWidget(self.lbl_scheme)
        self.cb_scheme = QComboBox()
        self.cb_scheme.setMinimumHeight(32)
        self.cb_scheme.setToolTip(self.t("scheme_tip"))
        for i in range(1, 6):
            self.cb_scheme.addItem(self.t("scheme_lv%d" % i))
        topbar.addWidget(self.cb_scheme)
        self.btn_auto = QPushButton(self.t("auto_off"))
        self.btn_auto.setCheckable(True)
        self.btn_auto.setMinimumHeight(32)
        self.btn_auto.setToolTip(self.t("auto_tip"))
        topbar.addWidget(self.btn_auto)
        root.addLayout(topbar)

        # 左右分栏: splitter 可拖拽调整 A / B 板块宽度
        body = QSplitter(Qt.Horizontal)
        body.setHandleWidth(12)

        # A 板块（左）：关注的吧
        self.group_a = QGroupBox(self.t("group_a"))
        va = QVBoxLayout(self.group_a)
        # 两行三列: 列1 获取贴吧信息独占两行(大按钮); 列2 上云端补全/下清理缓存;
        # 列3 上管理账户/下切换账户
        grid = QGridLayout()
        grid.setSpacing(6)
        self.btn_refresh = QPushButton(self.t("refresh_btn"))
        self.btn_refresh.setObjectName("btn_refresh")
        self._apply_refresh_style(False)
        self.btn_cloud = QPushButton(self.t("cloud_btn"))
        self.btn_cloud.setToolTip(self.t("cloud_tip"))
        self.btn_clear = QPushButton(self.t("clear_btn"))
        self.btn_manage = QPushButton(self.t("manage"))
        # 复合账户切换按钮: 外壳一个整体, 主区=弹窗切换, 右侧竖列 ▲/▼=快速循环切换
        switch_host = QWidget()
        switch_host.setObjectName("switchHost")
        switch_row = QHBoxLayout(switch_host)
        switch_row.setContentsMargins(8, 0, 4, 0)
        switch_row.setSpacing(4)
        self.btn_switch = QPushButton(self.t("switch"))
        self.btn_acc_up = QPushButton("▲")
        self.btn_acc_down = QPushButton("▼")
        self.btn_acc_up.setFixedWidth(24)
        self.btn_acc_down.setFixedWidth(24)
        self.btn_acc_up.setToolTip(self.t("acc_up_tip"))
        self.btn_acc_down.setToolTip(self.t("acc_down_tip"))
        switch_row.addWidget(self.btn_switch, 1)
        arrow_col = QVBoxLayout()
        arrow_col.setSpacing(0)
        arrow_col.addWidget(self.btn_acc_up)
        arrow_col.addWidget(self.btn_acc_down)
        switch_row.addLayout(arrow_col)
        for b in (self.btn_cloud, self.btn_clear, self.btn_manage, switch_host):
            b.setMinimumHeight(32)
        self.btn_refresh.setMinimumHeight(56)
        grid.addWidget(self.btn_refresh, 0, 0, 2, 1)
        grid.addWidget(self.btn_cloud, 0, 1)
        grid.addWidget(self.btn_clear, 1, 1)
        grid.addWidget(self.btn_manage, 0, 2)
        grid.addWidget(switch_host, 1, 2)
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
        self.lw.verticalScrollBar().valueChanged.connect(lambda *_: self._sync_visible_checks())
        va.addWidget(self.lw, 1)

        self._sc_toggle_hidden = QShortcut(QKeySequence("Alt+Q"), self)
        self._sc_toggle_hidden.activated.connect(self._toggle_show_hidden)

        # 快捷键: F1 总览弹窗 / F3 上一账户 / F4 下一账户 / F5 自动签到开关 / F6 开始·取消查看新帖
        self._sc_help = QShortcut(QKeySequence("F1"), self)
        self._sc_help.activated.connect(self._show_help_dialog)
        self._sc_acc_prev = QShortcut(QKeySequence("F3"), self)
        self._sc_acc_prev.activated.connect(lambda: self._cycle_account(-1))
        self._sc_acc_next = QShortcut(QKeySequence("F4"), self)
        self._sc_acc_next.activated.connect(lambda: self._cycle_account(1))
        self._sc_auto = QShortcut(QKeySequence("F5"), self)
        self._sc_auto.activated.connect(self._toggle_auto_sign_by_key)
        self._sc_threads = QShortcut(QKeySequence("F6"), self)
        self._sc_threads.activated.connect(self._refresh_thread_counts)

        self.btn_start = QPushButton(self.t("start"))
        self.btn_start.setToolTip(self.t("start_tip"))
        self.btn_start.setMinimumHeight(36)
        va.addWidget(self.btn_start)
        body.addWidget(self.group_a)

        # B 板块（右）：事件窗口
        self.group_b = QGroupBox(self.t("group_b"))
        vb = QVBoxLayout(self.group_b)
        self.log_view = QTextBrowser()
        self.log_view.setReadOnly(True)
        # 外部链接一律交给系统默认浏览器打开, QTextBrowser 不做内部导航;
        # 否则点击日志贴吧链接后文档被 setSource 到外部 URL, 历史记录会被清空。
        self.log_view.setOpenExternalLinks(True)
        self.log_view.anchorClicked.connect(self._on_log_link)
        self.log_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.log_view.customContextMenuRequested.connect(self._on_log_context_menu)
        vb.addWidget(self.log_view, 1)
        # 底部按钮行: 退出程序(5) 在左, 查看新帖子(3) 在右; 新帖:退出 = 3:5
        action_row = QHBoxLayout()
        self.btn_new_threads = QPushButton(self.t("menu_new_threads"))
        self.btn_new_threads.setMinimumHeight(36)
        self.btn_quit = QPushButton(self.t("quit"))
        self.btn_quit.setToolTip(self.t("quit_tip"))
        self.btn_quit.setMinimumHeight(36)
        self._apply_quit_style()
        action_row.addWidget(self.btn_quit, 5)
        action_row.addWidget(self.btn_new_threads, 3)
        vb.addLayout(action_row)
        body.addWidget(self.group_b)
        body.setStretchFactor(0, 1)
        body.setStretchFactor(1, 1)

        root.addWidget(body, 1)

        status_row = QHBoxLayout()
        self.lbl_status = QLabel(self.t("status_ready"))
        self.lbl_status.setMinimumHeight(30)
        self.lbl_status.installEventFilter(self)
        status_row.addWidget(self.lbl_status)
        status_row.addStretch(1)
        self.lbl_version = QLabel(APP_VERSION)
        self.lbl_version.setStyleSheet("color:#9aa0ab;")
        self.lbl_version.setMinimumHeight(30)
        status_row.addWidget(self.lbl_version)
        self.btn_update = QPushButton(self.t("check_update"))
        self.btn_update.setMinimumHeight(30)
        status_row.addWidget(self.btn_update)
        root.addLayout(status_row)

        self.btn_refresh.clicked.connect(self.on_refresh)
        self.btn_clear.clicked.connect(self.on_clear_cache)
        self.btn_cloud.clicked.connect(self.on_cloud_fill)
        self.btn_auto.toggled.connect(self.on_toggle_auto_sign)
        self.cb_scheme.currentIndexChanged.connect(self.on_scheme_changed)
        self.btn_manage.clicked.connect(self.on_manage_account)
        self.btn_switch.clicked.connect(self.on_switch_account)
        self.btn_acc_up.clicked.connect(lambda: self._cycle_account(-1))
        self.btn_acc_down.clicked.connect(lambda: self._cycle_account(1))
        self.btn_start.clicked.connect(self.on_start)
        self.btn_new_threads.clicked.connect(self._refresh_thread_counts)
        self.btn_quit.clicked.connect(self.on_quit)
        self.btn_update.clicked.connect(lambda: self.on_check_update())

        # 恢复自动签到开关状态(屏蔽信号, 避免初始化时重复写盘)
        self.btn_auto.blockSignals(True)
        self.btn_auto.setChecked(main.get_auto_sign())
        self.btn_auto.blockSignals(False)
        self._refresh_auto_btn_text()
        self._select_scheme_level()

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

    def _populate(self, forums, keep_scroll=False):
        sb = self.lw.verticalScrollBar()
        _sv = sb.value() if keep_scroll else 0
        self.lw.clear()
        self._select_all_override = None
        self._forum_names = set()
        by_name = {}
        for f in forums:
            name = f["name"] if isinstance(f, dict) else f
            by_name[name] = f if isinstance(f, dict) else {"name": name}
            self._forum_names.add(name)
        self._forum_names_sorted = sorted(self._forum_names, key=len, reverse=True)
        order = main.load_order()
        order_index = {n: i for i, n in enumerate(order)}
        if not self.cache:
            self.cache = main.load_cache()
        # 主键: 未签到临时置顶(仅本次展示, 不写入长期排序缓存);
        # 次键: 信息完整度(有头像 > 有描述 > 其他);
        # 末键: 同一分组内沿用用户拖拽保存的顺序, 新贴吧排在同组老项之后
        names = list(by_name.keys())
        names.sort(key=lambda n: (1 if n in self._hidden else 0,
                                  0 if not main.is_done_today(self.cache, n) else 1,
                                  -self._completeness(by_name[n]),
                                  order_index.get(n, len(order))))
        for name in names:
            if name in self._hidden and not self._show_hidden:
                continue  # 隐藏吧默认不在 A 区域显示; Alt+Q 临时开启才可见
            f = by_name[name]
            item = QListWidgetItem()
            item.setSizeHint(QSize(60, 72))
            # 离线渲染也优先命中本地自定义头像, 避免快照残留旧云端路径
            _custom_avatar = main.load_custom_avatar(name)
            row = ForumRow(
                name,
                avatar=_custom_avatar or f.get("avatar", ""),
                desc=f.get("desc", ""),
                threads=f.get("threads", ""),
                category=f.get("category", ""),
                exp=f.get("exp", ""),
                level=f.get("level", ""),
                title=f.get("title", ""),
                thread_delta=f.get("thread_delta"),
                desc_en=f.get("desc_en", ""),
                category_en=f.get("category_en", ""),
                lang=self.lang,
            )
            item.setData(Qt.UserRole, name)
            self.lw.addItem(item)
            self.lw.setItemWidget(item, row)
            row.set_hidden_mark(name in self._hidden)
            row.alt_selected.connect(self._on_alt_select)
            row.context_requested.connect(self._show_row_menu)
            row.avatar_requested.connect(self._show_avatar_menu)
            row.desc_requested.connect(self._show_desc_menu)
            row.check.clicked.connect(self._on_manual_toggle)
        self._preserved_order = None
        self._refresh_done_hints()
        if keep_scroll:
            sb.setValue(_sv)

    def _on_alt_select(self, row):
        """Alt+点击复选框: 勾选数不超过总数一半则全选所有; 超过一半则仅选定当前吧。"""
        total = self.lw.count()
        if total == 0:
            return
        checked = 0
        for i in range(total):
            r = self.lw.itemWidget(self.lw.item(i))
            if r and self._row_checked(r):
                checked += 1
        # 批量切换期间合并重绘并屏蔽逐行信号, 避免逐行刷新排队造成粘滞卡顿。
        self.lw.setUpdatesEnabled(False)
        try:
            if checked * 2 <= total:
                self._set_all(True)
            else:
                # 单选: 退出整体覆盖, 各行控件刷成"仅当前行选中"。
                self._select_all_override = None
                for i in range(total):
                    r = self.lw.itemWidget(self.lw.item(i))
                    if r:
                        target = r is row
                        if r.check.isChecked() != target:
                            self._set_row_check_silent(r, target)
        finally:
            self.lw.setUpdatesEnabled(True)

    def _row_index(self, row) -> int:
        for i in range(self.lw.count()):
            if self.lw.itemWidget(self.lw.item(i)) is row:
                return i
        return -1

    def _find_row(self, name: str):
        """按吧名找列表行控件; 未找到返回 None。"""
        for i in range(self.lw.count()):
            item = self.lw.item(i)
            if item.data(Qt.UserRole) == name:
                return self.lw.itemWidget(item)
        return None

    def _show_row_menu(self, row, pos):
        """名字区域右键: 弹出上移/下移/置顶/置底排序菜单。"""
        idx = self._row_index(row)
        if idx < 0:
            return
        count = self.lw.count()
        menu = QMenu(self)
        act_top = menu.addAction(self.t("menu_top"))
        act_up = menu.addAction(self.t("menu_up"))
        act_down = menu.addAction(self.t("menu_down"))
        act_bottom = menu.addAction(self.t("menu_bottom"))
        menu.addSeparator()
        act_new = menu.addAction(self.t("menu_new_reset" if self._new_view else "menu_new_top"))
        menu.addSeparator()
        act_browse = menu.addAction(self.t("menu_browse"))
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
        elif chosen is act_new:
            self._on_view_new_threads()
        elif chosen is act_browse:
            self._open_forum(row)

    def _open_forum(self, row):
        """用本地默认浏览器打开当前选中贴吧主页, 一键逛逛。"""
        name = getattr(row, "name", "")
        if not name:
            return
        url = self._forum_url(name)
        QDesktopServices.openUrl(QUrl(url))

    def _on_log_link(self, url):
        """日志贴吧链接已由 setOpenExternalLinks 交给系统默认浏览器打开;
        此处不再重复打开, 也不触发 QTextBrowser 内部导航, 避免历史记录被清空。"""
        return

    def _on_log_context_menu(self, pos):
        """复用 QTextBrowser 内置右键菜单, 仅把标准动作文案换成本机语言, 功能与结构保持不变。"""
        menu = self.log_view.createStandardContextMenu(pos)
        labels = {
            "copy": self.t("menu_copy"),
            "copy link location": self.t("menu_copy_link"),
            "select all": self.t("menu_select_all"),
        }
        for act in menu.actions():
            text = act.text()
            if not text:
                continue
            base, sep, suffix = text.partition("\t")
            key = base.strip().lower()
            if key in labels:
                act.setText(labels[key] + (sep + suffix if sep else ""))
        menu.addSeparator()
        act_clear = menu.addAction(self.t("menu_clear_log"))
        chosen = menu.exec_(self.log_view.viewport().mapToGlobal(pos))
        if chosen is act_clear:
            self.log_view.clear()

    def _show_avatar_menu(self, row, pos):
        """头像区域右键: 云端重新获取头像、去吧里逛逛、查看当前吧新帖子(仅本吧)。"""
        if self._row_index(row) < 0:
            return
        menu = QMenu(self)
        hidden = row.name in self._hidden
        # T-1 头像 / 内容操作区: T-1-1 本地上传头像, T-1-2 重新获取头像,
        # (条件)返回默认头像, T-1-3 查看当前吧新帖子
        act_upload = menu.addAction(self.t("avatar_upload"))
        act_refresh = menu.addAction(self.t("avatar_refresh"))
        # 仅有本地自定义头像时才出现「返回默认头像」
        act_reset = None
        if main.load_custom_avatar(row.name):
            act_reset = menu.addAction(self.t("avatar_reset"))
        act_new = menu.addAction(self.t("menu_new_threads_one"))
        menu.addSeparator()
        # T-2 导航区: T-2-1 去吧里逛逛
        act_browse = menu.addAction(self.t("menu_browse"))
        menu.addSeparator()
        # T-3 隐藏状态区: T-3-1 隐藏此吧, T-3-2 取消隐藏此吧; 不可用项按当前态禁用
        act_hide = menu.addAction(self.t("menu_hide"))
        act_unhide = menu.addAction(self.t("menu_unhide"))
        act_hide.setEnabled(not hidden)
        act_unhide.setEnabled(hidden)
        chosen = menu.exec(pos)
        if chosen is None:
            return
        if chosen is act_upload:
            self._upload_avatar(row)
        elif chosen is act_refresh:
            self._refresh_avatar(row)
        elif chosen is act_reset:
            self._reset_avatar(row)
        elif chosen is act_new:
            self._refresh_thread_counts(target_name=row.name)
        elif chosen is act_browse:
            self._open_forum(row)
        elif chosen is act_hide:
            self._set_hidden(row, True)
        elif chosen is act_unhide:
            self._set_hidden(row, False)

    def _set_hidden(self, row, hidden: bool):
        """定向设置隐藏态: 持久化后重载列表(沉底仅排序规则, 不写排序缓存)。"""
        main.set_hidden(row.name, hidden)
        if hidden:
            self._hidden.add(row.name)
        else:
            self._hidden.discard(row.name)
        self._populate(self._forums, keep_scroll=True)

    def _toggle_show_hidden(self):
        """Alt+Q: 临时在主列表显示/收起已隐藏吧(仅内存开关, 不改变隐藏态本身)。"""
        self._show_hidden = not self._show_hidden
        self._populate(self._forums)

    def _show_desc_menu(self, row, pos):
        """简介区域右键: 重新获取简介(联网重取并覆盖用户自定义输入, 仅本吧)。"""
        if self._row_index(row) < 0:
            return
        menu = QMenu(self)
        act_refresh = menu.addAction(self.t("menu_refresh_desc"))
        # 仅有自定义描述时才出现「返回默认描述」
        act_reset = None
        if main.load_custom_desc(row.name):
            act_reset = menu.addAction(self.t("desc_reset"))
        chosen = menu.exec(pos)
        if chosen is None:
            return
        if chosen is act_refresh:
            self._refresh_desc(row)
        elif chosen is act_reset:
            self._reset_desc(row)

    def _sync_forum_entry(self, name, **fields):
        """按吧名同步回写内存清单对应 dict 条目; 与行控件回写保持一致。"""
        for f in self._forums:
            if isinstance(f, dict) and f.get("name") == name:
                f.update(fields)
                break

    def _set_row_check_silent(self, row, checked):
        """屏蔽信号切换勾选状态, 避免触发勾选变更回调形成递归。"""
        row.check.blockSignals(True)
        row.check.setChecked(checked)
        row.check.blockSignals(False)

    def _workers_busy(self, *workers):
        """任一给定后台 Worker 正在运行则返回 True。"""
        return any(w and w.isRunning() for w in workers)

    def _forum_url(self, name):
        """由吧名生成贴吧主页链接(名做 URL 编码)。"""
        return "https://tieba.baidu.com/f?kw=" + urllib.parse.quote(name)

    def _upload_avatar(self, row):
        """本地上传图片 / gif 作为该吧的自定义头像; 自定义头像豁免联网刷新。"""
        if self._workers_busy(self.sign_worker, self.fetch_worker, self.cloud_worker):
            self.lbl_status.setText(self.t("busy_sign_or_fetch"))
            self._append_log(self.t("busy_sign_or_fetch"), "warn")
            return
        src, _ = QFileDialog.getOpenFileName(
            self, self.t("avatar_upload"), "", self.t("avatar_file_filter"))
        if not src:
            return
        dst = main.set_custom_avatar(row.name, src)
        if not dst:
            self._append_log(self.t("avatar_upload_fail", row.name), "warn")
            return
        row.set_avatar(dst)
        self._sync_forum_entry(row.name, avatar=dst)
        self._append_log(self.t("avatar_upload_ok", row.name))

    def _reset_avatar(self, row):
        """清除本地自定义头像, 回到云端缓存头像(无缓存则占位图)。"""
        main.clear_custom_avatar(row.name)
        mp = main.load_avatar_meta()
        info = mp.get(row.name)
        path = ""
        if isinstance(info, dict):
            p = os.path.join(main.AVATAR_DIR, info.get("file", ""))
            if os.path.exists(p) and os.path.getsize(p) > 0:
                path = p
        row.set_avatar(path)
        self._sync_forum_entry(row.name, avatar=path)

    def _reset_desc(self, row):
        """清除自定义描述, 回到缓存默认描述。"""
        main.set_desc(row.name, "")
        row._refresh_desc()

    def _refresh_avatar(self, row):
        """从 GitHub 云端索引取头像直链下载(仅头像, 不含其他信息); 取不到仅记录失败。"""
        if self._workers_busy(self.sign_worker, self.fetch_worker, self.cloud_worker):
            self.lbl_status.setText(self.t("busy_sign_or_fetch"))
            self._append_log(self.t("busy_sign_or_fetch"), "warn")
            return
        url = main.cloud_avatar_url(row.name)
        path = None
        if url:
            res = main._fetch_cloud_avatar_file(row.name, url)
            if res:
                path, entry = res
                mp = main.load_avatar_meta()
                old = mp.get(row.name)
                old_file = old.get("file", "") if isinstance(old, dict) else ""
                if old_file and old_file != entry["file"]:
                    old_path = os.path.join(main.AVATAR_DIR, old_file)
                    try:
                        if os.path.exists(old_path):
                            os.remove(old_path)
                    except OSError:
                        pass
                mp[row.name] = entry
                main.save_avatar_meta(mp)
        if path:
            row.set_avatar(path)
            # 同步回写内存清单对应条目, 避免重载列表时沿用旧路径(旧文件已清理则掉回占位图)
            self._sync_forum_entry(row.name, avatar=path)
            self._append_log(self.t("avatar_refresh_ok", row.name))
        else:
            self._append_log(self.t("avatar_refresh_fail", row.name), "warn")

    def _refresh_desc(self, row):
        """联网重取本吧简介, 覆盖用户自定义输入; 成功无文字写哨兵, 失败保留旧值并提示。"""
        sess = self.sess
        if sess is None and self.cfg:
            try:
                sess = main.build_session(self.cfg)
            except Exception:
                sess = None
        if sess is None:
            self._append_log(self.t("desc_refresh_fail", row.name), "error")
            return
        try:
            desc, status = main.refetch_desc(sess, row.name)
        except Exception as e:
            self._append_log(self.t("desc_refresh_fail", row.name), "error")
            return
        if status == "failed":
            self._append_log(self.t("desc_refresh_fail", row.name), "warn")
            return
        # 回写行控件与内存列表; 翻译缓存的旧英文随重取作废, 留待下次本地化
        row.desc_zh = desc
        row.desc_en = ""
        self._sync_forum_entry(row.name, desc=desc, desc_en="")
        row._refresh_desc()
        if status == "empty":
            self._append_log(self.t("desc_refresh_empty", row.name), "warn")
        else:
            self._append_log(self.t("desc_refresh_ok", row.name))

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

    def _visible_row_range(self, margin: int = 0):
        """返回当前可视行索引区间(上下各外扩 margin 行), 供懒绘制圈定需要补绘的范围。"""
        total = self.lw.count()
        if total == 0:
            return 0, -1
        vp = self.lw.viewport()
        top = self.lw.indexAt(QPoint(0, 0))
        bottom = self.lw.indexAt(QPoint(0, max(0, vp.height() - 1)))
        lo = top.row() if top.isValid() else 0
        hi = bottom.row() if bottom.isValid() else total - 1
        lo = max(0, lo - margin)
        hi = min(total - 1, hi + margin)
        return lo, hi

    def _row_checked(self, row) -> bool:
        """逻辑判定该行是否选中: 存在全选覆盖时以覆盖态为准, 否则取控件实际状态。"""
        if self._select_all_override is not None:
            return self._select_all_override
        return row.check.isChecked()

    def _on_manual_toggle(self):
        self._select_all_override = None

    def _sync_visible_checks(self):
        if self._select_all_override is None:
            return
        target = self._select_all_override
        lo, hi = self._visible_row_range(0)
        for i in range(lo, hi + 1):
            row = self.lw.itemWidget(self.lw.item(i))
            if row and row.check.isChecked() != target:
                self._set_row_check_silent(row, target)

    def _set_all(self, checked):
        self._select_all_override = checked
        lo, hi = self._visible_row_range(0)
        for i in range(self.lw.count()):
            row = self.lw.itemWidget(self.lw.item(i))
            if not row:
                continue
            if lo <= i <= hi and row.check.isChecked() != checked:
                self._set_row_check_silent(row, checked)

    def _reorder_by_names(self, order_names):
        """按给定吧名顺序重排行(仅模型移动, 不拆控件, 不写盘)。"""
        name_to_item = {}
        for i in range(self.lw.count()):
            it = self.lw.item(i)
            name_to_item[it.data(Qt.UserRole)] = it
        model = self.lw.model()
        for new_pos, name in enumerate(order_names):
            item = name_to_item.get(name)
            if item is None:
                continue
            cur = self.lw.row(item)
            if cur == new_pos:
                continue
            dst = new_pos if new_pos < cur else new_pos + 1
            model.moveRow(QModelIndex(), cur, QModelIndex(), dst)

    def _exit_temp_view(self):
        """退出任一临时置顶视图, 还原进入前的原始顺序。"""
        if self._new_view and self._preserved_order:
            self._reorder_by_names(self._preserved_order)
        self._new_view = False

    def _on_view_new_threads(self):
        """临时把有新帖子的贴吧置顶(内存临时视图, 不写盘); 再次点击恢复原序。"""
        if self._new_view:
            self._exit_temp_view()
            return
        total = self.lw.count()
        if total == 0:
            return
        self._preserved_order = [self.lw.item(i).data(Qt.UserRole)
                                 for i in range(total)]
        new, rest = [], []
        for i in range(total):
            item = self.lw.item(i)
            row = self.lw.itemWidget(item)
            name = item.data(Qt.UserRole)
            delta = getattr(row, "thread_delta", None) if row else None
            (new if isinstance(delta, (int, float)) and delta > 0 else rest).append(name)
        if not new:
            self._append_log(self.t("thread_none"), "green")
            return
        self._reorder_by_names(new + rest)
        self._new_view = True

    def _checked_targets(self):
        out = []
        visible = set()
        for i in range(self.lw.count()):
            item = self.lw.item(i)
            row = self.lw.itemWidget(item)
            if row and self._row_checked(row):
                name = item.data(Qt.UserRole)
                out.append({
                    "name": name,
                    "exp": row.exp,
                    "level": row.level,
                    "title": row.title,
                })
                visible.add(name)
        # 隐藏吧不在主列表显示, 但仍正常参与签到: 从 _forums / 经验缓存兜底补入目标
        for f in self._forums:
            name = f.get("name") if isinstance(f, dict) else f
            if name in self._hidden and name not in visible:
                cached = main.get_cached_exp(name)
                out.append({
                    "name": name,
                    "exp": str(f.get("exp", "") if isinstance(f, dict) else "") or cached.get("exp", ""),
                    "level": str(f.get("level", "") if isinstance(f, dict) else "") or cached.get("level", ""),
                    "title": str(f.get("title", "") if isinstance(f, dict) else "") or cached.get("title", ""),
                })
        return out

    def _save_order(self):
        if self._new_view:
            return  # 临时置顶视图仅内存, 不写入用户自定排序
        order = []
        for i in range(self.lw.count()):
            name = self.lw.item(i).data(Qt.UserRole)
            if name not in self._hidden:  # 隐藏吧沉底仅排序规则, 不计入排序缓存
                order.append(name)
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

    def _name_color(self, name: str) -> str:
        """吧名配色: 今日已签到绿, 未签到橙。"""
        try:
            done = main.is_done_today(self.cache, name)
        except Exception:
            done = False
        return "#4caf50" if done else "#ffb74d"

    def _render_log_html(self, text: str, count_color: str = "#ffffff", link_names=None) -> str:
        """日志行 HTML: 正文白; 吧名按签到状态(已签绿/未签橙); 经验段整体白;
        Lv 等级与称号同等级色; 其余数字用 count_color。link_names 内的吧名输出为可点击链接。"""
        names = self._forum_names_sorted or []
        stash = []

        def keep(frag: str) -> str:
            stash.append(frag)
            return "\x00%s\x00" % chr(ord("a") + len(stash) - 1)

        # 1) 方括号整段视为吧名, 按签到状态上色
        def _bracket(m):
            c = self._name_color(m.group(1))
            return keep('<span style="color:%s">%s</span>'
                        % (c, self._escape_html(m.group(0))))
        s = re.sub(r"\[([^\[\]]+)\]", _bracket, text)

        # 2) 先把 Lv.X · 称号整段占位保护, 避免后续吧名替换误伤称号内同名字符
        def _lv(m):
            c = main.level_color(m.group(1))
            seg = self._escape_html(m.group(0))
            if c:
                return keep('<span style="color:%s">%s</span>' % (c, seg))
            return keep(seg)
        s = re.sub(r"Lv\.(\d+)(?:\s*·\s*[^·]+)?", _lv, s)

        # 3) 已知吧名(顿号分隔列表)按状态上色, 最长优先避免短名误伤
        link_names = link_names or set()
        for n in names:
            c = self._name_color(n)
            if n in link_names:
                url = self._forum_url(n)
                frag = keep(
                    '<a href="%s" title="%s" style="color:%s;text-decoration:underline">%s</a>'
                    % (url, self._escape_html(self.t("link_hint")), c, self._escape_html(n)))
            else:
                frag = keep('<span style="color:%s">%s</span>'
                            % (c, self._escape_html(n)))
            s = s.replace(n, frag)

        # 4) 经验进度 a/b 整体标白(含斜杠)
        def _exp(m):
            return keep('<span style="color:#ffffff">%s</span>'
                        % self._escape_html(m.group(0)))
        s = re.sub(r"\d+/\d+", _exp, s)

        # 5) 剩余单数字按 count_color, 其余转义
        def _plain(seg: str) -> str:
            parts, last = [], 0
            for m in re.finditer(r"\d+", seg):
                parts.append(self._escape_html(seg[last:m.start()]))
                parts.append('<span style="color:%s">%s</span>' % (count_color, m.group(0)))
                last = m.end()
            parts.append(self._escape_html(seg[last:]))
            return "".join(parts)

        html = _plain(s)
        for _ in range(3):  # 占位可能嵌套(吧名位于称号段内), 多轮回填直到无残留
            for i, frag in enumerate(stash):
                html = html.replace("\x00%s\x00" % chr(ord("a") + i), frag)
        return '<span style="color:#ffffff">%s</span>' % html

    def _append_log(self, text, level="normal", count_color="#ffffff", link_names=None):
        if text == SEP_LINE:
            level = "white"
        cursor = self.log_view.textCursor()
        cursor.movePosition(QTextCursor.End)
        if level == "error":
            fmt = QTextCharFormat()
            fmt.setForeground(QColor("#ff5252"))
            cursor.insertText(text + "\n", fmt)
        elif level == "white":
            fmt = QTextCharFormat()
            fmt.setForeground(QColor("#ffb74d"))
            cursor.insertText(text + "\n", fmt)
        elif level == "green":
            fmt = QTextCharFormat()
            fmt.setForeground(QColor("#4caf50"))
            cursor.insertText(text + "\n", fmt)
        else:
            # normal / warn 均走富文本: 正文白色, 吧名/等级/经验/数字分段上色
            # 单吧多行块一次插入: 逐行染色后用 <br> 拼接, 减少槽调用与 cursor/insertHtml 次数
            segs = text.split("\n")
            parts = [self._render_log_html(seg, count_color, link_names) for seg in segs]
            cursor.insertHtml("<br>".join(parts) + "<br>")
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()

    def _is_hidden_text(self, text: str, bracket: bool = True) -> bool:
        """文本是否涉及隐藏吧; bracket=True 按 [吧名] 标记匹配, 否则按子串匹配(状态栏进度)。"""
        if not self._hidden or not text:
            return False
        for n in self._hidden:
            if not n:
                continue
            if ("[%s]" % n) in text or (not bracket and n in text):
                return True
        return False

    def _on_sign_log(self, text):
        # 隐藏吧仍签到, 但其相关记录不写入日志
        if not self._is_hidden_text(text):
            self._append_log(text)

    def _on_sign_progress(self, p):
        if not self._is_hidden_text(p, bracket=False):
            self.lbl_status.setText(p)

    def _append_html(self, html: str):
        """直接插入已构造好的富文本(不再经过正则重绘)。"""
        cursor = self.log_view.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertHtml(html + "<br>")
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()

    def on_clear_cache(self):
        """清理确认框: 三按钮三等分 — 全部删除(左, 红)/确认(中)/取消(右)。
        确认: 标记待清理缓存并退出; 全部删除: 二次警告后清空全部本地数据并退出。"""
        if self.sign_worker and self.sign_worker.isRunning():
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(self.t("clear_title"))
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(self.style().standardIcon(
            QStyle.SP_MessageBoxWarning).pixmap(32, 32))
        text = QLabel(self.t("clear_body"))
        text.setWordWrap(True)
        head.addWidget(icon)
        head.addWidget(text, 1)
        lay.addLayout(head)

        warn = QLabel(self.t("clear_warn"))
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #ff6b6b;")
        lay.addWidget(warn)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_wipe = QPushButton(self.t("wipe"))
        btn_wipe.setObjectName("btn_wipe")
        btn_wipe.setStyleSheet(
            "#btn_wipe { color: #ff6b6b; border: 1px solid #ff6b6b;"
            " border-radius: 6px; padding: 6px 12px; }"
            "#btn_wipe:hover { background: #3a2226; }"
        )
        btn_yes = QPushButton(self.t("confirm"))
        btn_no = QPushButton(self.t("cancel"))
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
        box.setWindowTitle(self.t("wipe_title"))
        box.setText(self.t("wipe_body"))
        box.setIcon(QMessageBox.Warning)
        btn_yes = box.addButton(self.t("wipe_yes"), QMessageBox.DestructiveRole)
        btn_no = box.addButton(self.t("cancel"), QMessageBox.RejectRole)
        box.setDefaultButton(btn_no)
        btns = box.findChild(QDialogButtonBox)
        if btns is not None and btns.layout() is not None:
            btns.layout().setAlignment(Qt.AlignCenter)
        box.exec()
        if box.clickedButton() is btn_yes:
            main.mark_wipe_all()
            parent.close()
            QApplication.quit()

    def _show_help_dialog(self):
        """F1 / 帮助按钮主弹窗: 显示账户操作指引; 快捷键由独立子弹窗列出。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(self.t("help_title"))
        dlg.setModal(True)
        dlg.resize(560, 520)
        lay = QVBoxLayout(dlg)

        body = QTextBrowser(dlg)
        body.setReadOnly(True)
        body.setPlainText(self.t("help_body", main.MAX_ACCOUNTS))
        lay.addWidget(body, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        btn_sc = QPushButton(self.t("sc_help_title"))
        btn_ok = QPushButton(self.t("help_ok"))
        row.addWidget(btn_sc)
        row.addWidget(btn_ok)
        lay.addLayout(row)

        btn_sc.clicked.connect(lambda: self._show_shortcuts_popup(dlg))
        btn_ok.clicked.connect(dlg.accept)

        # 弹窗局部 F1: 关闭主弹窗, 不回落到主窗口快捷键
        sc = QShortcut(QKeySequence("F1"), dlg)
        sc.setContext(Qt.ApplicationShortcut)
        sc.activated.connect(dlg.close)
        dlg.exec()

    def _show_shortcuts_popup(self, parent):
        """快捷键子弹窗: 叠在帮助主弹窗上, 独立列出全部快捷键。"""
        dlg = QDialog(parent)
        dlg.setWindowTitle(self.t("sc_help_title"))
        dlg.setModal(True)
        lay = QVBoxLayout(dlg)
        text = QLabel(self.t("sc_help_body"), dlg)
        text.setWordWrap(True)
        lay.addWidget(text)
        row = QHBoxLayout()
        row.addStretch(1)
        btn_ok = QPushButton(self.t("help_ok"))
        row.addWidget(btn_ok)
        lay.addLayout(row)
        btn_ok.clicked.connect(dlg.accept)
        dlg.exec()

    def _toggle_auto_sign_by_key(self):
        """F5: 翻转自动签到开关; 复用按钮 toggled 信号走统一切换逻辑。"""
        self.btn_auto.toggle()

    def _verify_credentials(self, bduss: str, stoken: str, cookies: dict = None):
        """校验凭据登录态; 返回 (ok, 提示)。"""
        if not bduss:
            return False, self.t("verify_empty")
        try:
            sess = main.build_session({"BDUSS": bduss, "STOKEN": stoken, "cookies": cookies or {}})
            resp = sess.get(main.TBS_URL, timeout=10)
            data = resp.json()
            if int(data.get("is_login", 0)) != 1:
                return False, self.t("verify_expired")
            if not str(data.get("tbs", "") or "").strip():
                return False, self.t("verify_no_tbs")
            return True, self.t("verify_ok")
        except Exception as e:
            return False, self.t("verify_err", e)

    def _add_account_dialog(self, prefill_label: str = ""):
        """录入账户凭据; 校验通过返回 (bduss, stoken, label, cookies), 否则 None。

        prefill_label: 重新导入时带回的原备注名。
        """
        dlg = QDialog(self)
        dlg.setWindowTitle(self.t("import_title"))
        form = QFormLayout(dlg)
        ed_label = QLineEdit(); ed_label.setPlaceholderText(self.t("label_ph"))
        if prefill_label:
            ed_label.setText(prefill_label)
        ed_bduss = QLineEdit(); ed_bduss.setPlaceholderText(self.t("bduss_ph"))
        ed_stoken = QLineEdit(); ed_stoken.setPlaceholderText(self.t("stoken_ph"))
        form.addRow(self.t("label_row"), ed_label)
        form.addRow("BDUSS", ed_bduss)
        form.addRow("STOKEN", ed_stoken)

        btn_import = QPushButton(self.t("import_btn"))
        form.addRow("", btn_import)

        captured_cookies = {}

        def _open_import():
            nonlocal captured_cookies
            try:
                dlg_web = LoginImportDialog(dlg, lang=self.lang)
            except Exception as e:
                self._show_message(self.t("tip"), self.t("import_unavailable", e), QMessageBox.Warning)
                return

            def _on_captured(bd, st, ck):
                nonlocal captured_cookies
                ed_bduss.setText(bd)
                ed_stoken.setText(st)
                captured_cookies = ck

            dlg_web.captured.connect(_on_captured)
            dlg_web.exec()
        btn_import.clicked.connect(_open_import)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText(self.t("ok_overwrite") if prefill_label else self.t("ok_add"))
        btns.button(QDialogButtonBox.Cancel).setText(self.t("cancel"))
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
            self._show_message(self.t("tip"), msg, QMessageBox.Warning)
            return None
        return bduss, stoken, label, captured_cookies

    def _apply_account(self):
        """按当前配置重建会话/缓存状态, 清界面后离线快照 + 后台刷新。"""
        self.cfg = main.load_config()
        self.sess = None
        self.tbs = None
        self.cache = main.load_cache()
        self._forums_loaded = False  # 离线快照填充前先置未就绪, 待联网刷新完成再置 True
        self._hidden = set(main.load_hidden().keys())
        self._show_hidden = False
        self._has_success = False
        self._quit_clicks = 0
        self._apply_quit_style()
        self.lw.clear()
        self._append_log(SEP_LINE, "white")
        self._load_snapshot_then_refresh()
        self._append_log(self.t("log_switched", self.cfg.get("account_label", "")))

    def on_manage_account(self):
        """管理账户: 添加新账户、删除账户, 上限 MAX_ACCOUNTS。"""
        if (self.sign_worker and self.sign_worker.isRunning()) or \
                (self.fetch_worker and self.fetch_worker.isRunning()):
            self.lbl_status.setText(self.t("busy_sign_or_fetch"))
            self._append_log(self.t("busy_sign_or_fetch"), "warn")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(self.t("manage_title"))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(self.t("manage_hint", main.MAX_ACCOUNTS)))

        tree = QTreeWidget()
        tree.setColumnCount(2)
        tree.setHeaderLabels([self.t("col_index"), self.t("col_name")])
        tree.setRootIsDecorated(False)
        tree.setUniformRowHeights(True)
        tree.setEditTriggers(QTreeWidget.NoEditTriggers)
        tree.header().setStretchLastSection(True)
        tree.setColumnWidth(0, 90)
        tree.setContextMenuPolicy(Qt.CustomContextMenu)
        lay.addWidget(tree, 1)

        rowbtns = QHBoxLayout()
        btn_add = QPushButton(self.t("add"))
        btn_reimport = QPushButton(self.t("reimport"))
        btn_del = QPushButton(self.t("del"))
        rowbtns.addStretch(1)
        rowbtns.addWidget(btn_add)
        rowbtns.addWidget(btn_reimport)
        rowbtns.addWidget(btn_del)
        rowbtns.addStretch(1)
        lay.addLayout(rowbtns)

        rowmove = QHBoxLayout()
        btn_up = QPushButton(self.t("menu_up"))
        btn_down = QPushButton(self.t("menu_down"))
        btn_close = QPushButton(self.t("close"))
        rowmove.addStretch(1)
        rowmove.addWidget(btn_up)
        rowmove.addWidget(btn_down)
        rowmove.addWidget(btn_close)
        rowmove.addStretch(1)
        lay.addLayout(rowmove)

        def _display_name(a):
            # 与切换账户下拉一致: 名称（6位标识码）
            return "%s（%s）" % (a.get("label") or self.t("unnamed"), a.get("id", "")[:6])

        def _reload():
            accounts, current, _ = main.load_accounts()
            tree.clear()
            for idx, a in enumerate(accounts):
                item = QTreeWidgetItem()
                item.setText(0, self.t("account_n", idx + 1))
                name = _display_name(a)
                if a.get("id") == current:
                    name += self.t("cur_mark")
                item.setText(1, name)
                item.setData(1, Qt.UserRole, a.get("id"))
                tree.addTopLevelItem(item)
            btn_add.setEnabled(len(accounts) < main.MAX_ACCOUNTS)
            _sync_move_btns()

        def _selected_aid():
            item = tree.currentItem()
            return item.data(1, Qt.UserRole) if item else None

        def _sync_move_btns():
            item = tree.currentItem()
            count = tree.topLevelItemCount()
            idx = tree.indexOfTopLevelItem(item) if item else -1
            btn_up.setEnabled(item is not None and idx > 0)
            btn_down.setEnabled(item is not None and idx < count - 1)

        def _move_selected(mode: str):
            aid = _selected_aid()
            if not aid:
                return
            main.move_account(aid, mode)
            _reload()
            for i in range(tree.topLevelItemCount()):
                it = tree.topLevelItem(i)
                if it.data(1, Qt.UserRole) == aid:
                    tree.setCurrentItem(it)
                    break

        def _on_tree_menu(pos):
            if tree.columnAt(pos.x()) != 0:
                return
            item = tree.itemAt(pos)
            if item is None:
                return
            tree.setCurrentItem(item)
            idx = tree.indexOfTopLevelItem(item)
            count = tree.topLevelItemCount()
            menu = QMenu(tree)
            act_top = menu.addAction(self.t("menu_top"))
            act_up = menu.addAction(self.t("menu_up"))
            act_down = menu.addAction(self.t("menu_down"))
            act_bottom = menu.addAction(self.t("menu_bottom"))
            act_top.setEnabled(idx > 0)
            act_up.setEnabled(idx > 0)
            act_down.setEnabled(idx < count - 1)
            act_bottom.setEnabled(idx < count - 1)
            chosen = menu.exec(tree.viewport().mapToGlobal(pos))
            if chosen is act_top:
                _move_selected("top")
            elif chosen is act_up:
                _move_selected("up")
            elif chosen is act_down:
                _move_selected("down")
            elif chosen is act_bottom:
                _move_selected("bottom")

        tree.currentItemChanged.connect(lambda *_: _sync_move_btns())
        tree.customContextMenuRequested.connect(_on_tree_menu)
        btn_up.clicked.connect(lambda: _move_selected("up"))
        btn_down.clicked.connect(lambda: _move_selected("down"))

        def _begin_rename(item, _col):
            aid = item.data(1, Qt.UserRole)
            accounts, _, _ = main.load_accounts()
            acc = next((a for a in accounts if a.get("id") == aid), None)
            if acc is None:
                return
            edit = _RenameEdit(acc.get("label", ""))
            edit.setPlaceholderText(self.t("placeholder_custom"))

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
                self._show_message(self.t("tip"), self.t("max_acc", main.MAX_ACCOUNTS),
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
                self._show_message(self.t("tip"), self.t("select_reimport"), QMessageBox.Warning)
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
            ok, _, code, arg = main.reimport_account(aid, bduss, stoken, label, cookies)
            if not ok:
                msg = self.t(code, arg) if arg else self.t(code)
                self._show_message(self.t("tip"), msg, QMessageBox.Warning)
                return
            _reload()
            if aid == current:
                self._apply_account()
            self._show_message(self.t("tip"), self.t("reimport_ok"), QMessageBox.Information)

        def _del():
            item = tree.currentItem()
            if not item:
                self._show_message(self.t("tip"), self.t("select_del"), QMessageBox.Warning)
                return
            aid = item.data(1, Qt.UserRole)
            accounts, current, _ = main.load_accounts()
            if len(accounts) <= 1:
                self._show_message(self.t("tip"), self.t("keep_one"), QMessageBox.Warning)
                return
            acc = next((a for a in accounts if a.get("id") == aid), None)
            name = (acc.get("label") or self.t("unnamed")) if acc else self.t("unnamed")
            box = QMessageBox(self)
            box.setWindowTitle(self.t("del_title"))
            box.setText(self.t("del_body", name))
            box.setIcon(QMessageBox.Warning)
            btn_yes = box.addButton(self.t("del_yes"), QMessageBox.DestructiveRole)
            btn_no = box.addButton(self.t("cancel"), QMessageBox.RejectRole)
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
        btn_close.clicked.connect(dlg.accept)
        _reload()
        dlg.exec()

    def on_switch_account(self):
        if (self.sign_worker and self.sign_worker.isRunning()) or \
                (self.fetch_worker and self.fetch_worker.isRunning()):
            self.lbl_status.setText(self.t("busy_sign_or_fetch"))
            self._append_log(self.t("busy_sign_or_fetch"), "warn")
            return

        accounts, current, _ = main.load_accounts()
        dlg = QDialog(self)
        dlg.setWindowTitle(self.t("switch_title"))
        lay = QVBoxLayout(dlg)
        combo = QComboBox()
        for a in accounts:
            combo.addItem("%s（%s）" % (a.get("label") or self.t("unnamed"), a.get("id", "")[:6]), a.get("id"))
        for i in range(combo.count()):
            if combo.itemData(i) == current:
                combo.setCurrentIndex(i)
                break
        lay.addWidget(QLabel(self.t("switch_prompt")))
        lay.addWidget(combo)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText(self.t("switch_ok"))
        btns.button(QDialogButtonBox.Cancel).setText(self.t("cancel"))
        lay.addWidget(btns)

        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        if dlg.exec() != QDialog.Accepted:
            return

        aid = combo.currentData()
        if not aid:
            self._show_message(self.t("tip"), self.t("no_account"), QMessageBox.Warning)
            return
        accounts, _, _ = main.load_accounts()
        acc = next((a for a in accounts if a.get("id") == aid), None)
        if acc is None:
            return
        self._switch_to_account(acc)

    def _switch_to_account(self, acc: dict) -> bool:
        """校验并切换到指定账户; 成功后重载界面, 开启自动签到则按惯例补签一次。"""
        aid = acc.get("id")
        accounts, _, _ = main.load_accounts()
        ok, msg = self._verify_credentials(
            acc.get("BDUSS", ""), acc.get("STOKEN", ""), acc.get("cookies"))
        if not ok:
            self._show_message(self.t("tip"), msg, QMessageBox.Warning)
            return False
        main.save_accounts(accounts, aid)
        self._auto_attempted.clear()
        self._apply_account()
        # 开启自动签到时, 切换账户并待列表获取完成后自动签到一次
        if main.get_auto_sign():
            QTimer.singleShot(1000, self._maybe_auto_sign)
        return True

    def _cycle_account(self, delta: int):
        """箭头快速切换: 按账户列表顺序循环切到上/下一个账户。"""
        if (self.sign_worker and self.sign_worker.isRunning()) or \
                (self.fetch_worker and self.fetch_worker.isRunning()):
            self.lbl_status.setText(self.t("busy_sign_or_fetch"))
            self._append_log(self.t("busy_sign_or_fetch"), "warn")
            return
        accounts, current, _ = main.load_accounts()
        if len(accounts) <= 1:
            return
        idx = next((i for i, a in enumerate(accounts) if a.get("id") == current), -1)
        if idx < 0:
            return
        nxt = accounts[(idx + delta) % len(accounts)]
        self._switch_to_account(nxt)

    def _apply_quit_style(self):
        """退出按钮样式: 未完成签到为浅色(三击退出), 有成功签到后为白色(单击退出)。"""
        self.btn_quit.setText(self.t("quit"))
        self.btn_quit.setStyleSheet(
            "color: #f0f0f0;" if self._has_success else "color: #7d828c;")

    def on_cloud_fill(self):
        """手动触发: 从仓库云端索引补缺本地缺失的描述/头像; 默认离线, 仅此按钮发起云端请求。"""
        if self.cloud_worker and self.cloud_worker.isRunning():
            return
        if self.fetch_worker and self.fetch_worker.isRunning():
            self.lbl_status.setText(self.t("refresh_busy"))
            return
        if not self._forums:
            self._append_log(self.t("cloud_empty_list"), "warn")
            self._show_message(self.t("tip"), self.t("cloud_empty_list"), QMessageBox.Warning)
            return
        self.btn_cloud.setEnabled(False)
        self.lbl_status.setText(self.t("cloud_checking"))
        self._append_log(SEP_LINE, "white")
        self._append_log(self.t("cloud_checking"))
        # 浅拷贝列表字典供后台补缺; 不传入含凭据的登录会话
        forums = [dict(f) for f in self._forums if isinstance(f, dict)]
        self.cloud_worker = CloudMetaWorker(forums, lang=self.lang)
        self.cloud_worker.done.connect(self._on_cloud_done)
        self.cloud_worker.failed.connect(self._on_cloud_failed)
        self.cloud_worker.start()

    def _on_cloud_done(self, payload):
        self.btn_cloud.setEnabled(True)
        self.lbl_status.setText(self.t("status_ready"))
        forums = payload.get("forums", [])
        stats = payload.get("stats", {})
        self._forums = forums
        self._populate(forums)
        n_desc = len(stats.get("desc", []))
        n_avatar = len(stats.get("avatar", []))
        if n_desc or n_avatar:
            self._append_log(self.t("cloud_done", n_desc, n_avatar), "green")
            if n_desc:
                self._append_log(self.t("cloud_desc_list",
                                        self.t("join_sep").join(stats["desc"])))
            if n_avatar:
                self._append_log(self.t("cloud_avatar_list",
                                        self.t("join_sep").join(stats["avatar"])))
        else:
            self._append_log(self.t("cloud_none"), "warn")
            missing = []
            for f in forums:
                if not isinstance(f, dict):
                    continue
                name = f.get("name")
                if not name:
                    continue
                no_avatar = not str(f.get("avatar", "")).strip()
                if no_avatar:
                    missing.append(name)
            if missing:
                self._append_log(self.t("cloud_none_list",
                                        self.t("join_sep").join(missing)))

    def _on_cloud_failed(self, msg):
        self.btn_cloud.setEnabled(True)
        self.lbl_status.setText(self.t("status_ready"))
        detail = msg or self.t("cloud_network")
        self._append_log(self.t("cloud_error", detail), "error")
        self._show_message(self.t("tip"), detail, QMessageBox.Warning)

    def on_check_update(self, auto=False):
        """后台检索 GitHub 最新 Release 并与本地版本对比。
        auto=True 为每日首次启动的静默检查: 仅发现新版本时弹窗, 已是最新/失败不打扰。"""
        if self.update_worker and self.update_worker.isRunning():
            return
        self._update_auto = auto
        if not auto:
            self.btn_update.setEnabled(False)
            self.lbl_status.setText(self.t("update_checking"))
        self.update_worker = UpdateWorker(lang=self.lang)
        self.update_worker.result.connect(self._on_update_result)
        self.update_worker.finished.connect(self._on_update_finished)
        self.update_worker.start()

    def _on_update_finished(self):
        if not getattr(self, "_update_auto", False):
            self.btn_update.setEnabled(True)

    def _on_update_result(self, res):
        status = res.get("status")
        auto = getattr(self, "_update_auto", False)
        if status == "latest":
            self._set_status_tail(self.t("status_ready"), "update_latest")
            if not auto:
                self._show_update_latest(res.get("version", APP_VERSION))
        elif status == "new":
            self._set_status_tail(self.t("status_ready"), "update_new")
            self._show_update_new(res.get("version", ""), res.get("url", ""))
        else:
            self._set_status_tail(self.t("status_ready"), "idle")
            if not auto:
                detail = res.get("detail", "")
                msg = self.t("update_error", detail) if detail else self.t("update_network")
                self._show_message(self.t("tip"), msg, QMessageBox.Warning)

    def _show_update_new(self, version, url):
        box = QMessageBox(self)
        box.setWindowTitle(self.t("tip"))
        box.setText(self.t("update_new", version, APP_VERSION))
        box.setIcon(QMessageBox.Information)
        btn_dl = box.addButton(self.t("update_download"), QMessageBox.AcceptRole)
        btn_page = box.addButton(self.t("update_open_page"), QMessageBox.ActionRole)
        box.addButton(self.t("update_later"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is btn_dl:
            self._start_update_download(version)
        elif box.clickedButton() is btn_page and url:
            QDesktopServices.openUrl(QUrl(url))

    def _start_update_download(self, version):
        if self.update_dl_worker and self.update_dl_worker.isRunning():
            return
        self.btn_update.setEnabled(False)
        self.lbl_status.setText(self.t("update_extracting"))
        self.update_dl_worker = UpdateDownloadWorker(version, lang=self.lang)
        self.update_dl_worker.progress.connect(self._on_update_dl_progress)
        self.update_dl_worker.done.connect(self._on_update_dl_done)
        self.update_dl_worker.failed.connect(self._on_update_dl_failed)
        self.update_dl_worker.start()

    def _on_update_dl_progress(self, down, total):
        if total > 0:
            self.lbl_status.setText(self.t("update_downloading", f"{down:.1f}", f"{total:.1f}"))
        else:
            self.lbl_status.setText(self.t("update_downloading", f"{down:.1f}", "?"))

    def _on_update_dl_done(self, pkg_root):
        try:
            bat_path = self._stage_update_bat(pkg_root)
        except Exception as e:
            self._on_update_dl_failed(str(e))
            return
        self.btn_update.setEnabled(True)
        box = QMessageBox(self)
        box.setWindowTitle(self.t("tip"))
        box.setText(self.t("update_ready"))
        box.setIcon(QMessageBox.Information)
        box.addButton(self.t("msg_ok"), QMessageBox.AcceptRole)
        box.exec()
        self._launch_updater(bat_path)
        QApplication.quit()

    def _on_update_dl_failed(self, detail):
        self.btn_update.setEnabled(True)
        self.lbl_status.setText(self.t("status_ready"))
        box = QMessageBox(self)
        box.setWindowTitle(self.t("tip"))
        box.setText(self.t("update_fail", detail))
        box.setIcon(QMessageBox.Warning)
        btn_page = box.addButton(self.t("update_open_page"), QMessageBox.AcceptRole)
        box.addButton(self.t("msg_ok"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is btn_page:
            QDesktopServices.openUrl(QUrl(REPO_URL + "/releases/latest"))

    def _stage_update_bat(self, pkg_root):
        appdir = os.path.dirname(sys.executable)
        bat_dir = os.path.join(tempfile.gettempdir(), "TiebaSign-update", "bat")
        os.makedirs(bat_dir, exist_ok=True)
        bat_path = os.path.join(bat_dir, "update.bat")
        lines = [
            "@echo off",
            "chcp 65001 >nul",
            "setlocal",
            f'set "APPDIR={appdir}"',
            f'set "NEWDIR={pkg_root}"',
            ":wait",
            'tasklist /FI "IMAGENAME eq TiebaSign.exe" | find /I "TiebaSign.exe" >nul',
            "if not errorlevel 1 (",
            "  timeout /t 1 /nobreak >nul",
            "  goto wait",
            ")",
            # 主程序顶层 exe 单独复制; _internal 用镜像清理旧版残留文件。
            # /MIR 仅限 _internal 子目录, 账户/头像/日志/配置在 APPDIR 根, 不受影响。
            'robocopy "%NEWDIR%" "%APPDIR%" TiebaSign.exe /NFL /NDL /NJH /NJS /NP >nul',
            'if exist "%NEWDIR%\\_internal" (',
            '  robocopy "%NEWDIR%\\_internal" "%APPDIR%\\_internal" /MIR /NFL /NDL /NJH /NJS /NP >nul',
            ")",
            'start "" "%APPDIR%\\TiebaSign.exe"',
            # 重启后清理本次更新的临时解压目录
            'rd /s /q "%NEWDIR%"',
            "endlocal",
        ]
        with open(bat_path, "w", encoding="utf-8") as f:
            f.write("\r\n".join(lines))
        return bat_path

    def _launch_updater(self, bat_path):
        try:
            subprocess.Popen(
                ["cmd", "/c", bat_path],
                cwd=os.path.dirname(sys.executable),
                close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            os.startfile(bat_path)

    def _show_update_latest(self, version):
        box = QMessageBox(self)
        box.setWindowTitle(self.t("tip"))
        box.setText(self.t("update_latest", version))
        box.setIcon(QMessageBox.Information)
        btn_repo = box.addButton(self.t("update_repo"), QMessageBox.AcceptRole)
        box.addButton(self.t("msg_ok"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is btn_repo:
            QDesktopServices.openUrl(QUrl(REPO_URL))

    def on_quit(self):
        """退出: 有成功签到单击退出; 否则需三击确认。"""
        if self._has_success:
            QApplication.quit()
            return
        self._quit_clicks += 1
        left = 3 - self._quit_clicks
        if left > 0:
            self.btn_quit.setText(self.t("quit_confirm", left))
            self.lbl_status.setText(self.t("status_click_exit", left))
            self._append_log(self.t("log_exit_clicks", left))
        else:
            QApplication.quit()

    def _shutdown_workers(self):
        """退出前等待仍在运行的后台 Worker 收尾, 避免线程未结束即析构报警告。

        支持 stop()/request_stop() 的 Worker 先请求停止; 再以 3 秒超时 join, 超时不再阻塞退出。
        """
        workers = (self.sign_worker, self.fetch_worker, self.update_worker,
                   self.update_dl_worker, self.cloud_worker, self.thread_worker,
                   self.review_worker)
        for w in workers:
            if w and w.isRunning():
                stop = getattr(w, "stop", None) or getattr(w, "request_stop", None)
                if callable(stop):
                    try:
                        stop()
                    except Exception:
                        pass
                w.wait(3000)

    def _show_message(self, title, text, icon=QMessageBox.Information):
        """单按钮提示框, 确认按钮水平居中。"""
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(icon)
        box.addButton(self.t("msg_ok"), QMessageBox.AcceptRole)
        btns = box.findChild(QDialogButtonBox)
        if btns is not None and btns.layout() is not None:
            btns.layout().setAlignment(Qt.AlignCenter)
        box.exec()

    def _load_snapshot_then_refresh(self):
        """启动先用本地快照离线填充界面, 再后台联网刷新更新。"""
        snapshot = main.load_list_snapshot()
        if snapshot:
            self._forums = snapshot
            self._populate(snapshot)
            self.lbl_status.setText(self.t("log_snapshot", len(snapshot)))
            self._append_log(self.t("log_snapshot2", len(snapshot)), count_color="#ffb74d")
        self.on_refresh()

    # ---------- 刷新列表 ----------
    def on_refresh(self):
        if self.fetch_worker and self.fetch_worker.isRunning():
            self._cancel_fetch()
            return
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText(self.t("cancel_btn"))
        self._apply_refresh_style(True)
        self.lbl_status.setText(self.t("fetching_list"))
        self._append_log(SEP_LINE, "white")
        self._append_log(self.t("log_refresh_start"))
        self._append_log(self.t("log_slow"), "warn")
        self.fetch_worker = FetchWorker(lang=self.lang)
        self.fetch_worker.forums_ready.connect(self._on_forums)
        self.fetch_worker.failed.connect(self._on_fetch_failed)
        self.fetch_worker.cancelled.connect(self._on_fetch_cancelled)
        self.fetch_worker.start()

    def _apply_refresh_style(self, cancel=False):
        color = "#ff6b6b" if cancel else "#e6e9ef"
        self.btn_refresh.setStyleSheet(
            "#btn_refresh { border: 2px solid #3b82f6; border-radius: 6px;"
            " background: #262a33; color:%s;"
            " font-size: 13pt; font-weight: bold; }"
            "#btn_refresh:disabled { border: 2px solid #3b82f6; color: #9aa0ab; }" % color)

    def _cancel_fetch(self):
        """获取中再次点击按钮: 请求后台停止, 按钮切到取消中态, 待 worker 收尾。"""
        if self.fetch_worker and self.fetch_worker.isRunning():
            self.fetch_worker.request_stop()
            self.btn_refresh.setEnabled(False)
            self.btn_refresh.setText(self.t("cancelling"))
            self._apply_refresh_style(False)

    def _reset_refresh_button(self):
        """恢复刷新按钮默认文案/可用态/基础样式。"""
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText(self.t("refresh_btn"))
        self._apply_refresh_style(False)

    def _on_fetch_cancelled(self):
        """后台已取消: 恢复按钮, 提示已取消, 不刷新列表; 待机句收尾。"""
        self._reset_refresh_button()
        self._forums_loaded = False
        self._set_status_tail(self.t("fetch_cancelled"), "idle")
        self._append_log(self.t("fetch_cancelled"), "warn")

    def _on_forums(self, payload):
        self._reset_refresh_button()
        if not isinstance(payload, dict):
            self.lbl_status.setText(self.t("fetch_failed_status"))
            self._append_log(self.t("log_format_err"), "error")
            return
        forums = payload.get("forums", [])
        self._forums = forums
        self._forums_loaded = True
        missing_info = payload.get("missing_info", [])
        # 仅刷新元信息展示; 不算帖数差额、不打新帖日志(新帖运算由「查看新帖子」独立链路完成)
        self._populate(forums)
        self.lbl_status.setText(self.t("log_fetched", len(forums)))
        self._append_log(self.t("log_fetched2", len(forums)), count_color="#ffb74d")
        if missing_info:
            self._append_log(self.t("log_missing_info", self.t("join_sep").join(missing_info)), "warn")
        self._maybe_startup_review()

    def _maybe_startup_review(self):
        """启动清单就绪后: 本地全签完则联网复核其他账户(D 链路); 否则待命(A 打趣语)。仅触发一次。"""
        if self._startup_review_done:
            return
        self._startup_review_done = True
        if main.get_auto_sign():
            return  # 自动签到开启, 交自动流程处理
        accounts, current, _ = main.load_accounts()
        if not main.account_cache_today(current) or self._next_pending_account() is not None:
            self._set_status_tail(self.t("status_ready"), "idle")
            return
        self._start_cross_account_review("", startup=True)

    def _set_thread_btn_busy(self, busy: bool):
        """新帖运算进行中按钮切「取消操作」, 结束/取消/失败后恢复原名。"""
        self.btn_new_threads.setText(
            self.t("thread_cancel_op") if busy else self.t("menu_new_threads"))

    def _refresh_thread_counts(self, target_name=None):
        """后台拉取帖数并刷新新帖差额; 运行中再点则请求取消; 列表刷新中不重复派发。

        target_name 非空: 仅对该单吧做新帖运算(头像右键菜单); None: 全量吧(底部按钮)。
        """
        if self.thread_worker and self.thread_worker.isRunning():
            self.thread_worker.request_stop()
            return
        if self.fetch_worker and self.fetch_worker.isRunning():
            return
        if not self._forums:
            return
        if target_name:
            if target_name in self._hidden:
                return  # 隐藏吧不参与新帖运算
            target = next((f for f in self._forums
                           if isinstance(f, dict) and f.get("name") == target_name), None)
            if target is None:
                return
            targets = [target]
            self._thread_target = target_name
        else:
            targets = [f for f in self._forums
                       if not (isinstance(f, dict) and f.get("name") in self._hidden)]
            self._thread_target = None
        if not targets:
            return  # 其余吧均已隐藏, 无可参与新帖运算的吧
        sess = self.sess
        if sess is None and self.cfg:
            try:
                sess = main.build_session(self.cfg)
            except Exception:
                sess = None
        if sess is None:
            return
        self.thread_worker = ThreadCountWorker(targets, sess, lang=self.lang)
        self.thread_worker.done.connect(self._on_thread_counts_done)
        self.thread_worker.failed.connect(self._on_thread_counts_failed)
        self.thread_worker.cancelled.connect(self._on_thread_counts_cancelled)
        self._set_thread_btn_busy(True)
        self._append_log(SEP_LINE, "white")
        self._append_log(
            self.t("thread_fetching_one", target_name) if target_name else self.t("thread_fetching"),
            "white")
        self.thread_worker.start()

    def _on_thread_counts_cancelled(self):
        """新帖获取已取消: 提示并放弃本次差额刷新; 恢复按钮原名; 待机句收尾。"""
        self._set_thread_btn_busy(False)
        self._thread_target = None
        self._set_status_tail(self.t("threads_cancelled"), "idle")
        self._append_log(self.t("threads_cancelled"), "warn")

    def _on_thread_counts_failed(self, msg):
        """新帖运算异常: 恢复按钮原名并记录错误, 不刷新差额。"""
        self._set_thread_btn_busy(False)
        self._thread_target = None
        self._append_log(msg, "error")

    def _on_thread_counts_done(self, forums):
        deltas = main.update_thread_counts(forums)
        for f in forums:
            if isinstance(f, dict):
                f["thread_delta"] = deltas.get(f.get("name"))
        single = bool(self._thread_target)
        if not single:
            self._populate(forums)
        # 分隔线与"获取中"提示已在派发线程时输出, 此处直接出结果
        new_threads = []
        link_names = set()
        for f in forums:
            if isinstance(f, dict):
                d = f.get("thread_delta")
                if isinstance(d, (int, float)) and d > 0:
                    new_threads.append("%s +%d" % (f.get("name"), d))
                    link_names.add(f.get("name"))
        if single:
            # 单吧: 就地更新该行角标/提示, 不重绘整表
            name = self._thread_target
            row = self._find_row(name)
            if row is not None:
                f = next((x for x in forums if isinstance(x, dict) and x.get("name") == name), None)
                row.update_threads(f.get("threads", ""), f.get("thread_delta"))
        if new_threads:
            self._append_log(self.t("log_new_threads",
                                    self.t("join_sep").join(new_threads)),
                             count_color="#ffb74d", link_names=link_names)
        else:
            self._append_log(self.t("thread_none"), "green")
        self._set_thread_btn_busy(False)
        self._thread_target = None
        # 单吧/全量新帖运算均按结果出反应句: 有新帖 / 无新帖各两条
        self._set_status_tail("", "has_new" if new_threads else "no_new")

    def _on_fetch_failed(self, msg):
        self._reset_refresh_button()
        self._forums_loaded = False
        self.lbl_status.setText(self.t("fetch_failed_status"))
        self._append_log(self.t("log_fetch_failed", msg), "error")
        self._show_message(self.t("tip"), msg, QMessageBox.Warning)

    # ---------- 自动签到 ----------
    def _refresh_auto_btn_text(self):
        self.btn_auto.setText(self.t("auto_on" if self.btn_auto.isChecked() else "auto_off"))

    def _scheme_level_index(self, scheme: str, n: int) -> int:
        cur = "C" if str(scheme).upper() == "C" else "B"
        for i, lv in enumerate(main.SCHEME_LEVELS):
            if lv["scheme"] == cur and (lv["scheme"] == "B" or lv["concurrency"] == n):
                return i
        return 0

    def _select_scheme_level(self):
        scheme, n = main.get_scheme_cfg()
        idx = self._scheme_level_index(scheme, n)
        self.cb_scheme.blockSignals(True)
        self.cb_scheme.setCurrentIndex(idx)
        self.cb_scheme.blockSignals(False)

    def on_scheme_changed(self, index: int):
        lv = main.SCHEME_LEVELS[index]
        main.set_scheme_cfg(lv["scheme"], lv["concurrency"])
        self._append_log(self.t("log_scheme") % self.cb_scheme.currentText())

    def on_toggle_auto_sign(self, checked):
        main.set_auto_sign(checked)
        self._refresh_auto_btn_text()
        if checked:
            self._append_log(self.t("log_auto_on"))
            # 重新打开开关: 待列表/会话就绪后补一次自动签到(内部会判断 worker 与列表状态)
            QTimer.singleShot(1000, self._maybe_auto_sign)
        else:
            self._append_log(self.t("log_auto_off"))

    def _maybe_auto_sign(self):
        """启动后按开关自动触发一次签到; 列表仍在刷新或未联网就绪则稍后重试。"""
        if not main.get_auto_sign():
            return
        if self.sign_worker and self.sign_worker.isRunning():
            return
        if self.fetch_worker and self.fetch_worker.isRunning():
            QTimer.singleShot(1500, self._maybe_auto_sign)
            return
        if not self._forums_loaded:
            # 清单尚未联网就绪(仍是离线快照/上次刷新失败或被取消): 先重新拉取,
            # 就绪后再续签, 避免用陈旧清单判重而漏掉新关注的吧。
            if not self._forums:
                QTimer.singleShot(1500, self._maybe_auto_sign)
                return
            self.on_refresh()
            QTimer.singleShot(1500, self._maybe_auto_sign)
            return
        if self.lw.count() == 0:
            return
        self._auto_run = True
        self.on_start()

    def _next_pending_account(self):
        """按账户顺序返回下一个今日尚未签到的账户 dict; 没有则返回 None。"""
        accounts, current, _ = main.load_accounts()
        for a in accounts:
            aid = a.get("id")
            if not aid or aid == current or aid in self._auto_attempted:
                continue
            if not main.account_cache_today(aid):
                return a
        return None

    def _auto_switch_and_sign(self, aid):
        """自动轮签: 切换到指定账户, 校验通过后重载并触发一次自动签到。"""
        accounts, _, _ = main.load_accounts()
        acc = next((a for a in accounts if a.get("id") == aid), None)
        if acc is None:
            return
        self._auto_attempted.add(aid)
        ok, msg = self._verify_credentials(
            acc.get("BDUSS", ""), acc.get("STOKEN", ""), acc.get("cookies"))
        if not ok:
            self._append_log(msg, "error")
            return  # 留在程序, 不再继续轮签
        main.save_accounts(accounts, aid)
        self._apply_account()
        if main.get_auto_sign():
            QTimer.singleShot(1000, self._maybe_auto_sign)

    def _show_auto_switch_box(self, nxt):
        """还有今日未签到账户: 3 秒无操作自动切换到下一个账户并签到; 点「取消」留在程序。"""
        box = QMessageBox(self)
        box.setWindowTitle(self.t("auto_exit_title"))
        box.setIcon(QMessageBox.Warning)
        btn_cancel = box.addButton(self.t("cancel"), QMessageBox.AcceptRole)
        box.setDefaultButton(btn_cancel)

        remain = 3
        label = nxt.get("label") or (nxt.get("id", "")[:6])
        state = {"remain": remain}
        cancelled = {"v": False}
        timer = QTimer(box)

        def _tick():
            state["remain"] -= 1
            if state["remain"] <= 0:
                timer.stop()
                box.reject()  # 关闭对话框以结束 exec
                return
            box.setText(self.t("auto_switch_text", label, state["remain"]))

        def _next_step():
            # 兜底: 3 秒到点无论对话框状态如何, 自动切换续签
            if not cancelled["v"]:
                self._auto_switch_and_sign(nxt["id"])

        box.setText(self.t("auto_switch_text", label, remain))
        timer.timeout.connect(_tick)
        timer.start(1000)
        QTimer.singleShot(remain * 1000, _next_step)
        box.exec()
        timer.stop()
        cancelled["v"] = box.clickedButton() is btn_cancel

    def _show_auto_finish_box(self, summary):
        """全部账户已签到: 6 秒无操作自动退出; 「退出」在左退出程序, 「确定」在右仅关闭提示。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(self.t("sign_done_title"))
        dlg.setModal(True)
        lay = QVBoxLayout(dlg)

        text = QLabel(summary)
        text.setWordWrap(True)
        lay.addWidget(text)

        remain = 6
        state = {"remain": remain}
        cancelled = {"v": False}
        timer = QTimer(dlg)

        def _refresh():
            text.setText(summary + "\n" + self.t("auto_finish_text", state["remain"]))

        def _tick():
            state["remain"] -= 1
            if state["remain"] <= 0:
                timer.stop()
                dlg.done(0)
                return
            _refresh()

        def _force_quit():
            # 兜底: 6 秒到点无论对话框状态如何, 直接退出程序
            if not cancelled["v"]:
                QApplication.quit()

        def _on_quit():
            cancelled["v"] = True
            QApplication.quit()

        def _on_ok():
            cancelled["v"] = True
            dlg.accept()

        row = QHBoxLayout()
        btn_quit = QPushButton(self.t("sign_quit"))   # 左: 退出程序
        btn_ok = QPushButton(self.t("sign_ok"))       # 右: 关闭提示
        row.addWidget(btn_quit)
        row.addStretch(1)
        row.addWidget(btn_ok)
        lay.addLayout(row)

        btn_quit.clicked.connect(_on_quit)
        btn_ok.clicked.connect(_on_ok)

        _refresh()
        timer.timeout.connect(_tick)
        timer.start(1000)
        QTimer.singleShot(remain * 1000, _force_quit)
        dlg.exec()
        timer.stop()

    def _auto_route_after_sign(self, summary):
        """自动签到结束后分流: 还有未签账户则 3 秒切换续签; 本地判全签完则联网复核其他账户是否有新增关注吧。"""
        nxt = self._next_pending_account()
        if nxt is not None:
            self._show_auto_switch_box(nxt)
        else:
            self._start_cross_account_review(summary)

    def _start_cross_account_review(self, summary, startup=False):
        """本地判当日全部签完后, 后台联网复核其他账户是否有新增(未签)关注吧。

        startup=True 为启动后 D 链路: 不弹自动结束框, 仅按复核结果回填状态栏打趣语。
        """
        if self.review_worker and self.review_worker.isRunning():
            return
        self._review_startup = startup
        accounts, current, _ = main.load_accounts()
        others = [a for a in accounts if a.get("id") and a.get("id") != current]
        if not others:
            if not startup:
                self._show_auto_finish_box(summary)
            return
        self.lbl_status.setText(self.t("review_running"))
        self._append_log(self.t("review_running"))
        self.review_worker = CrossAccountReviewWorker(
            accounts, current, self._auto_attempted, lang=self.lang, parent=self)
        self.review_worker.pending_found.connect(
            lambda pending: self._on_review_pending(pending, summary))
        self.review_worker.failed.connect(
            lambda msg: self._on_review_failed(msg, summary))
        self.review_worker.start()

    def _on_review_pending(self, pending, summary):
        """复核结果: 有待签账户弹确认框, 确认切换续签, 退出留在程序; 无待签回退结束框。"""
        if not pending:
            self._set_status_tail(self.t("review_none"), "review_none")
            if not self._review_startup:
                self._show_auto_finish_box(summary)
            return
        self._set_status_tail(self.t("review_found", len(pending)), "review_found")
        self._append_log(self.t("review_found", len(pending)), "green")
        box = QMessageBox(self)
        box.setWindowTitle(self.t("cross_review_title"))
        box.setIcon(QMessageBox.Question)
        box.setText(self.t("cross_review_text"))
        btn_yes = box.addButton(self.t("confirm"), QMessageBox.AcceptRole)
        # 「退出」拒绝角色: 仅关闭弹窗留在程序, 不退出
        box.addButton(self.t("sign_quit"), QMessageBox.RejectRole)
        box.setDefaultButton(btn_yes)
        box.exec()
        if box.clickedButton() is btn_yes:
            self._auto_switch_and_sign(pending[0]["id"])

    def _on_review_failed(self, msg, summary):
        self._append_log(msg, "error")
        self._set_status_tail(self.t("status_ready"), "idle")
        if not self._review_startup:
            self._show_auto_finish_box(summary)

    # ---------- 开始签到 ----------
    def on_start(self):
        # 签到进行中: 按钮即「停止签到」, 请求中断后由完成回调恢复界面
        if self.sign_worker and self.sign_worker.isRunning():
            self._auto_run = False
            self.sign_worker.stop()
            self._append_log(self.t("log_stopped"), "warn")
            return
        # 重入窗口拦截: 已派发但 worker 尚未 start / 校验进行中, 不再重复进入
        if self._sign_busy:
            return
        # 清单新鲜度校验: 联网刷新进行中, 或清单尚未取得当前账户联网结果时,
        # 不用离线快照/上一账户残留清单判重, 避免漏掉新关注的吧而误报「均已签到」。
        if self.fetch_worker and self.fetch_worker.isRunning():
            self.lbl_status.setText(self.t("busy_sign_or_fetch"))
            self._append_log(self.t("busy_sign_or_fetch"), "warn")
            return
        if not self._forums_loaded:
            self.on_refresh()
            self.lbl_status.setText(self.t("fetching_list"))
            self._append_log(self.t("log_refresh_start"))
            return

        # 自动流程判定: 本次由自动触发, 或当前自动签到开关开启, 都按自动轮签流程走,
        # 使「手动点签到但开关开着」的情况结束后也能自动切换到下一未签账户。
        auto = self._auto_run or main.get_auto_sign()
        self._auto_run = auto
        targets = self._checked_targets()
        if not targets:
            self._auto_run = False
            if auto:
                self._append_log(self.t("log_no_forum_auto"))
            else:
                self._show_message(self.t("tip"), self.t("log_no_forum_manual"))
            return

        # 当日已签到的吧直接跳过, 不重复操作
        self.cache = main.load_cache()
        skipped, todo = [], []
        for t in targets:
            (skipped if main.is_done_today(self.cache, t["name"]) else todo).append(t)
        for t in skipped:
            if t["name"] not in self._hidden:  # 隐藏吧跳过提示不进日志
                self._append_log(self.t("log_skip", t["name"]))
        if not todo:
            self._append_log(self.t("log_all_done"))
            self._has_success = True
            self._apply_quit_style()
            if auto:
                # 自动签到视为已完成: 还有未签账户则切换续签, 否则弹 6 秒结束框
                self._auto_route_after_sign(self.t("manual_all_done"))
            else:
                self._show_message(self.t("tip"), self.t("manual_all_done"))
            return

        # 未刷新过列表时, 先在本地完成登录校验并取 tbs
        if self.sess is None or not self.tbs:
            try:
                self.cfg = main.load_config()
            except SystemExit:
                self._auto_run = False
                if auto:
                    self._append_log(self.t("log_no_config_auto"), "error")
                else:
                    self._show_message(self.t("tip"), self.t("manual_no_config"), QMessageBox.Warning)
                return
            if not self.cfg.get("BDUSS"):
                self._auto_run = False
                if auto:
                    self._append_log(self.t("log_no_bduss_auto"), "error")
                else:
                    self._show_message(self.t("tip"), self.t("manual_no_bduss"), QMessageBox.Warning)
                return
            self.sess = main.build_session(self.cfg)
            try:
                resp = self.sess.get(main.TBS_URL, timeout=10)
                data = resp.json()
                if int(data.get("is_login", 0)) != 1:
                    self._auto_run = False
                    if auto:
                        self._append_log(self.t("log_expired_auto"), "error")
                    else:
                        self._show_message(self.t("tip"), self.t("manual_expired"), QMessageBox.Warning)
                    return
                self.tbs = data.get("tbs", "")
            except Exception as e:
                self._auto_run = False
                if auto:
                    self._append_log(self.t("log_verify_err_auto", e), "error")
                else:
                    self._show_message(self.t("tip"), self.t("manual_verify_err", e), QMessageBox.Warning)
                return

        self._sign_busy = True
        self._set_busy(True)
        self._set_signing_ui(True)
        self._append_log(self.t("log_start", len(todo)), count_color="#ffb74d")
        self.sign_worker = SignWorker(
            self.cfg, self.sess, self.tbs, todo, lang=self.lang,
            account_label=self.cfg.get("account_label", ""))
        self.sign_worker.log.connect(self._on_sign_log)
        self.sign_worker.progress.connect(self._on_sign_progress)
        self.sign_worker.finished_run.connect(self._on_sign_done)
        self.sign_worker.start()

    def _set_busy(self, busy):
        # 开始/停止按钮始终可点(签到中点击即停止), 仅禁用刷新
        self.btn_refresh.setEnabled(not busy)

    def _set_signing_ui(self, signing):
        """签到中按钮切为「停止签到」红色; 结束后恢复「开始签到」默认样式。"""
        if signing:
            self.btn_start.setText(self.t("stop"))
            self.btn_start.setStyleSheet("color:#ff6b6b;")
        else:
            self.btn_start.setText(self.t("start"))
            self.btn_start.setStyleSheet("")

    @staticmethod
    def _rich_num(n, color: str) -> str:
        """汇总数字染色片段。"""
        return '<span style="color:%s">%d</span>' % (color, n)

    def _on_sign_done(self, stats, failures, risk, results):
        self._sign_busy = False
        self._set_busy(False)
        self._set_signing_ui(False)
        # 本次有成功签到, 或所选吧今日均已签到 -> 退出按钮解锁为白色, 单击即可退出
        if stats.get("success", 0) >= 1 or stats.get("signed", 0) >= 1:
            self._has_success = True
            self._apply_quit_style()
        # 本次成功 / 已签到的吧聚合写入当日缓存(有新增才一次性落盘)
        done_names = [kw for kw, status in results if status in ("success", "signed")]
        main.mark_done_batch(self.cache, done_names)
        self._refresh_done_hints()
        stopped = bool(stats.get("stopped", False))
        self._set_status_tail(self.t("status_sign_done"), "signed")
        summary = self.t("log_summary", stats["success"], stats["signed"], stats["failed"])
        self._append_log(SEP_LINE, "white")
        # 汇总数字: 成功白, 已签到绿, 失败红
        _s, _a, _f = stats["success"], stats["signed"], stats["failed"]
        _ok, _done, _bad = (self._rich_num(_s, "#ffffff"),
                            self._rich_num(_a, "#4caf50"),
                            self._rich_num(_f, "#ff5252"))
        if self.lang == "zh":
            _rich = ('签到完成：成功 %s，已签到 %s，失败 %s。' % (_ok, _done, _bad))
        else:
            _rich = ('Done: %s signed, %s already, %s failed.' % (_ok, _done, _bad))
        self._append_html('<span style="color:#ffffff">%s</span>' % _rich)
        if stopped:
            self._append_log(self.t("log_stopped"), "warn")
            summary += "\n" + self.t("log_stopped")
        if self.sign_worker and self.sign_worker.total_wall_ms:
            self._append_log(self.t("log_total_wall",
                                    "%.2f s" % (self.sign_worker.total_wall_ms / 1000)))
        visible_fail = [(kw, msg) for kw, msg in failures if kw not in self._hidden]
        if visible_fail:
            self._append_log(self.t("log_fail_detail"), "warn")
            for kw, msg in visible_fail:
                self._append_log("  - %s: %s" % (kw, msg), "error")
        if self._hidden:
            self._append_log(self.t("hint_toggle_hidden"), "white")
        if risk:
            summary += "\n" + self.t("risk_summary")

        # 自动签到(本次自动触发, 或当前开关开启): 还有未签账户则 3 秒切换续签; 全部签完则 6 秒倒计时结束框
        if self._auto_run or main.get_auto_sign():
            self._auto_run = False
            self._auto_route_after_sign(summary)
            return

        # 签到完成后不再自动拉取帖数/新帖差额; 新帖运算改为底部「查看新帖子」按钮手动触发
        box = QMessageBox(self)
        box.setWindowTitle(self.t("sign_stopped_title" if stopped else "sign_done_title"))
        box.setText(summary)
        box.setIcon(QMessageBox.Warning if (risk or stats["failed"] > 0)
                    else QMessageBox.Information)
        btn_quit = box.addButton(self.t("sign_quit"), QMessageBox.DestructiveRole)
        btn_ok = box.addButton(self.t("sign_ok"), QMessageBox.AcceptRole)
        box.setDefaultButton(btn_ok)
        box.exec()
        if box.clickedButton() is btn_quit:
            QApplication.quit()


def run():
    app = QApplication(sys.argv)
    win = MainWindow()
    app.installEventFilter(win)
    # 退出前先等待后台 Worker 收尾, 再做退出删盘兜底
    app.aboutToQuit.connect(win._shutdown_workers)
    app.aboutToQuit.connect(main.purge_pending_cache)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run()
