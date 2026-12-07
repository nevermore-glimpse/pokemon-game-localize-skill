# -*- coding: utf-8 -*-
"""公共工具：路径、状态、语言识别、术语表初始化。

技能目录布局：
    <skill>/pkmn.py            启动器（自动用 runtime/python）
    <skill>/lib/               随技能分发的工具本体 + 资源
    <skill>/scripts/           本文件所在目录（技能自己的命令行）
    <game>/.pkmn_localize/     每个游戏的独立状态 / 术语表 / 角色卡 / 报告
"""
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
LIB_DIR = os.path.join(SKILL_DIR, "lib")
STATE_DIR_NAME = ".pkmn_localize"
TARGET_LANG = "简体中文"

if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import config  # noqa: E402
import term_extract  # noqa: E402
import term_pairs  # noqa: E402
import processor  # noqa: E402
import bridge  # noqa: E402


# ================================================================
# 基础 IO
# ================================================================
def log(msg=""):
    print(msg, flush=True)


def die(msg, code=2):
    print("✘ " + msg, file=sys.stderr, flush=True)
    raise SystemExit(code)


def json_read(path, default=None):
    if not path or not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def json_write(path, data):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def read_text(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    return raw.decode("utf-8", "replace")


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def backup_file(path, tag=""):
    """复制一份带时间戳的备份，返回备份路径（只备份一次同一秒同名）。"""
    if not os.path.isfile(path):
        return ""
    d = os.path.join(os.path.dirname(path), "backup_pkmn")
    os.makedirs(d, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(path))
    name = "%s.%s%s%s" % (stem, time.strftime("%Y%m%d-%H%M%S"),
                          ("." + tag) if tag else "", ext + ".bak")
    dst = os.path.join(d, name)
    shutil.copyfile(path, dst)
    return dst


# ================================================================
# 游戏目录 / 状态
# ================================================================
def resolve_game(arg):
    """把「游戏目录 / 游戏 exe / 当前目录」统一成游戏根目录。"""
    p = os.path.abspath(arg or os.getcwd())
    if os.path.isfile(p) and p.lower().endswith(".exe"):
        p = os.path.dirname(p)
    if not os.path.isdir(p):
        die("目录不存在：%s" % p)
    if not os.path.isdir(os.path.join(p, "Data")):
        # 用户给的是压缩包解出来的上层目录：向下找唯一一个含 Data 的子目录
        cands = []
        try:
            for name in os.listdir(p):
                q = os.path.join(p, name)
                if os.path.isdir(q) and os.path.isdir(os.path.join(q, "Data")):
                    cands.append(q)
        except OSError:
            pass
        if len(cands) == 1:
            p = cands[0]
        else:
            # 允许往上找一层（用户常把技能目录设在游戏子目录里）
            cur = p
            for _ in range(3):
                cur = os.path.dirname(cur)
                if os.path.isdir(os.path.join(cur, "Data")):
                    p = cur
                    break
            else:
                die("这里没有 Data 文件夹，请把游戏根目录（含 Game.exe / Data）"
                    "作为工作区或传给 --game：%s" % p)
    return p


def state_dir(game):
    d = os.path.join(game, STATE_DIR_NAME)
    try:
        os.makedirs(d, exist_ok=True)
    except OSError as e:
        die("没有写入权限，无法在游戏目录建状态文件夹：%s\n  （%s）" % (d, e))
    return d


def state_path(game):
    return os.path.join(state_dir(game), "state.json")


# ---------------------------------------------------------------
# 临时文件
# ---------------------------------------------------------------
_TEMP_DIRS = {}
_TEMP_MARK = ".pkmn_temp"


def temp_dir(game, create=True):
    """取本技能专用临时目录。

    规则：优先 `<工作目录>/temp`；如果 temp 已存在且不是本技能建的，
    改用 temp1；temp1 也被占用就用 temp2……绝不覆盖/改名已有目录。
    目录里放一个 `.pkmn_temp` 标记，下次直接复用。
    """
    game = os.path.abspath(game)
    if game in _TEMP_DIRS:
        return _TEMP_DIRS[game]
    n = 0
    while n < 100:
        name = "temp" if n == 0 else "temp%d" % n
        p = os.path.join(game, name)
        if os.path.isdir(p):
            if os.path.isfile(os.path.join(p, _TEMP_MARK)):
                _TEMP_DIRS[game] = p
                return p
            n += 1
            continue
        if os.path.exists(p):
            n += 1
            continue
        if not create:
            return p
        try:
            os.makedirs(p, exist_ok=True)
            with open(os.path.join(p, _TEMP_MARK), "w",
                      encoding="utf-8") as f:
                f.write("pokemon-game-localize temp dir\n")
        except OSError:
            n += 1
            continue
        _TEMP_DIRS[game] = p
        return p
    die("工作目录下找不到可用的 temp 目录：%s" % game)


def temp_subdir(game, *parts):
    p = os.path.join(temp_dir(game), *parts)
    os.makedirs(p, exist_ok=True)
    return p


def load_state(game):
    return json_read(state_path(game), {}) or {}


def save_state(game, state):
    json_write(state_path(game), state)


def reports_dir(game, create=True):
    d = os.path.join(state_dir(game), "reports")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def batches_dir(game, create=True):
    d = os.path.join(state_dir(game), "batches")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


# ================================================================
# 运行时初始化（每个游戏一份术语表）
# ================================================================
def init_runtime(game, src_lang=None, quiet=True):
    """把工具切换到「这个游戏」的上下文，返回 state。

    · 每个游戏有自己的 term_dict.py（默认从技能内置副本播种），
      不会把 A 游戏的术语带进 B 游戏；
    · 源语言可显式指定，否则按文本自动识别；
    · 目标语言固定简体中文。
    """
    game = resolve_game(game)
    sd = state_dir(game)
    st = load_state(game)

    seed = os.path.join(LIB_DIR, "term_dict.py")
    term_file = os.path.join(sd, "term_dict.py")
    if not os.path.isfile(term_file):
        shutil.copyfile(seed, term_file)
    config.TERM_FILE = term_file

    lang = ""
    dirs = text_dirs(game)
    if src_lang:
        st["lang_locked"] = True
        lang = src_lang
    elif st.get("lang_locked") and st.get("source_lang"):
        lang = st["source_lang"]
    else:
        # 还没提取文本时猜不出来；以后每次启动都按现有文本重猜
        lang = guess_source_lang(dirs) or st.get("source_lang") or "英文"
    config.SOURCE_LANG = lang
    config.TARGET_LANG = TARGET_LANG
    config.ASK_LANG_EACH_TIME = False
    bridge.set_sinks(None, None, None)
    bridge.reset_cancel()

    try:
        processor.load_terms(force=True)
    except Exception:
        pass

    st["game"] = game
    st["source_lang"] = lang
    st["target_lang"] = TARGET_LANG
    if dirs:
        st["text_dirs"] = dirs
    save_state(game, st)
    return st


# ================================================================
# 文本目录 / 文件
# ================================================================
_TRANSLATED_SUFFIXES = ("_translated.txt", "_report.txt")


def text_dirs(game):
    """返回本游戏提取出来的文本目录（按 scheme 与语言片段推断）。"""
    import intl_text as IT
    import game_scripts as GS

    try:
        scheme = IT.detect_scheme(game)
    except Exception:
        scheme = {}
    frag = scheme.get("fragment") or "chinese"
    cands = []
    if scheme.get("scheme") == IT.SCHEME_SPLIT:
        cands = [os.path.join(game, "Text_%s_core" % frag),
                 os.path.join(game, "Text_%s_game" % frag)]
    else:
        cands = [os.path.join(game, "Text_%s" % frag)]
    # 兼容手动改过目录名 / 多语言并存的情况
    try:
        for name in sorted(os.listdir(game)):
            p = os.path.join(game, name)
            if os.path.isdir(p) and name.lower().startswith("text_"):
                if p not in cands and any(
                        f.lower().endswith(".txt") for f in os.listdir(p)):
                    cands.append(p)
    except OSError:
        pass
    return [p for p in cands if os.path.isdir(p)]


def is_generated(name):
    low = name.lower()
    if low.endswith("_report.txt"):
        return True
    if low.endswith("_translated.txt"):
        return True
    if low.endswith(".bak") or low.endswith(".tmp"):
        return True
    return False


def source_files(folder):
    """目录里的源文本（不含译文 / 报告 / 备份）。"""
    out = []
    for fn in sorted(os.listdir(folder)):
        if not fn.lower().endswith(".txt"):
            continue
        if is_generated(fn):
            continue
        p = os.path.join(folder, fn)
        if os.path.isfile(p):
            out.append(p)
    return out


def is_name_file(path):
    try:
        return bool(term_extract.resolve_names(path)[0])
    except Exception:
        return False


def work_json_files(game, typ=None):
    """手工翻译工作单：Text_chinese_cache/*.json + 插件工作单。"""
    out = []
    dirs = [os.path.join(game, "Text_chinese_cache"),
            os.path.join(state_dir(game), "plugin", "work")]
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith(".json"):
                continue
            p = os.path.join(d, fn)
            data = json_read(p, {})
            if not isinstance(data, dict) or "items" not in data:
                continue
            if typ and str(data.get("type") or "") not in (typ, ""):
                continue
            out.append(p)
    return out


# ================================================================
# 源语言识别
# ================================================================
_STOPWORDS = {
    "英文": "the and you is are was were to of that it in have has not "
            "with for this but from they will would can could",
    "德文": "der die das und ich nicht ist du wir ein eine einen mit auf "
            "für von zu den dem des sich auch aber wie oder",
    "法文": "le la les des est vous je nous pas une un pour avec dans sur "
            "que qui ce cette mais au aux",
    "西班牙文": "el la los las que es y de un una para con no por se del "
                "como más pero sus",
    "意大利文": "il la che è di un una per con non sono del della gli "
                "anche come più ma",
    "葡萄牙文": "o a os as que é de um uma para com não por do da dos das "
                "como mais mas",
}
_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ']+")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _sample_source_lines(path, limit=400):
    """按 intl 格式取样「原文」：每两条取第一条，跳过区块/数字/文件头注释。"""
    import parser as P
    try:
        lines, _nl = P.read_file(path, "utf-8-sig")
    except Exception:
        return []
    out = []
    header_end = P.hash_header_end(lines)
    i, n = 0, len(lines)
    while i < n and len(out) < limit:
        s = lines[i].strip()
        if not s or P.is_block(s) or P.is_number(s) or P.is_sep_line(s):
            i += 1
            continue
        if i < header_end and s.startswith("#"):
            i += 1
            continue
        out.append(s)
        nxt = lines[i + 1].strip() if i + 1 < n else ""
        if nxt and not P.is_block(nxt) and not P.is_number(nxt) \
                and not P.is_sep_line(nxt):
            i += 2                      # 原文 + 译文成对
        else:
            i += 1
    return out


def guess_source_lang(dirs_or_files):
    """用停用词打分猜源语言；猜不出返回 ""。

    ★ 只看每个条目的**原文行**。文本文件第二行可能已经带着旧译文，
      拿整份文件统计会把「已汉化」误判成中文。
    """
    if isinstance(dirs_or_files, str):
        dirs_or_files = [dirs_or_files]
    lines = []

    for item in dirs_or_files or []:
        files = source_files(item) if os.path.isdir(item) else [item]
        for p in files[:4]:
            lines.extend(s for s in _sample_source_lines(p, 200)
                         if len(s) >= 8)
            if len(lines) >= 500:
                break
        if len(lines) >= 500:
            break
    blob = "\n".join(lines)
    if not blob:
        return ""
    if len(_KANA_RE.findall(blob)) > 20:
        return "日文"
    if len(_HANGUL_RE.findall(blob)) > 20:
        return "韩文"
    if len(_CJK_RE.findall(blob)) > 50:
        return "简体中文"
    words = [w.lower() for w in _WORD_RE.findall(blob)]
    if not words:
        return ""
    scores = {}
    for lang, words_s in _STOPWORDS.items():
        sw = set(words_s.split())
        scores[lang] = sum(1 for w in words if w in sw) / float(len(words))
    lang, score = max(scores.items(), key=lambda kv: kv[1])
    if score < 0.015:
        return ""
    return lang


# ================================================================
# 文本 / 缓存路径
# ================================================================
def cache_path(game, src_file):
    import commands as C
    return C.cache_path_for(src_file) or ""


def translated_path(game, src_file):
    import commands as C
    return C.translated_path_for(src_file) or ""


def report_path(game, src_file):
    import commands as C
    return C.report_path_for(src_file) or ""


def text_entries(path):
    import parser as P
    lines, nl = P.read_file(path, "utf-8-sig")
    entries, special = P.extract_entries(lines)
    return lines, entries, special, nl


def cache_dict(game, src_file):
    p = cache_path(game, src_file)
    data = json_read(p, {})
    return data if isinstance(data, dict) else {}


def count_cache(game, typ=None):
    total = filled = 0
    for p in work_json_files(game, typ):
        data = json_read(p, {})
        items = data.get("items") or {}
        total += len(items)
        filled += sum(1 for v in items.values()
                      if str(v or "").strip() and str(v).strip() != "")
    return total, filled


def now_stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")
