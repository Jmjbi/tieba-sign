# -*- coding: utf-8 -*-
"""
百度贴吧自动签到脚本
- 模式: all(全部关注吧) / list(指定清单) / blocklist(全部减去排除名单)
- 接口: 移动接口优先, 失败回退 PC 接口; 1~5 秒随机间隔防风控
- 凭据仅保存在本机 config.json, 请勿外传
"""

import sys
import os
import re
import json
import time
import random
import hashlib
import html
import logging
import shutil
import ssl
import tempfile
import codecs
import base64
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

# 打包时由构建脚本写入固定语言("zh"/"en"); 源码运行或缺省时留空, 回退配置。
try:
    from _fixed_lang import FIXED_LANG
except Exception:
    FIXED_LANG = ""

# ---------- 路径与基础配置 ----------
# 打包成 exe 后(frozen), 配置与日志落在 exe 所在目录; 源码运行时落在脚本目录
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
EXAMPLE_PATH = os.path.join(BASE_DIR, "config.example.json")
LOG_DIR = os.path.join(BASE_DIR, "logs")
# 头像与账户无关, 全局共享
AVATAR_DIR = os.path.join(BASE_DIR, "avatars")
AVATAR_CACHE_PATH = os.path.join(BASE_DIR, "avatar_cache.json")
# 用户本地上传的自定义头像(全局共享, 与账户无关); 独立映射与子目录, 返回默认时整体清除
CUSTOM_AVATAR_PATH = os.path.join(BASE_DIR, "custom_avatar.json")
CUSTOM_AVATAR_DIR = os.path.join(AVATAR_DIR, "custom")
# 账户相关缓存按账户隔离: accounts/<账户id>/ 下
ACCOUNTS_DIR = os.path.join(BASE_DIR, "accounts")
# 最多同时保存的账户数
MAX_ACCOUNTS = 6
# 方案 B 激进串行: 吧间随机间隔档(秒), 近乎无间隔, 风控风险较高
B_AGGRESSIVE_DELAY = (0.0, 0.5)
# 方案 C 并发: 默认并行线程数(可在 config.concurrency 覆盖, 收敛在 1-8)
C_CONCURRENCY = 8

# 方案/并发档位(界面下拉框切换): C 为并发档, B 为串行后备档
SCHEME_LEVELS = [
    {"scheme": "C", "concurrency": 8},
    {"scheme": "C", "concurrency": 6},
    {"scheme": "C", "concurrency": 5},
    {"scheme": "C", "concurrency": 3},
    {"scheme": "B", "concurrency": None},
]


def _norm_concurrency(v) -> int:
    """并发线程数归一: 非法值回落默认, 收敛 1-8。"""
    try:
        n = int(v)
    except (TypeError, ValueError):
        return C_CONCURRENCY
    return max(1, min(8, n))
_current_account = "default"


def set_current_account(acc_id: str) -> None:
    """切换当前账户, 后续缓存读写落到该账户目录。"""
    global _current_account
    _current_account = acc_id or "default"


def _acc_dir() -> str:
    d = os.path.join(ACCOUNTS_DIR, _current_account)
    os.makedirs(d, exist_ok=True)
    return d


def _cache_path() -> str:
    return os.path.join(_acc_dir(), "cache.json")


def _meta_path() -> str:
    return os.path.join(_acc_dir(), "forum_meta_cache.json")


def _snapshot_path() -> str:
    return os.path.join(_acc_dir(), "forum_list_cache.json")


def _desc_path() -> str:
    return os.path.join(_acc_dir(), "desc_map.json")


def _order_path() -> str:
    return os.path.join(_acc_dir(), "forum_order.json")


def _translate_path() -> str:
    return os.path.join(_acc_dir(), "translate_cache.json")


def _hidden_path() -> str:
    return os.path.join(_acc_dir(), "hidden_map.json")


def _load_json(path: str, default):
    """读取 JSON 缓存; 缺失/损坏/类型不符时返回 default。"""
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def _save_json(path: str, obj, guard: bool = False) -> None:
    """写 JSON 缓存; guard=True 时在待清理状态下不落盘。

    先写同目录临时文件并 fsync, 再 os.replace 原子替换; 中断/断电不会留下
    指向半截 JSON 的目标文件, 写失败时清理临时文件并沿用旧缓存。
    """
    if guard and _pending_clear:
        return
    tmp = ""
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass

# 旧版本把这些缓存平铺在根目录; 首次按账户布局时复制进首个账户目录
_LEGACY_CACHE_FILES = [
    "cache.json", "forum_meta_cache.json", "forum_list_cache.json",
    "desc_map.json", "forum_order.json",
]


def _migrate_legacy_caches(aid: str) -> None:
    """一次性: 把根目录旧平铺缓存复制到对应账户目录(目标已存在则跳过)。"""
    if not aid or aid == "default":
        return
    dst_dir = os.path.join(ACCOUNTS_DIR, aid)
    for fn in _LEGACY_CACHE_FILES:
        src = os.path.join(BASE_DIR, fn)
        dst = os.path.join(dst_dir, fn)
        if os.path.exists(src) and not os.path.exists(dst):
            try:
                os.makedirs(dst_dir, exist_ok=True)
                shutil.copy2(src, dst)
            except Exception:
                pass

# 标记"退出时再彻底清理网络缓存": 置位后本次运行继续临时挂载已加载信息,
# 但不再读取/回写持久缓存, 程序退出时统一删盘。
_pending_clear = False
# 标记"退出时删除全部本地用户数据"(凭据/账户/描述/排序/缓存/头像/日志)。
_pending_wipe = False


def mark_cache_pending_clear() -> None:
    global _pending_clear
    _pending_clear = True


def mark_wipe_all() -> None:
    global _pending_wipe
    _pending_wipe = True


# ---------- 当日签到缓存(按本地自然日 00:00-24:00, 跨天自动失效) ----------
def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def load_cache() -> dict:
    """读取当日已签到缓存; 非今日记录视为失效, 返回空结构。"""
    empty = {"date": _today_str(), "done": []}
    if not os.path.exists(_cache_path()):
        return empty
    try:
        with open(_cache_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("date") != _today_str():
            return empty
        done = data.get("done", [])
        return {"date": _today_str(), "done": [str(x) for x in done]}
    except Exception:
        return empty


def save_cache(done: list) -> None:
    _save_json(_cache_path(), {"date": _today_str(), "done": list(done)})


def account_cache_today(aid: str) -> bool:
    """指定账户今日关注的吧是否都已有签到记录。

    判定口径:
    - 缓存缺失/非今日/损坏, 或快照中存在未在 done 内的吧 -> False(未签);
    - 快照文件缺失(无基准) -> True, 避免无快照时死循环卡在同一账户;
    - 快照结构损坏或解析异常 -> False(基准不可信, 按未签交本轮签到判断),
      避免把损坏账户误判已签而漏签。
    """
    if not aid or aid == "default":
        return False
    cache_path = os.path.join(ACCOUNTS_DIR, aid, "cache.json")
    snap_path = os.path.join(ACCOUNTS_DIR, aid, "forum_list_cache.json")
    if not os.path.exists(cache_path):
        return False
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("date") != _today_str():
            return False
        done = {str(x) for x in data.get("done", [])}
    except Exception:
        return False
    if not os.path.exists(snap_path):
        return True
    try:
        with open(snap_path, "r", encoding="utf-8") as f:
            snap = json.load(f)
        if not isinstance(snap, list):
            return False
        for f in snap:
            name = f.get("name") if isinstance(f, dict) else None
            if name and name not in done:
                return False
        return True
    except Exception:
        return False


def is_done_today(cache: dict, name: str) -> bool:
    return name in cache.get("done", [])


def mark_done_batch(cache: dict, names: list) -> None:
    """聚合写入多条已签记录: 判重后只在有新增时一次性落盘, 替代逐条全量写。"""
    added = False
    for name in names:
        if name and name not in cache["done"]:
            cache["done"].append(name)
            added = True
    if added:
        save_cache(cache["done"])


# ---------- 头像永久缓存(不按日期失效; 落盘后跨天/重启复用) ----------
def load_avatar_meta() -> dict:
    """读取 吧名 -> {file, url, updated} 映射; 损坏或缺失返回空结构。"""
    return _load_json(AVATAR_CACHE_PATH, {})


def save_avatar_meta(meta: dict) -> None:
    _save_json(AVATAR_CACHE_PATH, meta, guard=True)


def purge_default_avatars() -> int:
    """清理历史误存的默认占位图头像文件与映射记录; 返回清理条数。

    旧版本未识别默认图, 曾把贴吧占位图当有效头像落盘; 这里按图片指纹清除
    映射记录与目录内孤立文件, 让这些吧下次刷新重新取真实头像。
    """
    if not os.path.isdir(AVATAR_DIR):
        return 0
    meta = load_avatar_meta()
    removed = 0
    # 映射记录指向的默认图
    for name in list(meta.keys()):
        info = meta[name]
        if not isinstance(info, dict):
            continue
        f = info.get("file", "")
        p = os.path.join(AVATAR_DIR, f)
        if f and _is_default_avatar_file(p):
            try:
                os.remove(p)
            except OSError:
                pass
            del meta[name]
            removed += 1
    # 目录内孤立的默认图文件(映射未记录)
    for fn in os.listdir(AVATAR_DIR):
        p = os.path.join(AVATAR_DIR, fn)
        if os.path.isfile(p) and _is_default_avatar_file(p):
            try:
                os.remove(p)
                removed += 1
            except OSError:
                pass
    if removed:
        save_avatar_meta(meta)
    return removed


# ---------- 贴吧元信息永久缓存(描述/帖子数/分类/头像链接, 按吧名落盘) ----------
def load_meta_cache() -> dict:
    return _load_json(_meta_path(), {})


def save_meta_cache(mp: dict) -> None:
    _save_json(_meta_path(), mp, guard=True)


def get_cached_meta(name: str):
    if _pending_clear:
        return None
    meta = load_meta_cache().get(name)
    return meta if isinstance(meta, dict) else None


def get_cached_exp(name: str) -> dict:
    """从永久元信息缓存读取该吧上次持久化的签前经验/等级/称号; 缺失返回空结构。

    供签到日志在本次联网未取到经验时做签前/签后对比兜底。
    """
    meta = get_cached_meta(name)
    if not isinstance(meta, dict):
        return {}
    return {"exp": meta.get("exp", ""), "level": meta.get("level", ""),
            "title": meta.get("title", "")}


# ---------- 各吧总帖子数基准(永久缓存, 用于悬停对比新增帖数; 不按日期失效) ----------
def _thread_count_path() -> str:
    return os.path.join(_acc_dir(), "thread_count_cache.json")


def load_thread_counts() -> dict:
    return _load_json(_thread_count_path(), {})


def save_thread_counts(mp: dict) -> None:
    _save_json(_thread_count_path(), mp, guard=True)


def _parse_count(v):
    try:
        return int(str(v).replace(",", "").strip())
    except Exception:
        return None


# ---------- 中文 -> 英文 翻译缓存(按账户隔离; 仅 EN 界面使用) ----------
def load_translate_cache() -> dict:
    return _load_json(_translate_path(), {})


def save_translate_cache(mp: dict) -> None:
    _save_json(_translate_path(), mp, guard=True)


# 贴吧常见分类(一级/二级)中英对照; 未命中的分类再走在线翻译
CATEGORY_ZH_EN = {
    # 一级大类
    "搞笑": "Fun", "情感": "Emotional", "社会": "Society", "动漫": "Anime",
    "游戏": "Games", "体育": "Sports", "汽车": "Cars", "科技": "Tech",
    "音乐": "Music", "影视": "Film & TV", "文学": "Literature", "时尚": "Fashion",
    "美食": "Food", "旅游": "Travel", "生活": "Life", "宠物": "Pets",
    "军事": "Military", "历史": "History", "科学": "Science", "女性": "Women",
    "青少年": "Youth", "个人记录": "Personal", "次元文化": "ACG",
    "社会事件及话题": "Social events", "娱乐": "Entertainment", "动漫周边": "Anime merch",
    # 二级细分词
    "单机与主机游戏": "Console & PC Games", "网络游戏": "Online Games",
    "手机游戏": "Mobile Games", "桌游与休闲游戏": "Board & Casual Games",
    "电子竞技及选手": "Esports & Players", "其他游戏及话题": "Other Games & Topics",
    "游戏角色": "Game Characters", "游戏主播及平台": "Streamers & Platforms",
    "游戏交易及功能": "Game Trading & Features",
    "数码": "Digital Devices", "电脑及硬件": "Computers & Hardware",
    "软件及互联网产品": "Software & Internet", "手机平板": "Phones & Tablets",
    "程序设计及人工智能": "Programming & AI", "数码家电": "Digital Appliances",
    "数码话题": "Digital Topics", "相机": "Cameras", "耳机": "Headphones",
    "器材摄影": "Camera Gear", "航空航天": "Aerospace",
    "日本动漫": "Japanese Anime", "国产动漫": "Chinese Animation",
    "动漫角色": "Anime Characters", "动漫同人": "Anime Doujin",
    "Cosplay": "Cosplay", "欧美动漫": "Western Animation",
    "娱乐明星": "Celebrities", "明星": "Celebrities", "综艺": "Variety Shows",
    "娱乐明星话题": "Celebrity Topics", "网络红人": "Internet Influencers",
    "影视综": "Film & TV Variety", "电视剧": "TV Series", "电影": "Movies",
    "纪录片": "Documentaries", "影视话题": "Film & TV Topics",
    "综合体育": "General Sports", "国际足球": "International Football",
    "国内足球": "Domestic Football", "NBA": "NBA",
    "奇幻·玄幻小说": "Fantasy & Xianxia Novels", "文学话题": "Literature Topics",
    "古典文学": "Classic Literature", "国学": "Chinese Classics",
    "科幻文学": "Sci-Fi Literature", "作家": "Writers", "美食介绍": "Food Guides",
    "行业": "Industries", "文化": "Culture", "职业交流": "Career Exchange",
    "教育": "Education",
    "星座运势": "Horoscopes", "人文学科": "Humanities", "财经": "Finance",
    "艺术": "Art", "品牌企业": "Brands & Companies", "动物": "Animals",
    "学校话题": "School Topics", "自然学科": "Natural Sciences",
    "金融服务及产品": "Financial Services", "乐器乐理": "Instruments & Music Theory",
    "算命解梦": "Fortune Telling & Dreams", "绘画": "Painting",
    "个人贴吧": "Personal Forums", "其他生活话题": "Other Life Topics",
    "职业考试": "Professional Exams", "萌宠": "Pets", "植物": "Plants",
    "舞蹈": "Dance", "两性关系": "Relationships", "其他情感话题": "Other Emotional Topics",
    "人际关系": "Interpersonal Relations", "摄影": "Photography",
    "其他汽车相关": "Other Auto Topics", "风水": "Feng Shui",
    "潮玩": "Designer Toys", "烟酒饮料": "Tobacco, Alcohol & Drinks",
    "生活服务业": "Personal Services", "野生动物": "Wildlife", "民俗": "Folklore",
    "美图分享": "Photo Sharing", "招聘兼职": "Jobs & Part-time",
    "景点介绍": "Scenic Spots", "其他旅行相关": "Other Travel Topics",
    "历史综合": "General History", "音乐话题": "Music Topics",
    "潮流时尚": "Street Fashion", "传统工艺": "Traditional Crafts",
    "理财": "Personal Finance", "摩托车": "Motorcycles", "骑行": "Cycling",
    "塔罗牌": "Tarot", "手工艺": "Handicrafts", "其他动物": "Other Animals",
    "多肉植物": "Succulents", "观赏花卉": "Ornamental Flowers", "书法": "Calligraphy",
    "出国留学": "Studying Abroad", "交通工具": "Vehicles", "现代舞": "Modern Dance",
    "交通运输业": "Transport Industry", "金融组织机构": "Financial Institutions",
    "自然植物": "Native Plants", "街舞": "Street Dance", "家居": "Home & Living",
    "生活家具": "Home Furniture", "商务服务业": "Business Services",
    "舞蹈基础": "Dance Basics", "华语流行音乐": "Mandarin Pop",
    "机械制造": "Machinery Manufacturing", "徒步": "Hiking", "工业": "Industry",
}

TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
_translate_session = None


def _get_translate_session() -> requests.Session:
    """翻译用独立会话: 不复用贴吧登录 Cookie。

    Google 翻译端点可通过环境变量 TRANSLATE_PROXY 配置代理;
    代理不可用时 translate_text 会回退中文原文, 不影响主流程。
    """
    global _translate_session
    if _translate_session is None:
        s = requests.Session()
        s.trust_env = True
        proxy = os.environ.get("TRANSLATE_PROXY", "")
        if proxy:
            s.proxies = {"http": proxy, "https": proxy}
        s.headers.update({"User-Agent": HEADERS["User-Agent"]})
        _translate_session = s
    return _translate_session


def translate_text(text: str, target: str = "en") -> str:
    """把中文短句译为目标语言; 词典命中优先, 未命中走在线翻译; 失败/为空回退原文。

    target 目前仅 "en"。翻译接口为免密钥公开端点, 供本地自用, 不保证长期稳定。
    """
    text = (text or "").strip()
    if not text:
        return ""
    if target != "en":
        return text
    cached = CATEGORY_ZH_EN.get(text)
    if cached:
        return cached
    try:
        sess = _get_translate_session()
        resp = sess.get(TRANSLATE_URL, params={
            "client": "gtx", "sl": "zh-CN", "tl": "en", "dt": "t", "q": text,
        }, timeout=8)
        data = resp.json()
        parts = [seg[0] for seg in (data[0] or []) if seg and seg[0]]
        out = "".join(parts).strip()
        return out or text
    except Exception:
        return text


def localize_meta(meta: dict, lang: str, tcache: dict = None) -> dict:
    """按界面语言回填显示用 desc/category。

    - zh: 直接使用原始中文;
    - en: 分类先查词典再在线翻译, 描述在线翻译; 结果写入 meta["desc_en"]/
      meta["category_en"] 并持久化到翻译缓存; 翻译失败回退中文原文。
    原始中文保留在 meta["desc"]/meta["category"] 不变。

    tcache: 批量场景由调用方一次性读入的翻译缓存 dict; 传入后查/改走内存对象,
            不再逐吧全量读盘/回写, 由调用方结束时统一 save_translate_cache;
            不传则保持独立逐条读写。
    """
    if not isinstance(meta, dict):
        return meta
    if lang != "en":
        meta["desc_en"] = meta.get("desc_en", "")
        meta["category_en"] = meta.get("category_en", "")
        return meta

    own_tcache = tcache is None
    if own_tcache:
        tcache = load_translate_cache()
    name = meta.get("name", "")
    entry = tcache.get(name) if name else None
    if not isinstance(entry, dict):
        entry = {}

    desc_zh = meta.get("desc", "") or ""
    cat_zh = meta.get("category", "") or ""
    # 成功无文字哨兵不参与翻译, 原样保留
    if _desc_is_empty_ok(desc_zh):
        meta["desc_en"] = DESC_EMPTY_OK
        meta["category_en"] = cat_zh
        return meta
    desc_en = entry.get("desc_en") or ""
    cat_en = entry.get("category_en") or ""

    if desc_zh and not desc_en:
        desc_en = translate_text(desc_zh, "en")
    if cat_zh and not cat_en:
        cat_parts = [CATEGORY_ZH_EN.get(x) or translate_text(x, "en")
                     for x in cat_zh.split("/") if x]
        cat_en = " / ".join(cat_parts)

    meta["desc_en"] = desc_en or desc_zh
    meta["category_en"] = cat_en or cat_zh
    if name and (desc_en or cat_en):
        entry["desc_en"] = meta["desc_en"]
        entry["category_en"] = meta["category_en"]
        tcache[name] = entry
        if own_tcache:
            save_translate_cache(tcache)
    return meta


def update_thread_counts(forums: list) -> dict:
    """对比各吧当前总帖数与上次基准, 返回 {name: delta}。

    delta: 本次与上次均取到帖数 = 差值(可能为负); 无基准或本次未取到 = None。
    本次成功取到帖数的吧更新基准; 未取到的沿用旧基准, 避免把空值固化。
    """
    old = load_thread_counts()
    new = dict(old)  # 继承既有基准: 单吧/子集刷新不抹除其他吧基准
    deltas = {}
    for f in forums:
        if not isinstance(f, dict):
            continue
        name = f.get("name")
        if not name:
            continue
        cur = _parse_count(f.get("threads"))
        prev = _parse_count(old.get(name))
        if cur is None:
            if prev is not None:
                new[name] = prev
            deltas[name] = None
            continue
        new[name] = cur
        deltas[name] = None if prev is None else cur - prev
    save_thread_counts(new)
    return deltas


def _count_json_list(path: str) -> int:
    if not os.path.exists(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return len(data) if isinstance(data, list) else 0
    except Exception:
        return 0


def _wipe_all_local_data() -> None:
    """删除全部本地用户数据: 凭据配置、各账户目录(缓存/描述/排序/当日记录)、
    头像目录与头像映射、运行日志; 程序本体与配置模板保留。"""
    if os.path.exists(CONFIG_PATH):
        try:
            os.remove(CONFIG_PATH)
        except Exception:
            pass
    if os.path.isdir(ACCOUNTS_DIR):
        try:
            shutil.rmtree(ACCOUNTS_DIR)
        except Exception:
            pass
    if os.path.isdir(AVATAR_DIR):
        try:
            shutil.rmtree(AVATAR_DIR)
        except Exception:
            pass
    if os.path.exists(AVATAR_CACHE_PATH):
        try:
            os.remove(AVATAR_CACHE_PATH)
        except Exception:
            pass
    if os.path.exists(CUSTOM_AVATAR_PATH):
        try:
            os.remove(CUSTOM_AVATAR_PATH)
        except Exception:
            pass
    if os.path.isdir(LOG_DIR):
        for fn in os.listdir(LOG_DIR):
            fp = os.path.join(LOG_DIR, fn)
            try:
                if os.path.isfile(fp):
                    os.remove(fp)
            except Exception:
                pass


def purge_pending_cache() -> dict:
    """退出程序时真正删盘。

    - 置了全部删除标志: 清除所有本地用户数据(凭据/账户/描述/排序/缓存/头像/日志);
    - 否则若置了待清理标志: 删头像/头像映射/元信息/清单快照,
      保留自定义描述、拖拽排序与当日签到记录。
    未置标志则不动作。

    返回 {"avatars": 头像文件数, "meta": 元信息条目数, "snapshot": 快照条数}。
    """
    global _pending_clear, _pending_wipe
    summary = {"avatars": 0, "meta": 0, "snapshot": 0}
    if _pending_wipe:
        _wipe_all_local_data()
        _pending_wipe = False
        _pending_clear = False
        return summary
    if not _pending_clear:
        return summary

    summary["meta"] = len(load_meta_cache())
    summary["snapshot"] = _count_json_list(_snapshot_path())
    if os.path.isdir(AVATAR_DIR):
        try:
            summary["avatars"] = len(os.listdir(AVATAR_DIR))
            shutil.rmtree(AVATAR_DIR)
        except Exception:
            pass
    for path in (AVATAR_CACHE_PATH, CUSTOM_AVATAR_PATH, _meta_path(), _snapshot_path(),
                 _thread_count_path(), _translate_path()):
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass

    _pending_clear = False
    return summary


# ---------- 关注清单快照(上次刷新的吧名 + 元信息, 供启动离线先显示) ----------
SNAPSHOT_FIELDS = ("name", "exp", "level", "title", "desc", "desc_en",
                   "threads", "category", "category_en", "avatar")


def load_list_snapshot() -> list:
    if _pending_clear:
        return []
    return _load_json(_snapshot_path(), [])


def save_list_snapshot(forums: list) -> None:
    if _pending_clear:
        return
    slim = [{k: f.get(k, "") for k in SNAPSHOT_FIELDS} for f in forums]
    _save_json(_snapshot_path(), slim)


# 贴吧未设置头像/头像直链签名失效时回落的固定占位图 MD5(小写); 命中即视为无头像,
# 不落盘、不写缓存, 避免把默认图当有效头像长期复用。后续发现新变体可追加到集合。
_DEFAULT_AVATAR_MD5 = {"e9fa8e3af5271bbfa7bddbcad1e8be5b"}


def _is_default_avatar_bytes(body: bytes) -> bool:
    """判定下载到的图片是否为贴吧默认占位图。"""
    if not body:
        return False
    return hashlib.md5(body).hexdigest() in _DEFAULT_AVATAR_MD5


def _is_default_avatar_file(path: str) -> bool:
    """判定本地缓存头像文件是否为默认占位图; 读取失败按非默认处理。"""
    try:
        if not os.path.exists(path):
            return False
        with open(path, "rb") as f:
            return _is_default_avatar_bytes(f.read())
    except OSError:
        return False


def _avatar_ext_from_bytes(b: bytes) -> str:
    """按图片魔数判定真实格式, 避免下载到错误页却缓存成图片。"""
    if len(b) < 4:
        return ""
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:4] == b"\x89PNG":
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return ""


def _avatar_file(name: str, ext: str) -> str:
    # 吧名可能含非 ASCII / 特殊字符, 用 md5 派生安全文件名
    h = hashlib.md5(name.encode("utf-8")).hexdigest()[:12]
    return os.path.join(AVATAR_DIR, "%s.%s" % (h, ext or "jpg"))


# ---------- 自定义头像(本地上传, 豁免联网刷新) ----------
def load_custom_avatar_map() -> dict:
    return _load_json(CUSTOM_AVATAR_PATH, {})


def save_custom_avatar_map(mp: dict) -> None:
    _save_json(CUSTOM_AVATAR_PATH, mp)


def load_custom_avatar(name: str) -> str:
    """返回本地自定义头像的有效路径; 无自定义 / 文件缺失或为空返回 ""。"""
    if not name:
        return ""
    info = load_custom_avatar_map().get(name)
    if isinstance(info, dict) and info.get("file"):
        p = os.path.join(CUSTOM_AVATAR_DIR, info["file"])
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return p
    return ""


def set_custom_avatar(name: str, src_path: str) -> str:
    """把本地图片 / gif 拷贝为该吧自定义头像, 返回落盘路径; 格式非法或读取失败返回 ""。"""
    try:
        with open(src_path, "rb") as f:
            body = f.read()
        ext = _avatar_ext_from_bytes(body)
        if not ext:
            return ""
        os.makedirs(CUSTOM_AVATAR_DIR, exist_ok=True)
        h = hashlib.md5(name.encode("utf-8")).hexdigest()[:12]
        # 清理同一吧旧扩展名残留(格式漂移时避免多图并存)
        for old in os.listdir(CUSTOM_AVATAR_DIR):
            if old.startswith(h + "."):
                try:
                    os.remove(os.path.join(CUSTOM_AVATAR_DIR, old))
                except OSError:
                    pass
        fname = "%s.%s" % (h, ext)
        dst = os.path.join(CUSTOM_AVATAR_DIR, fname)
        with open(dst, "wb") as f:
            f.write(body)
        mp = load_custom_avatar_map()
        mp[name] = {"file": fname,
                    "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        save_custom_avatar_map(mp)
        return dst
    except OSError:
        return ""


def clear_custom_avatar(name: str) -> None:
    """清除自定义头像: 删除映射与本地文件; 无自定义则不动作。"""
    mp = load_custom_avatar_map()
    info = mp.get(name)
    if isinstance(info, dict) and info.get("file"):
        p = os.path.join(CUSTOM_AVATAR_DIR, info["file"])
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass
    mp.pop(name, None)
    save_custom_avatar_map(mp)


def _suggest_rows(sess: requests.Session, name: str) -> list:
    """请求建议接口并返回 search_data 行; 请求/解析失败返回空列表。"""
    try:
        resp = sess.get(SUGGESTION_URL, params={"word": name}, timeout=10)
        data = resp.json()
        return (data.get("query_match") or {}).get("search_data", []) or []
    except Exception:
        return []


def _js_unescape(s: str) -> str:
    """反转义 JS 字符串内的 \\/ 与转义序列; 解码失败时保守兜底; 剔除 lone surrogate。"""
    if s is None:
        return ""
    try:
        s = codecs.decode(s, "unicode_escape").replace("\\/", "/")
    except Exception:
        s = s.replace("\\/", "/")
    return "".join(ch for ch in s if not (0xD800 <= ord(ch) <= 0xDFFF))


def _fetch_mobile_forum(sess: requests.Session, name: str) -> dict:
    """解析移动主页 forum 内联对象, 取主题帖数/回复数/会员数/分类/头像。

    建议接口已降级为固定推荐列表、多数吧不命中, 移动主页作为主取数渠道;
    解析失败或字段缺失返回空 dict, 由调用方回退建议接口。
    """
    out: dict = {}
    try:
        resp = sess.get(MOBILE_FORUM_URL, params={"kw": name}, timeout=10)
        resp.encoding = resp.apparent_encoding or "utf-8"
        page = resp.text
        anchor = page.find('forum: {"id":')
        if anchor < 0:
            return out
        seg = page[anchor:anchor + 1500]

        def _g(key: str) -> str:
            m = re.search(r'"%s":("(?:[^"\\]|\\.)*"|\d+)' % key, seg)
            if not m:
                return ""
            v = m.group(1)
            return _js_unescape(v[1:-1]) if v.startswith('"') else v

        out["forum_id"] = _g("id")
        out["name"] = _g("name")
        out["category"] = "/".join(
            x for x in (_g("first_class"), _g("second_class")) if x)
        out["threads"] = _g("thread_num")
        out["posts"] = _g("post_num")
        out["members"] = _g("member_num")
        ma = re.search(r'"avatar":"(http(?:[^"\\]|\\.)*)"', page)
        out["avatar"] = _js_unescape(ma.group(1)) if ma else ""
        ms = re.search(r'"slogan":("(?:[^"\\]|\\.)*"|\d+)', page)
        if ms:
            v = ms.group(1)
            out["slogan"] = _js_unescape(v[1:-1]) if v.startswith('"') else v
        else:
            out["slogan"] = ""
    except Exception:
        return {}
    return out


# 帖数短 TTL 内存缓存: 进程内复用上次取到的帖数, 避免短时重复刷新都打建议接口;
# 不写盘, 重启后重新联网一次。结构 name -> (时间戳, 帖数字符串)
_thread_num_cache = {}
_THREAD_NUM_TTL = 1800  # 秒(30 分钟)


def _thread_num_with_cache(sess: requests.Session, name: str, fallback: str):
    """TTL 内复用缓存帖数; 过期联网取最新, 失败回退 fallback 旧值并抑制本轮周期重试。"""
    now = time.time()
    hit = _thread_num_cache.get(name)
    if hit and now - hit[0] < _THREAD_NUM_TTL:
        return hit[1]
    t = _fetch_thread_num(sess, name)
    if t is None:
        t = fallback
    _thread_num_cache[name] = (now, t)
    return t


_META_REFRESH_TTL = 1800  # 残缺静态信息重试间隔(秒, 30 分钟), 避免对永久空简介吧反复打接口

# 联网成功但贴吧侧未填写简介文字时, desc 字段写入的占位哨兵: 用以区分"成功无文字"与
# "获取失败"。哨兵非空, 完整性判定视为简介已取到(不列入缺失名单); 界面显示"暂无描述"。
DESC_EMPTY_OK = "__desc_empty_ok__"


def _desc_is_empty_ok(desc) -> bool:
    return str(desc or "") == DESC_EMPTY_OK


def _meta_is_complete(meta: dict) -> bool:
    """头像直链存在即视为信息齐全; 帖数/分类/简介可空, 不计入完整性判定。

    简介无论有文字/成功无文字哨兵/失败/未获取, 都不参与完整性判定(缺失名单与
    缓存复用只看头像), 不再因简介为空反复联网补缺。
    """
    return bool(str(meta.get("fpic") or "").strip())


def _meta_stale(meta: dict) -> bool:
    """条目距上次检索超过 TTL 视为陈旧; 缺时间戳或解析失败按陈旧处理(允许补取一次)。"""
    raw = str(meta.get("updated") or "").strip()
    if not raw:
        return True
    try:
        ts = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
        return (time.time() - ts.timestamp()) > _META_REFRESH_TTL
    except Exception:
        return True


def _fetch_thread_num(sess: requests.Session, name: str):
    """联网取最新主题帖总数; 移动主页优先, 建议接口兜底; 失败返回 None 由调用方保留旧值。"""
    mobile = _fetch_mobile_forum(sess, name)
    if mobile.get("threads"):
        return mobile["threads"]
    for item in _suggest_rows(sess, name):
        if item.get("fname") == name:
            v = str(item.get("thread_num") or "")
            return v if v else None
    return None


def fetch_forum_meta(sess: requests.Session, name: str, meta_mp: dict = None,
                     fetch_threads: bool = True, keep_desc: bool = False) -> dict:
    """取头像直链/描述/帖子数/分类; 静态信息优先本地永久缓存, 帖数每次联网取最新, 未命中再联网并回写。

    meta_mp: 批量场景下由调用方一次性读入的元信息缓存 dict; 传入后查/改都走该内存对象,
             不再逐吧全量读盘/回写, 由调用方在结束时统一 save_meta_cache; 不传则保持独立读写。
    fetch_threads: 是否联网取帖子总数; False 时沿用本地缓存旧帖数, 不触发帖数联网(未签到态提速)。
    keep_desc: 已有自定义描述时, 本次联网结果不覆盖缓存的简介字段(自定义冻结, 豁免简介刷新)。
    """
    own_mp = meta_mp is None
    cached = (get_cached_meta(name) if own_mp else meta_mp.get(name))
    if isinstance(cached, dict):
        # 历史缓存条目可能缺部分字段, 补齐默认空值, 避免下游下标取值抛 KeyError
        for k in ("fpic", "desc", "desc_en", "threads",
                  "category", "category_en", "desc_status"):
            cached.setdefault(k, "")
        # 帖数易变, 短 TTL 内复用上次结果, 过期才联网; 失败则保留缓存旧值
        # fetch_threads=False 时不联网取帖数, 直接沿用缓存旧值
        if fetch_threads:
            cached["threads"] = _thread_num_with_cache(
                sess, name, cached.get("threads", ""))
        # 静态信息齐全才直接复用; 残缺条目超 TTL 后重新联网补缺, TTL 内先沿用旧值
        # 避免对永久空简介/失效头像的吧在短时间内反复打接口
        if _meta_is_complete(cached) or not _meta_stale(cached):
            return cached
    else:
        cached = {}

    meta = {"fpic": "", "desc": "", "desc_en": "",
            "threads": "", "category": "", "category_en": "", "desc_status": ""}
    # 移动主页为主渠道(主题帖数/分类/头像/口号), 建议接口兜底; 简介取建议 forum_desc, 空则回退移动主页口号 slogan
    mobile = _fetch_mobile_forum(sess, name)
    sug = next((x for x in _suggest_rows(sess, name)
                if x.get("fname") == name), None) or {}
    if mobile.get("avatar"):
        meta["fpic"] = mobile["avatar"]
    if fetch_threads and mobile.get("threads"):
        meta["threads"] = mobile["threads"]
    if mobile.get("category"):
        meta["category"] = mobile["category"]
    if not meta["fpic"]:
        meta["fpic"] = str(sug.get("fpic") or "")
    if fetch_threads and not meta["threads"]:
        meta["threads"] = str(sug.get("thread_num") or "")
    if not meta["category"]:
        c1 = str(sug.get("fclass1") or "")
        c2 = str(sug.get("fclass2") or "")
        meta["category"] = "/".join(x for x in (c1, c2) if x)
    desc = str(sug.get("forum_desc") or "").strip()
    if not desc:
        slogan = str(mobile.get("slogan") or "").strip()
        # 口号退化为吧名(无实质简介)时视为空, 不回填
        if slogan and slogan != name:
            desc = slogan
    hit = bool(mobile or sug)
    if hit:
        # 请求成功: 有文字记 ok, 无文字写哨兵记 empty(区别于获取失败)
        meta["desc_status"] = "ok" if desc else "empty"
        if not desc:
            desc = DESC_EMPTY_OK
    else:
        # 获取失败: 不写哨兵, 保留旧值/空, 状态记 failed
        meta["desc_status"] = "failed"
    meta["desc"] = desc

    # 已从移动主页取到主题帖数, 预填 TTL 内存缓存, 避免短时间内重复请求
    if fetch_threads and meta["threads"]:
        _thread_num_cache[name] = (time.time(), meta["threads"])

    # 仅在确实取到有效信息时回写缓存, 避免把失败空结果固化
    if hit:
        # 合并补缺: 静态字段只补空、已有有效值保留不被覆盖; 帖数易变, 新值非空即刷新
        merged = dict(cached)
        for k in ("fpic", "desc", "desc_en", "threads", "category",
                  "category_en", "desc_status"):
            merged.setdefault(k, "")
        for k in ("fpic", "desc", "desc_en", "category", "category_en"):
            # 自定义描述冻结: keep_desc 时联网简介不回填缓存, 保留本地自定义/旧简介
            if keep_desc and k in ("desc", "desc_en"):
                continue
            if not str(merged.get(k) or "").strip() and str(meta.get(k) or "").strip():
                merged[k] = meta[k]
        # 简介状态随本次联网结果刷新(成功 ok/empty, 失败 failed); 自定义冻结时保留旧状态
        if not keep_desc:
            merged["desc_status"] = meta["desc_status"]
        if fetch_threads and str(meta.get("threads") or "").strip():
            merged["threads"] = meta["threads"]
        merged["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if own_mp:
            mp = load_meta_cache()
            mp[name] = merged
            save_meta_cache(mp)
        else:
            meta_mp[name] = merged
        return merged
    return cached or meta


def ensure_avatar(sess: requests.Session, name: str, fpic: str = "", logger=None,
                  force=False, avatar_mp: dict = None):
    """返回头像本地路径; 命中永久缓存直接复用, 未命中则下载落盘; 失败返回 None。
    force=True 时跳过本地缓存, 联网强制重新下载。

    avatar_mp: 批量场景由调用方一次性读入的头像映射 dict; 传入后查/改走内存对象,
               不再逐吧全量读盘/回写, 由调用方结束时统一 save_avatar_meta; 不传保持独立读写。
    """
    own_mp = avatar_mp is None
    # 自定义头像豁免: 已本地上传的吧直接复用本地文件, 不联网刷新、不被云端直链覆盖
    custom = load_custom_avatar(name)
    if custom:
        return custom
    if own_mp:
        mp = load_avatar_meta()
        info = mp.get(name)
    else:
        mp = avatar_mp
        info = mp.get(name)
    if isinstance(info, dict):
        path = os.path.join(AVATAR_DIR, info.get("file", ""))
        cached = path if os.path.exists(path) and os.path.getsize(path) > 0 else None
    else:
        info, cached = {}, None
    # 映射丢失但本地孤立文件仍在(历史脏数据): 按 md5 文件名探测并补回映射, 避免头像被永久遗弃
    if not cached and name:
        h = hashlib.md5(name.encode("utf-8")).hexdigest()[:12]
        for ext in ("jpg", "png", "gif", "webp"):
            cand = os.path.join(AVATAR_DIR, "%s.%s" % (h, ext))
            if os.path.exists(cand) and os.path.getsize(cand) > 0:
                cached = cand
                if not isinstance(info, dict):
                    info = {}
                info["file"] = os.path.basename(cand)
                mp[name] = info
                break
    if cached and not force and _is_default_avatar_file(cached):
        cached = None  # 旧缓存是默认占位图, 视为无效, 继续联网重新取
    if cached and not force:
        cached_url = info.get("url", "")
        # 无 fpic/无本地记录 url(自愈补回的孤立文件) 或基础路径一致(忽略 tbpicau 时效签名)才复用;
        # 基础路径变更才走下载刷新
        if not cached_url or not fpic or _avatar_url_base(cached_url) == _avatar_url_base(fpic):
            return cached

    url = fpic or fetch_forum_meta(sess, name).get("fpic", "")
    if not url:
        if logger:
            logger.info("[%s] 未获取到头像。", name)
        return cached  # 无新直链: 有旧缓存保留旧图, 无则 None

    old_file = info.get("file", "") if isinstance(info, dict) else ""
    try:
        resp = sess.get(url, timeout=10)
        body = resp.content
        ext = _avatar_ext_from_bytes(body)
        if not ext:
            if logger:
                logger.info("[%s] 头像响应非图片, 保留旧缓存。", name)
            return cached
        if _is_default_avatar_bytes(body):
            # 新图是默认占位图: 已有旧缓存则保留旧图不删; 无旧缓存才视为无头像
            if cached:
                if logger:
                    logger.info("[%s] 新头像为默认占位图, 保留旧缓存。", name)
                return cached
            if logger:
                logger.info("[%s] 头像为默认占位图, 已跳过缓存。", name)
            return None
        os.makedirs(AVATAR_DIR, exist_ok=True)
        path = _avatar_file(name, ext)
        with open(path, "wb") as f:
            f.write(body)
        # 图片格式变化时清理旧扩展名残留的头像文件(同名不同扩展名)
        if old_file and old_file != os.path.basename(path):
            old_path = os.path.join(AVATAR_DIR, old_file)
            try:
                if os.path.exists(old_path):
                    os.remove(old_path)
            except OSError:
                pass
        meta_entry = {
            "file": os.path.basename(path),
            "url": url,
            "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        mp[name] = meta_entry
        if own_mp:
            save_avatar_meta(mp)
        return path
    except Exception as e:
        if logger:
            logger.info("[%s] 头像下载失败: %s, 保留旧缓存。", name, e)
        return cached


# ---------- 云端只读索引: 拉取公开元信息并为本地缺失项补缺 ----------
def _cloud_ssl_context():
    """复用 certifi 根证书构造 TLS 上下文; 缺失时回退系统默认。"""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _valid_cloud_avatar_url(url: str) -> bool:
    """校验头像 URL: 仅允许 https, 且域名落在白名单(直链 CDN 或仓库 raw 镜像)。"""
    if not url or not isinstance(url, str):
        return False
    try:
        pr = urllib.parse.urlparse(url)
    except Exception:
        return False
    if pr.scheme not in ("http", "https"):
        return False
    host = (pr.hostname or "").lower()
    if host == CLOUD_MIRROR_HOST:
        return True
    return any(host == h or host.endswith("." + h) for h in CLOUD_AVATAR_HOSTS)


def _resolve_cloud_avatar_url(value: str) -> str:
    """索引 avatar 字段: 绝对 http(s) 直链原样返回; 仓库内相对路径拼成 raw 绝对地址。"""
    if not value:
        return ""
    value = str(value).strip()
    if value.startswith("http://") or value.startswith("https://"):
        return value
    if value.startswith("/"):
        value = value.lstrip("/")
    return CLOUD_REPO_RAW_BASE + value


def _avatar_url_base(url: str) -> str:
    """头像 URL 归一化: 去掉查询串(含 tbpicau 时效签名), 仅留 scheme/host/path 做一致性比对。

    百度头像直链尾部 `tbpicau` 参数是带时间戳的 CDN 签名, 每次拉取都不同; 若按完整
    字符串比对会误判为换了头像, 导致本地永久缓存被弃用、转而重下可能已失效的旧直链。
    """
    if not url:
        return ""
    try:
        pr = urllib.parse.urlparse(str(url))
        return urllib.parse.urlunparse((pr.scheme, pr.netloc, pr.path, "", "", ""))
    except Exception:
        return str(url or "")


# 记录最近一次云端索引拉取失败的原因(供界面/日志回显), 成功后清空。
_LAST_CLOUD_ERROR = ""

# 进程内索引短期缓存: 同一会话内重复点击"云端补全"免整份重拉; 过期或失败回落重拉。
_cloud_index_cache = {"ts": 0.0, "data": None}
_CLOUD_INDEX_TTL = 1800  # 秒(30 分钟)


def _cloud_http_get(url: str, timeout: int = 10) -> bytes:
    """urllib 拉取公开 URL 字节流, 限大小; 失败抛原始异常。不带任何凭据/Cookie。"""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": HEADERS["User-Agent"],
            "Accept": "application/json",
        },
    )
    body = b""
    with urllib.request.urlopen(req, timeout=timeout, context=_cloud_ssl_context()) as resp:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            body += chunk
            if len(body) > CLOUD_MAX_BYTES:
                raise ValueError("索引响应超过大小上限")
    return body


def _cloud_parse_index(body: bytes, kind: str):
    """按通道类型解析索引字节流并做结构校验; 非法抛 ValueError。"""
    if kind == "api":
        wrapper = json.loads(body.decode("utf-8"))
        content = wrapper.get("content") if isinstance(wrapper, dict) else None
        if not content:
            raise ValueError("API 响应缺少 content 字段")
        body = base64.b64decode(content)
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("forums"), dict):
        raise ValueError("索引结构非法(缺少 forums)")
    return data


def fetch_cloud_index(logger=None, force: bool = False) -> dict:
    """依次尝试多个公开通道拉取云端索引; 任一成功且结构合法即返回。

    同一会话 TTL 内复用进程内缓存, force=True 强制重拉; 全部失败时把各通道原因
    记入 _LAST_CLOUD_ERROR 并返回 None。不带任何凭据/Cookie。
    """
    global _LAST_CLOUD_ERROR
    if not force and _cloud_index_cache["data"] is not None:
        if time.time() - _cloud_index_cache["ts"] < _CLOUD_INDEX_TTL:
            return _cloud_index_cache["data"]
    errors = []
    for name, url, kind in CLOUD_INDEX_SOURCES:
        try:
            body = _cloud_http_get(url)
            data = _cloud_parse_index(body, kind)
            _LAST_CLOUD_ERROR = ""
            _cloud_index_cache["ts"] = time.time()
            _cloud_index_cache["data"] = data
            if logger:
                logger.info("云端索引已通过 %s 通道获取。", name)
            return data
        except Exception as e:
            reason = f"{name}: {type(e).__name__}: {str(e)[:120]}"
            errors.append(reason)
            if logger:
                logger.warning("云端索引 %s 通道失败: %s", name, e)
    _LAST_CLOUD_ERROR = " | ".join(errors)
    return None


def _fetch_cloud_avatar_file(name: str, url: str, logger=None):
    """下载云端头像并落盘, 返回 (本地路径, avatar meta 条目); 不读写 avatar meta 盘,
    供批量并发累积后由调用方统一回写。失败返回 None。"""
    if not _valid_cloud_avatar_url(url):
        if logger:
            logger.info("[%s] 云端头像地址不在白名单, 已跳过。", name)
        return None
    sess = requests.Session()
    sess.trust_env = False  # 云端为公开站点, 忽略本机代理
    try:
        resp = sess.get(url, headers=HEADERS, timeout=10)
        body = resp.content
        ext = _avatar_ext_from_bytes(body)
        if not ext:
            if logger:
                logger.info("[%s] 云端头像响应非图片, 已跳过缓存。", name)
            return None
        if _is_default_avatar_bytes(body):
            if logger:
                logger.info("[%s] 云端头像为默认占位图, 已跳过缓存。", name)
            return None
        os.makedirs(AVATAR_DIR, exist_ok=True)
        path = _avatar_file(name, ext)
        with open(path, "wb") as f:
            f.write(body)
        # 清理同吧名哈希前缀下其他扩展名残留(图片格式漂移), 避免新旧头像文件并存
        h = hashlib.md5(name.encode("utf-8")).hexdigest()[:12]
        keep = os.path.basename(path)
        try:
            for fn in os.listdir(AVATAR_DIR):
                if fn.startswith(h) and fn != keep:
                    stale = os.path.join(AVATAR_DIR, fn)
                    if os.path.isfile(stale):
                        os.remove(stale)
        except OSError:
            pass
        entry = {
            "file": os.path.basename(path),
            "url": url,
            "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        return path, entry
    except Exception as e:
        if logger:
            logger.info("[%s] 云端头像下载失败: %s", name, e)
        return None


def _download_cloud_avatar(name: str, url: str, logger=None):
    """单头像下载落盘并全量回写 avatar meta(兼容旧调用); 成功返回本地路径。"""
    res = _fetch_cloud_avatar_file(name, url, logger)
    if not res:
        return None
    path, entry = res
    mp = load_avatar_meta()
    mp[name] = entry
    save_avatar_meta(mp)
    return path


def fetch_thread_num(sess: requests.Session, name: str, fallback: str = "") -> str:
    """联网取最新主题帖总数; 失败回退 fallback 旧值, 不刷新其余元信息。"""
    v = _fetch_thread_num(sess, name)
    return v if v else fallback


def cloud_avatar_url(name: str) -> str:
    """从云端索引取该吧头像直链(仅头像, 不含描述/帖数/分类); 无索引或地址非法返回空串。"""
    index = fetch_cloud_index()
    if not isinstance(index, dict):
        return ""
    forums = index.get("forums")
    if not isinstance(forums, dict):
        return ""
    entry = forums.get(name)
    if not isinstance(entry, dict):
        return ""
    url = _resolve_cloud_avatar_url(str(entry.get("avatar") or entry.get("fpic") or ""))
    return url if _valid_cloud_avatar_url(url) else ""


def apply_cloud_meta(forums: list, index: dict, logger=None) -> dict:
    """用云端索引为当前列表中本地缺描述/头像的吧补缺。

    - 不覆盖已有本地缓存与用户自定义描述;
    - 描述/分类写入账户隔离的元信息缓存, 头像写入全局头像缓存;
    - 返回统计: {"desc": [吧名...], "avatar": [吧名...]}。
    """
    stats = {"desc": [], "avatar": []}
    if not isinstance(index, dict):
        return stats
    cloud = index.get("forums")
    if not isinstance(cloud, dict):
        return stats

    meta_mp = load_meta_cache()
    # 自定义描述与头像映射循环外一次性读入内存复用, 避免逐吧重复读盘
    desc_map = load_desc_map()
    avatar_mp = load_avatar_meta()
    custom_avatar_map = load_custom_avatar_map()

    def _avatar_cached(name: str) -> bool:
        if _pending_clear:
            return False
        # 本地自定义头像视为已有头像, 不排入云端下载清单
        ci = custom_avatar_map.get(name)
        if isinstance(ci, dict) and ci.get("file"):
            cp = os.path.join(CUSTOM_AVATAR_DIR, ci["file"])
            if os.path.exists(cp) and os.path.getsize(cp) > 0:
                return True
        info = avatar_mp.get(name)
        if not isinstance(info, dict):
            return False
        path = os.path.join(AVATAR_DIR, info.get("file", ""))
        return os.path.exists(path) and os.path.getsize(path) > 0

    avatar_tasks = []  # (吧名, 头像直链, 论坛 dict) 待并发下载清单
    for f in forums:
        if not isinstance(f, dict):
            continue
        name = f.get("name")
        if not name:
            continue
        entry = cloud.get(name)
        if not isinstance(entry, dict):
            continue

        desc = str(entry.get("desc") or "").strip()
        desc_en = str(entry.get("desc_en") or "").strip()
        category = str(entry.get("category") or "").strip()
        category_en = str(entry.get("category_en") or "").strip()
        fpic = str(entry.get("fpic") or "").strip()

        cached = meta_mp.get(name)
        if not isinstance(cached, dict):
            cached = {}

        # 描述补缺: 用户自定义描述优先, 本地已有描述不被云端覆盖
        custom = desc_map.get(name, "")
        if not custom and not str(cached.get("desc") or "").strip() and desc:
            cached.setdefault("fpic", fpic)
            cached["desc"] = desc
            if desc_en:
                cached["desc_en"] = desc_en
            if category:
                cached["category"] = category
            if category_en:
                cached["category_en"] = category_en
            cached.setdefault("threads", "")
            cached["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            meta_mp[name] = cached
            f["desc"] = f["desc"] or desc
            f["desc_en"] = f.get("desc_en") or desc_en
            f["category"] = f.get("category") or category
            f["category_en"] = f.get("category_en") or category_en
            stats["desc"].append(name)

        # 头像补缺: 本地无有效头像缓存才排入下载清单(循环内不串行等待)
        if not _avatar_cached(name):
            avatar_url = _resolve_cloud_avatar_url(
                str(entry.get("avatar") or entry.get("fpic") or ""))
            if avatar_url:
                avatar_tasks.append((name, avatar_url, f))

    # 头像限并发下载, 避免多头像逐个串行等待; avatar meta 累积到内存统一回写,
    # 去掉逐头像全量读盘/写盘
    if avatar_tasks:
        workers = min(4, len(avatar_tasks))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(_fetch_cloud_avatar_file, n, u, logger): (n, u, f)
                       for n, u, f in avatar_tasks}
            for fut in futures:
                name, avatar_url, f = futures[fut]
                res = fut.result()
                if not res:
                    continue
                path, entry = res
                avatar_mp[name] = entry
                # 头像直链同步写入永久元信息缓存, 与本地头像文件一并持久化,
                # 避免下次获取信息时因 fpic 缺失/时效串不一致而重下失效直链
                cached = meta_mp.setdefault(name, {})
                if avatar_url:
                    cached["fpic"] = avatar_url
                cached.setdefault("threads", "")
                cached["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                meta_mp[name] = cached
                f["avatar"] = path
                stats["avatar"].append(name)

    save_meta_cache(meta_mp)
    save_avatar_meta(avatar_mp)
    return stats


# ---------- 自定义描述映射(原始吧名 -> 用户编辑的描述, 永久保存) ----------
def load_desc_map() -> dict:
    return _load_json(_desc_path(), {})


def save_desc_map(mp: dict) -> None:
    _save_json(_desc_path(), mp)


def set_desc(name: str, text: str) -> None:
    mp = load_desc_map()
    text = (text or "").strip()
    if text:
        mp[name] = text
    else:
        mp.pop(name, None)
    save_desc_map(mp)


def load_custom_desc(name: str) -> str:
    return load_desc_map().get(name, "")


def refetch_desc(sess, name: str) -> tuple:
    """强制联网重取单吧简介, 覆盖本地缓存与用户自定义描述。

    返回 (desc, status): status ∈ ok / empty / failed。
    - ok: 取到简介文字; empty: 成功但贴吧侧无简介(写哨兵); failed: 接口未取到页面。
    仅回写简介字段, 不动头像/帖数/分类等其他元信息。
    """
    mobile = _fetch_mobile_forum(sess, name)
    sug = next((x for x in _suggest_rows(sess, name)
                if x.get("fname") == name), None) or {}
    hit = bool(mobile or sug)
    desc = str(sug.get("forum_desc") or "").strip()
    if not desc:
        slogan = str(mobile.get("slogan") or "").strip()
        if slogan and slogan != name:
            desc = slogan
    if not hit:
        return "", "failed"
    status = "ok" if desc else "empty"
    if not desc:
        desc = DESC_EMPTY_OK
    # 覆盖用户自定义输入: 清除 desc_map 中该吧的自定义条目
    set_desc(name, "")
    mp = load_meta_cache()
    entry = mp.setdefault(name, {})
    entry["desc"] = desc
    entry["desc_en"] = ""  # 旧英文翻译随本次重取作废, 留待下次本地化
    entry["desc_status"] = status
    entry["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_meta_cache(mp)
    return desc, status


# ---------- 列表排序(原始吧名顺序, 永久保存) ----------
def load_order() -> list:
    if not os.path.exists(_order_path()):
        return []
    try:
        with open(_order_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return [str(x) for x in data] if isinstance(data, list) else []
    except Exception:
        return []


def save_order(order: list) -> None:
    _save_json(_order_path(), list(order))


# ---------- 隐藏吧(仍签到、不进日志、不参与新帖运算; 沉底仅排序规则, 不写排序缓存) ----------
def load_hidden() -> dict:
    return _load_json(_hidden_path(), {})


def save_hidden(mp: dict) -> None:
    _save_json(_hidden_path(), mp, guard=True)


def is_hidden(name: str) -> bool:
    return bool(load_hidden().get(name))


def set_hidden(name: str, hidden: bool) -> None:
    mp = load_hidden()
    if hidden:
        mp[name] = True
    else:
        mp.pop(name, None)
    save_hidden(mp)


# 各等级累计所需经验阈值(升到该等级至少需要的经验值), 取自贴吧等级对照表
LEVEL_EXP = {
    1: 1, 2: 5, 3: 15, 4: 30, 5: 50, 6: 100, 7: 200, 8: 500, 9: 1000,
    10: 2000, 11: 3000, 12: 6000, 13: 10000, 14: 18000, 15: 30000,
    16: 60000, 17: 100000, 18: 300000,
}


def next_level_exp(level) -> str:
    """下一级所需累计经验; 满级或等级缺失返回空串。"""
    try:
        lv = int(level)
    except (TypeError, ValueError):
        return ""
    return str(LEVEL_EXP.get(lv + 1, ""))


def format_exp_progress(level, exp) -> str:
    """经验进度文本, 如 7/15; 分母不可得时保留分子。"""
    exp = str(exp or "").strip()
    nxt = next_level_exp(level)
    if nxt:
        return "%s/%s" % (exp or "?", nxt)
    return exp or "-"


# 等级四档配色(对照贴吧头衔徽章): 1-3 绿, 4-9 蓝, 10-15 橙黄, 16-18 红橙
LEVEL_COLORS = {
    "green": "#43b581",
    "blue": "#4a90e2",
    "orange": "#f5a623",
    "red": "#ef6c35",
}


def level_color(level) -> str:
    """按等级返回对应配色; 等级缺失返回空串。"""
    try:
        lv = int(str(level).strip())
    except (TypeError, ValueError):
        return ""
    if lv <= 3:
        return LEVEL_COLORS["green"]
    if lv <= 9:
        return LEVEL_COLORS["blue"]
    if lv <= 15:
        return LEVEL_COLORS["orange"]
    return LEVEL_COLORS["red"]


TBS_URL = "https://tieba.baidu.com/dc/common/tbs"
LIKE_LIST_URL = "https://tieba.baidu.com/f/like/mylike"
SIGN_PC_URL = "https://tieba.baidu.com/sign/add"
SIGN_MOBILE_URL = "https://c.tieba.baidu.com/c/c/forum/sign"
SUGGESTION_URL = "https://tieba.baidu.com/suggestion"
MOBILE_FORUM_URL = "https://tieba.baidu.com/mo/q/forum"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://tieba.baidu.com/",
}

# ---------- 云端只读索引(公开头像/描述兜底; 客户端只下载, 不上报任何本机信息) ----------
CLOUD_REPO_OWNER = "Jmjbi"
CLOUD_REPO_NAME = "tieba-sign"
CLOUD_REPO_BRANCH = "main"
CLOUD_INDEX_PATH = "data/meta_index.json"
CLOUD_INDEX_URL = (
    f"https://raw.githubusercontent.com/{CLOUD_REPO_OWNER}/{CLOUD_REPO_NAME}/"
    f"{CLOUD_REPO_BRANCH}/{CLOUD_INDEX_PATH}"
)
CLOUD_REPO_RAW_BASE = (
    f"https://raw.githubusercontent.com/{CLOUD_REPO_OWNER}/{CLOUD_REPO_NAME}/"
    f"{CLOUD_REPO_BRANCH}/"
)
# 索引拉取多通道兜底: 主 raw -> jsdelivr 公共 CDN -> GitHub API contents(匿名, base64)。
# kind=json 直接解析响应体; kind=api 解析 contents JSON 并取 base64 content 字段。
CLOUD_INDEX_SOURCES = [
    ("raw", CLOUD_INDEX_URL, "json"),
    ("jsdelivr",
     f"https://cdn.jsdelivr.net/gh/{CLOUD_REPO_OWNER}/{CLOUD_REPO_NAME}@"
     f"{CLOUD_REPO_BRANCH}/{CLOUD_INDEX_PATH}", "json"),
    ("api",
     f"https://api.github.com/repos/{CLOUD_REPO_OWNER}/{CLOUD_REPO_NAME}/"
     f"contents/{CLOUD_INDEX_PATH}?ref={CLOUD_REPO_BRANCH}", "api"),
]
# 索引响应大小上限(2MB), 防止异常大文件拖垮内存
CLOUD_MAX_BYTES = 2 * 1024 * 1024
# 头像直链允许的域名后缀(白名单); 镜像头像走 raw.githubusercontent.com
CLOUD_AVATAR_HOSTS = (
    "tieba.baidu.com", "c.tieba.baidu.com", "tiebapic.baidu.com",
    "imgsrc.baidu.com", "hiphotos.baidu.com",
    "gimg0.baidu.com", "gimg1.baidu.com", "gimg2.baidu.com", "gimg3.baidu.com",
    "imgsa.baidu.com", "bcebos.com",
)
CLOUD_MIRROR_HOST = "raw.githubusercontent.com"

# 命中这些关键词时判定为风控/验证码, 中止后续批量签到
RISK_KEYWORDS = ("验证码", "captcha", "频繁", "稍后再试", "操作过快", "太快")

# 命中这些关键词时判定为今日已签到(重复签到), 计入"已签到"而非失败
SIGNED_KEYWORDS = ("已经签过", "已签到", "签过了", "今日已签", "already signed")


def _new_file_logger(name: str, path: str, stream: bool = False) -> logging.Logger:
    """构造写文件的 logger; stream=True 时附加 stdout 输出通道。"""
    os.makedirs(LOG_DIR, exist_ok=True)
    lg = logging.getLogger(name)
    lg.setLevel(logging.INFO)
    lg.handlers.clear()
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = logging.FileHandler(path, encoding="utf-8")
    fh.setFormatter(fmt)
    lg.addHandler(fh)
    if stream:
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(fmt)
        lg.addHandler(ch)
    return lg


def setup_logger() -> logging.Logger:
    log_path = os.path.join(
        LOG_DIR, "sign_%s.log" % datetime.now().strftime("%Y%m%d_%H%M%S")
    )
    logger = _new_file_logger("tieba_sign", log_path, stream=True)
    logger.info("日志文件: %s", log_path)
    return logger


def make_file_logger(tag: str = "sign") -> tuple:
    """创建仅写文件的轻量 logger(供 GUI 签到落盘逐条/总耗时)。

    返回 (logger, path); logging 模块线程安全, 可在 Worker 线程内调用。
    """
    path = os.path.join(LOG_DIR, "%s_%s.log" % (
        tag, datetime.now().strftime("%Y%m%d_%H%M%S")))
    lg = _new_file_logger("tieba_sign_file_%s" % os.path.basename(path), path)
    return lg, path


def account_id(bduss: str) -> str:
    """由 BDUSS 派生稳定账户 id。"""
    return hashlib.md5((bduss or "").encode("utf-8")).hexdigest()[:8]


def _read_raw() -> dict:
    if not os.path.exists(CONFIG_PATH):
        raw = {}
        if os.path.exists(EXAMPLE_PATH):
            try:
                with open(EXAMPLE_PATH, "r", encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception:
                raw = {}
        raw.setdefault("mode", "all")
        raw.setdefault("target_list", [])
        raw.setdefault("exclude_list", [])
        raw.setdefault("min_delay", B_AGGRESSIVE_DELAY[0])
        raw.setdefault("max_delay", B_AGGRESSIVE_DELAY[1])
        raw.setdefault("sign_api", "mobile")
        raw.setdefault("scheme", "C")
        raw.setdefault("concurrency", C_CONCURRENCY)
        _write_raw(raw)
        return raw
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_raw(raw: dict) -> None:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_accounts():
    """返回 (accounts, current_id, raw)。自动迁移旧顶层凭据为首个账户。"""
    raw = _read_raw()
    accounts = raw.get("accounts")
    if not isinstance(accounts, list):
        accounts = []

    if not accounts and (raw.get("BDUSS") or raw.get("STOKEN")):
        aid = account_id(raw.get("BDUSS", ""))
        accounts = [{
            "id": aid,
            "label": "账户1",
            "BDUSS": raw.get("BDUSS", ""),
            "STOKEN": raw.get("STOKEN", ""),
        }]
        raw["accounts"] = accounts
        raw["current"] = aid
        _write_raw(raw)

    current = raw.get("current")
    if not any(a.get("id") == current for a in accounts):
        current = accounts[0]["id"] if accounts else ""
        raw["current"] = current
        _write_raw(raw)
    return accounts, current, raw


def save_accounts(accounts: list, current_id: str) -> None:
    raw = _read_raw()
    raw["accounts"] = accounts
    raw["current"] = current_id
    _write_raw(raw)


def add_account(bduss: str, stoken: str, label: str = "", cookies: dict = None) -> str:
    """新增或更新账户, 返回账户 id; 同 BDUSS 视为同一账户。cookies 为其他登录态 Cookie。"""
    accounts, _, _ = load_accounts()
    aid = account_id(bduss)
    cookies = cookies or {}
    for a in accounts:
        if a.get("id") == aid:
            a["BDUSS"] = bduss
            a["STOKEN"] = stoken
            if label:
                a["label"] = label
            if cookies:
                a["cookies"] = cookies
            save_accounts(accounts, aid)
            return aid
    label = label or ("账户%d" % (len(accounts) + 1))
    accounts.append({"id": aid, "label": label, "BDUSS": bduss,
                      "STOKEN": stoken, "cookies": cookies})
    save_accounts(accounts, aid)
    return aid


def rename_account(aid: str, label: str) -> None:
    """更新账户备注名; 去除首尾空白, 允许清空。"""
    accounts, current, _ = load_accounts()
    for a in accounts:
        if a.get("id") == aid:
            a["label"] = label.strip()
            break
    save_accounts(accounts, current)


def reimport_account(old_aid: str, bduss: str, stoken: str,
                     label: str = "", cookies: dict = None) -> tuple:
    """用新登录态覆盖指定账户条目（无需先删除再添加）。

    返回 (ok, new_aid, err_key, arg)。失败时 err_key 为界面文案键, arg 为占位参数;
    成功 err_key 为空。
    - 保留原备注名，除非传入非空 label；
    - 新旧 id 不同时，把旧隔离缓存目录迁移到新 id；
    - 新 id 已被另一条目占用则拒绝，避免重复账户。
    """
    accounts, current, _ = load_accounts()
    old = next((a for a in accounts if a.get("id") == old_aid), None)
    if old is None:
        return False, old_aid, "ri_not_found", ""
    if not bduss:
        return False, old_aid, "ri_empty_bduss", ""

    new_aid = account_id(bduss)
    cookies = cookies or {}

    if new_aid != old_aid:
        dup = next((a for a in accounts if a.get("id") == new_aid), None)
        if dup is not None:
            return False, old_aid, "ri_dup", (
                dup.get("label") or new_aid[:6])
        old_dir = os.path.join(ACCOUNTS_DIR, old_aid)
        new_dir = os.path.join(ACCOUNTS_DIR, new_aid)
        if os.path.isdir(old_dir) and not os.path.isdir(new_dir):
            try:
                shutil.move(old_dir, new_dir)
            except Exception:
                pass
        elif os.path.isdir(old_dir) and os.path.isdir(new_dir):
            # 新目录已存在(重复账户已在上一步拦截, 此处为孤儿残留): 旧目录无归属, 清理
            try:
                shutil.rmtree(old_dir, ignore_errors=True)
            except Exception:
                pass

    old["id"] = new_aid
    old["BDUSS"] = bduss
    old["STOKEN"] = stoken
    old["cookies"] = cookies
    if label:
        old["label"] = label.strip()
    if current == old_aid:
        current = new_aid
    save_accounts(accounts, current)
    return True, new_aid, "", ""


def delete_account(aid: str) -> str:
    """删除指定账户及其隔离缓存目录; 返回删除后的当前账户 id(可能为空)。"""
    accounts, current, _ = load_accounts()
    accounts = [a for a in accounts if a.get("id") != aid]
    if current == aid:
        current = accounts[0]["id"] if accounts else ""
    save_accounts(accounts, current)

    acc_dir = os.path.join(ACCOUNTS_DIR, aid)
    if os.path.isdir(acc_dir):
        try:
            shutil.rmtree(acc_dir)
        except Exception:
            pass
    return current


def move_account(aid: str, mode: str) -> None:
    """调整账户在列表中的排序: up/down/top/bottom; 顺序持久化到 accounts 数组。"""
    accounts, current, _ = load_accounts()
    idx = next((i for i, a in enumerate(accounts) if a.get("id") == aid), -1)
    if idx < 0:
        return
    n = len(accounts)
    if mode == "top":
        new = 0
    elif mode == "bottom":
        new = n - 1
    elif mode == "up":
        new = max(0, idx - 1)
    elif mode == "down":
        new = min(n - 1, idx + 1)
    else:
        return
    if new == idx:
        return
    item = accounts.pop(idx)
    accounts.insert(new, item)
    save_accounts(accounts, current)


def get_auto_sign() -> bool:
    """是否开启启动后自动签到(持久化于 config.json 的 auto_sign 字段)。"""
    return bool(_read_raw().get("auto_sign", False))


def set_auto_sign(flag: bool) -> None:
    raw = _read_raw()
    raw["auto_sign"] = bool(flag)
    _write_raw(raw)


def get_sound_enabled() -> bool:
    """操作音效开关(持久化于 config.json 的 sound 字段), 缺省关闭(音效仅源码保留, 不实装)。"""
    return bool(_read_raw().get("sound", False))


def set_sound_enabled(flag: bool) -> None:
    raw = _read_raw()
    raw["sound"] = bool(flag)
    _write_raw(raw)


def get_scheme_cfg() -> tuple:
    """读取当前签到方案 (scheme, concurrency); scheme ∈ B/C, concurrency 1-8。"""
    raw = _read_raw()
    scheme = "C" if str(raw.get("scheme", "C")).upper() == "C" else "B"
    return scheme, _norm_concurrency(raw.get("concurrency"))


def set_scheme_cfg(scheme: str, concurrency) -> None:
    """持久化签到方案; C 档记录并发数, B 串行后备档不写并发。"""
    raw = _read_raw()
    raw["scheme"] = "C" if str(scheme).upper() == "C" else "B"
    if raw["scheme"] == "C":
        raw["concurrency"] = _norm_concurrency(concurrency)
    _write_raw(raw)


def get_last_update_check() -> str:
    """上次启动自动检查更新的日期(YYYY-MM-DD), 未检查过返回空串。"""
    return str(_read_raw().get("last_update_check", "") or "")


def set_last_update_check(date_str: str) -> None:
    raw = _read_raw()
    raw["last_update_check"] = date_str
    _write_raw(raw)


def get_lang() -> str:
    """界面语言: "zh"(默认) / "en"; 非法值回落 zh。打包固化时以 FIXED_LANG 为准。"""
    if FIXED_LANG in ("zh", "en"):
        return FIXED_LANG
    v = str(_read_raw().get("lang", "zh") or "zh").strip().lower()
    return v if v in ("zh", "en") else "zh"


def load_config() -> dict:
    """扁平配置: 运行参数 + 当前账户凭据(兼容旧调用)。"""
    raw = _read_raw()
    accounts, current, _ = load_accounts()
    acc = None
    for a in accounts:
        if a.get("id") == current:
            acc = a
            break
    if acc is None and accounts:
        acc = accounts[0]
    set_current_account(acc["id"] if acc else "default")
    _migrate_legacy_caches(acc["id"] if acc else "")
    return {
        "mode": raw.get("mode", "all"),
        "target_list": raw.get("target_list", []),
        "exclude_list": raw.get("exclude_list", []),
        "min_delay": raw.get("min_delay", B_AGGRESSIVE_DELAY[0]),
        "max_delay": raw.get("max_delay", B_AGGRESSIVE_DELAY[1]),
        "sign_api": raw.get("sign_api", "mobile"),
        "scheme": "C" if str(raw.get("scheme", "C")).upper() == "C" else "B",
        "concurrency": _norm_concurrency(raw.get("concurrency")),
        "BDUSS": acc.get("BDUSS", "") if acc else "",
        "STOKEN": acc.get("STOKEN", "") if acc else "",
        "account_id": acc.get("id", "") if acc else "",
        "account_label": acc.get("label", "") if acc else "",
        "cookies": acc.get("cookies", {}) if acc else {},
    }


def check_credentials(cfg: dict, logger: logging.Logger) -> None:
    if not cfg.get("BDUSS"):
        logger.error("config.json 中 BDUSS 为空, 请先从浏览器 Cookie 中提取填入。")
        sys.exit(1)
    if cfg["mode"] in ("all", "blocklist") and not cfg.get("STOKEN"):
        logger.warning("STOKEN 为空, 拉取关注列表可能失败; 清单模式(list)不受影响。")


# 出现这些域名说明被跳转回登录鉴权页(网页会话不完整/失效)
LOGIN_HOSTS = ("passport.baidu.com", "wappass.baidu.com")


def _redirected_to_login(resp: requests.Response) -> bool:
    """判断响应是否在重定向链中落到百度登录鉴权页。"""
    chain = [resp.url] + [h.headers.get("Location", "") for h in resp.history]
    return any(host in u for u in chain for host in LOGIN_HOSTS)


def build_session(cfg: dict) -> requests.Session:
    sess = requests.Session()
    # 贴吧为国内站点, 直连; 忽略系统/环境变量代理, 避免本机代理未运行时 10061 拒绝
    sess.trust_env = False
    # 限制跟随重定向次数, 防止鉴权失败在登录页↔首页间死循环到 30 次上限
    sess.max_redirects = 5
    sess.headers.update(HEADERS)
    cookies = {"BDUSS": cfg["BDUSS"]}
    if cfg.get("STOKEN"):
        cookies["STOKEN"] = cfg["STOKEN"]
    # 导入时保存的其他登录态 Cookie 一并注入(网页页鉴权需要完整会话)
    for k, v in (cfg.get("cookies") or {}).items():
        if k and v and k not in ("BDUSS", "STOKEN"):
            cookies[k] = v
    sess.cookies.update(cookies)
    return sess


def fetch_tbs(sess: requests.Session, logger: logging.Logger) -> str:
    resp = sess.get(TBS_URL, timeout=10)
    data = resp.json()
    if int(data.get("is_login", 0)) != 1:
        logger.error("登录态失效: BDUSS/STOKEN 可能已过期, 请重新提取 Cookie。返回: %s", data)
        sys.exit(1)
    tbs = data.get("tbs", "")
    if not tbs:
        logger.error("未获取到 tbs 令牌, 返回: %s", data)
        sys.exit(1)
    logger.info("登录态校验通过, tbs 已获取。")
    return tbs


def _clean_text(s: str) -> str:
    s = html.unescape(s or "")
    return re.sub(r"<[^>]+>", "", s).strip()


def fetch_followed(sess: requests.Session, logger: logging.Logger,
                   lang: str = "zh") -> list:
    """分页拉取"我关注的吧"。

    返回 [{"name": 吧名, "avatar": "", "exp": 经验值, "level": 等级,
           "title": 等级称号}]。经验/等级取自关注列表表格(cur_exp / 等级徽章)。
    """
    forums = []
    seen = set()
    page = 1

    row_re = re.compile(r"<tr>(.*?)</tr>", re.S)
    name_title_re = re.compile(
        r'<a[^>]*href="/f\?kw=[^"]*"[^>]*title="([^"]*)"[^>]*>')
    name_text_re = re.compile(
        r'<a[^>]*href="/f\?kw=[^"]*"[^>]*>(.*?)</a>', re.S)
    exp_re = re.compile(r'class="cur_exp"[^>]*>([^<]*)<')
    lv_re = re.compile(r'like_badge_lv">([^<]*)<')
    title_re = re.compile(r'like_badge_title">([^<]*)<')

    def _group(pattern, row, idx=1):
        m = pattern.search(row)
        return _clean_text(m.group(idx)) if m else ""

    skipped_empty = 0
    while True:
        resp = sess.get(LIKE_LIST_URL, params={"pn": page}, timeout=10)
        if _redirected_to_login(resp):
            raise RuntimeError("登录会话不完整或已失效：关注列表被跳转至登录页，请在「管理账户」重新登录导入。")
        resp.encoding = resp.apparent_encoding or "utf-8"
        rows = row_re.findall(resp.text)
        if not rows:
            break
        page_added = 0
        for row in rows:
            name = _group(name_title_re, row) or _group(name_text_re, row)
            if not name:
                skipped_empty += 1
                continue
            if name in seen:
                continue
            seen.add(name)
            forums.append({
                "name": name,
                "avatar": "",
                "exp": _group(exp_re, row),
                "level": _group(lv_re, row),
                "title": _group(title_re, row),
            })
            page_added += 1
        if page_added == 0:
            break
        page += 1
        if page > 50:  # 分页保护, 防止异常死循环
            break
    if not forums and skipped_empty and logger:
        logger.warning("关注列表未解析到吧名(跳过 %d 行), 页面结构可能已变化或登录态异常。", skipped_empty)
    if lang == "en":
        logger.info("Fetched %d followed forums.", len(forums))
    else:
        logger.info("共拉取到关注贴吧 %d 个。", len(forums))
    return forums


def pick_targets(cfg: dict, followed: list, logger: logging.Logger) -> list:
    mode = cfg["mode"]
    exclude = set(cfg.get("exclude_list", []))

    if mode == "list":
        targets = [kw.strip() for kw in cfg.get("target_list", []) if kw.strip()]
        if not targets:
            logger.error("mode=list 但 target_list 为空, 请在配置中填写吧名。")
            sys.exit(1)
    elif mode in ("all", "blocklist"):
        targets = [kw for kw in followed if kw not in exclude]
    else:
        logger.error("未知 mode: %s (可选 all / list / blocklist)", mode)
        sys.exit(1)

    # 去重保序
    seen = set()
    ordered = []
    for kw in targets:
        if kw not in seen:
            seen.add(kw)
            ordered.append(kw)
    logger.info("本次待签到 %d 个 (模式: %s)。", len(ordered), mode)
    return ordered


def _parse_sign_result(data: dict) -> tuple:
    """返回 (status, message, risk, info)。

    status: success / signed / failed; info 为成功响应的 user_info 明细。
    移动端(c/c/forum/sign)字段: user_info / error_code / error_msg;
    PC 端(sign/add)字段: data / no / error。两套字段在此归一到同一事件集。
    user_info 可用键: sign_bonus_point(本次增量), cont_sign_num(连续签到),
    total_sign_num(累计签到), user_sign_rank(排名)。
    """
    if not isinstance(data, dict):
        return "failed", "返回内容无法解析: %s" % str(data)[:120], False, {}

    # 归一提取 user_info: 顶层 user_info, 或 PC data 子对象内的 user_info
    user_info = data.get("user_info")
    inner = data.get("data") if isinstance(data.get("data"), dict) else {}
    if not user_info and isinstance(inner, dict):
        user_info = inner.get("user_info")

    # 归一提取错误码/文案: 兼容 mobile(error_code/error_msg)、
    # PC(no/error) 以及 error 子对象内嵌套的同名键
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    raw_code = data.get("error_code")
    if raw_code is None:
        raw_code = data.get("no")
    if raw_code is None:
        raw_code = err.get("error_code")
    error_code = "" if raw_code is None else str(raw_code)

    raw_msg = data.get("error_msg")
    if raw_msg is None:
        raw_msg = data.get("error")
    if raw_msg is None:
        raw_msg = err.get("error_msg")
    error_msg = str(raw_msg or "未知错误")

    # 风控关键词命中(后续风控判定与兜底风险标记复用同一结果)
    risk_hit = any(k in error_msg for k in RISK_KEYWORDS)

    # 1) 本次签到成功: 有 user_info, 或 PC 返回 no=0
    if user_info or error_code == "0":
        return "success", "签到成功", False, user_info or {}

    # 2) 今日已签到/重复签到: mobile 160002、PC 1101, 或文案命中已签到关键词
    if error_code in ("160002", "1101") or any(k in error_msg for k in SIGNED_KEYWORDS):
        return "signed", "今日已签到", False, {}

    # 3) 风控/限频: mobile 340011、PC 1102, 或文案命中风控关键词; 中止批量签到
    if error_code in ("340011", "1102") or risk_hit:
        return "failed", "error_code=%s %s" % (error_code, error_msg), True, {}

    # 4) 其他真实失败: 目录异常/未加入或等级不够/未知码等
    return "failed", "error_code=%s %s" % (error_code or "-", error_msg), risk_hit, {}


def sign_mobile(sess: requests.Session, tbs: str, kw: str) -> dict:
    sign_str = "kw=%stbs=%stiebaclient!!!" % (kw, tbs)
    sign = hashlib.md5(sign_str.encode("utf-8")).hexdigest()
    payload = {"kw": kw, "tbs": tbs, "sign": sign}
    resp = sess.post(SIGN_MOBILE_URL, data=payload, timeout=10)
    try:
        return resp.json()
    except ValueError:
        return {"error_msg": "非 JSON 响应: %s" % resp.text[:120]}


def sign_pc(sess: requests.Session, tbs: str, kw: str) -> dict:
    payload = {"kw": kw, "tbs": tbs}
    resp = sess.post(SIGN_PC_URL, data=payload, timeout=10)
    try:
        return resp.json()
    except ValueError:
        return {"error_msg": "非 JSON 响应: %s" % resp.text[:120]}


def do_sign(sess: requests.Session, cfg: dict, tbs: str, kw: str,
            logger: logging.Logger, lang: str = "zh"):
    """返回 (status, message, risk, info)。"""
    last_data = None
    if cfg.get("sign_api", "mobile") == "mobile":
        try:
            last_data = sign_mobile(sess, tbs, kw)
            status, msg, risk, info = _parse_sign_result(last_data)
            if status != "failed":
                return status, msg, risk, info
            # 移动接口失败 -> 回退 PC 接口
            if lang == "en":
                logger.info("[%s] Mobile API failed; falling back to PC.", kw)
            else:
                logger.info("[%s] 移动接口未成功, 回退 PC 接口。", kw)
        except requests.RequestException as e:
            if lang == "en":
                logger.info("[%s] Mobile API request error: %s; falling back to PC.", kw, e)
            else:
                logger.info("[%s] 移动接口请求异常: %s, 回退 PC 接口。", kw, e)

    try:
        last_data = sign_pc(sess, tbs, kw)
        return _parse_sign_result(last_data)
    except requests.RequestException as e:
        return "failed", "请求异常: %s" % e, False, {}


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    run_t0 = time.perf_counter()
    cfg = load_config()
    logger = setup_logger()
    check_credentials(cfg, logger)

    sess = build_session(cfg)
    tbs = fetch_tbs(sess, logger)

    followed_raw = fetch_followed(sess, logger) if cfg["mode"] in ("all", "blocklist") else []
    followed = [f["name"] for f in followed_raw]
    targets = pick_targets(cfg, followed, logger)

    stats = {"success": 0, "signed": 0, "failed": 0}
    failures = []
    risk_aborted = False

    for idx, kw in enumerate(targets, start=1):
        logger.info("(%d/%d) 正在签到: %s", idx, len(targets), kw)
        t1 = time.perf_counter()
        try:
            status, msg, risk, info = do_sign(sess, cfg, tbs, kw, logger)
        except SystemExit:
            raise
        except Exception as e:  # 单吧异常不中断整体
            status, msg, risk, info = "failed", "未捕获异常: %s" % e, False, {}
        elapsed_ms = (time.perf_counter() - t1) * 1000

        stats[status] = stats.get(status, 0) + 1
        if status == "failed":
            failures.append((kw, msg))
        logger.info("[%s] -> %s (%.0f ms)", kw, msg, elapsed_ms)

        if risk:
            logger.warning("触发风控/验证码, 为保护账号中止后续签到。请人工处理后再运行。")
            risk_aborted = True
            break

        if idx < len(targets):
            delay = random.uniform(cfg["min_delay"], cfg["max_delay"])
            time.sleep(delay)

    total_wall = (time.perf_counter() - run_t0) * 1000
    logger.info("=" * 40)
    logger.info("端到端总耗时: %.2f s (含登录校验 / 拉列表 / 签到全程)", total_wall / 1000)
    logger.info("签到完成: 成功 %d, 已签到 %d, 失败 %d。",
                stats["success"], stats["signed"], stats["failed"])
    if failures:
        logger.info("失败明细:")
        for kw, msg in failures:
            logger.info("  - %s: %s", kw, msg)
    if risk_aborted:
        logger.warning("本次因风控中止, 未完成全部贴吧签到。")


if __name__ == "__main__":
    main()
