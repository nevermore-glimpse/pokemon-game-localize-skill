# -*- coding: utf-8 -*-
"""脚本 / 插件里硬编码可见文本 → 显示期中文映射脚本（RawTextTranslator）。

流程：
  1. `python pkmn.py rawtext extract`
     扫描 Data/Scripts（或 Scripts.rxdata）以及 Plugins-p / Plugins 的 Ruby
     源码，提取**没有被 `_INTL` / `_ISPRINTF` 包起来、却会显示给玩家**的
     字符串字面量，生成 `Text_chinese_cache/RAW_TEXTS.json` 工作单
     （type = rawtext，section = RAW_TEXTS，items = {原文: ""}，meta 记录
     出现的文件与行号）。已有译文会保留。
  2. 走正常翻译流程：`batch split / status` → agent 逐条翻译 items 右侧 →
     `batch merge`（也可直接改 RAW_TEXTS.json 的 items 右值）。
  3. `python pkmn.py rawtext apply`
     读取已填译文，生成 `RawTextTranslator` 风格的 Ruby 映射脚本并安装到
     游戏脚本里（Data/Scripts/022_custom/997_RawTextTranslator.rb，或在
     Scripts.rxdata 里 upsert `RawTextTranslator` 条目；旧文件先备份到
     `<游戏>/temp*/backups/`）。脚本只在显示文本时按原文查表替换成中文，
     **不改变任何内部索引 / 存档数据**。

不提取：
  · `_INTL(...)` / `_ISPRINTF(...)` 内的文本（已有语言包流程）；
  · 资源路径 / 文件名 / 纯控制码 / 已含中文 / 带 `#{...}` 插值的串；
  · 资源索引（`@sprites["xxx"]` 的键、位图资源名等）。
"""
import os
import re

import common as CM
import game_scripts as GS
import manual_cache as MC
import plugin_i18n as PI
import script_intl as SI
import temp_store as TS

WORK_BASENAME = "RAW_TEXTS"
WORK_FILE = WORK_BASENAME + ".json"
SECTION = "RAW_TEXTS"
GEN_TITLE = "RawTextTranslator"
GEN_BASENAME = "997_RawTextTranslator.rb"
MARKER = "pokemon-game-localize:rawtext"

_NOTE = (
    "只改 items 里每条**右边的译文**（冒号右边），键（原文）别动。"
    "留空或与原文相同 = 视为没翻，apply 时跳过。"
    "这是脚本 / 插件里硬编码显示的文本：译文只用于「显示时映射脚本」，"
    "不改变游戏内部的索引、变量、存档值。"
    "控制码（\\n、\\c[n]、\\pn 等）与占位符原样保留；"
    "界面短句要短，按钮 / 菜单用中文游戏惯用说法。"
    "改完执行 python pkmn.py rawtext apply 生成映射脚本。"
)

# 这些函数（或对象的同名方法）的字符串参数视为「显示给玩家」的文案。
_VISIBLE_NAME_RE = re.compile(
    r"^(?:pb(?:Message\w*|ConfirmMessage\w*|Display\w*|ShowCommands\w*|"
    r"Choose\w*|Notice\w*|DrawTextPositions\w*)"
    r"|showMessage\w*|showText\w*|displayMessage\w*"
    r"|drawText\w*|draw_text\w*|setText\w*)$")
_VISIBLE_WINDOW_RE = re.compile(
    r"^(?:[A-Za-z_]\w*::)*Window_(?:Advanced)?CommandPokemon\w*"
    r"(?:\.[a-z_]\w*[!?]?)?$")
_ASSIGN_TEXT_RE = re.compile(
    r"(?:^|[^\w.])(?:text|commands|cmds)\s*=\s*$|"
    r"\.(?:text|commands)\s*=\s*$")

_PATHLIKE_RE = re.compile(
    r"^\s*(?:Graphics|Audio|Data|PBS|Plugins|Fonts|Text_chinese)\s*/", re.I)
_URL_RE = re.compile(r"^\s*https?://", re.I)
_EXT_RE = re.compile(
    r"\.(?:png|jpg|jpeg|bmp|gif|ogg|mp3|wav|mid|midi|wma|txt|rb|rxdata|dat|"
    r"bin|so|dll|exe|ini|json|ttf|otf|woff2?)\s*$", re.I)
_CTRL_RE = re.compile(
    r"\\[A-Za-z]+(?:\[[^\]]*\])?|\\[0-9]|<[^<>\n]{1,40}>|"
    r"[\x01-\x08\x0b\x0c\x0e-\x1f]")
_LOWER_ID_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)

_SPRITE_INDEX_RE = re.compile(
    r"(?:@?sprites?|@?spriteset|@?window)\s*\[\s*$")
_HASH_KEY_AFTER_RE = re.compile(r"\s*(?:=>|:(?!:))")


# ================================================================
# Ruby 源码扫描：字符串字面量 + 等价遮蔽源码
# ================================================================
def _mask_range(mask, start, end):
    n = len(mask)
    for i in range(max(0, start), min(n, end)):
        if mask[i] not in "\r\n":
            mask[i] = " "


def _regex_can_start(text, pos):
    """粗略判断 `/` 是否在正则字面量起点（防止正则里的引号搅乱扫描）。"""
    j = pos - 1
    while j >= 0 and text[j] in " \t\r\n":
        j -= 1
    if j < 0:
        return True
    ch = text[j]
    if ch in "=~!~=(,[{:;?&|+-*%^<>":
        return True
    m = re.search(r"([A-Za-z_][A-Za-z0-9_!?]*)$", text[max(0, j - 20):j + 1])
    return bool(m and m.group(1) in (
        "when", "if", "unless", "and", "or", "not", "return", "then", "do",
        "while", "until", "elsif", "case", "match", "match?", "gsub", "gsub!",
        "sub", "sub!", "scan", "split", "grep", "grep_v", "index", "rindex",
        "tr", "tr_s", "delete", "squeeze"))


def _scan_source(text):
    """返回 (masked_text, strings)。

    masked_text：与原文等长，注释 / 字符串 / 正则内容替换成空格（保留换行），
    用来判断字面量所在的语句与上下文。
    strings：[{"start", "end", "body", "quote", "interp"}, ...]
    """
    n = len(text)
    mask = list(text)
    strings = []
    i = 0
    while i < n:
        ch = text[i]
        # 行注释
        if ch == "#":
            j = text.find("\n", i)
            if j < 0:
                j = n
            _mask_range(mask, i, j)
            i = j
            continue
        # =begin ... =end 块注释
        if ch == "=" and text.startswith("=begin", i) and \
                (i == 0 or text[i - 1] == "\n"):
            j = text.find("\n=end", i)
            j = n if j < 0 else text.find("\n", j + 1)
            if j < 0:
                j = n
            _mask_range(mask, i, j)
            i = j
            continue
        # 正则字面量（粗略跳过，免得里面的引号被当字符串）
        if ch == "/" and _regex_can_start(text, i):
            j = i + 1
            in_class = False
            ok = False
            while j < n:
                c = text[j]
                if c == "\\":
                    j += 2
                    continue
                if c == "\n":
                    break
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    ok = True
                    j += 1
                    while j < n and text[j] in "imxounse":
                        j += 1
                    break
                j += 1
            if ok:
                _mask_range(mask, i, j)
                i = j
                continue
        if ch == '"':
            start = i
            i += 1
            buf = []
            interp = False
            while i < n:
                c = text[i]
                if c == "\\":
                    if i + 1 < n:
                        buf.append(c)
                        buf.append(text[i + 1])
                        i += 2
                    else:
                        i += 1
                    continue
                if c == "#" and i + 1 < n and text[i + 1] == "{":
                    interp = True
                    depth = 1
                    i += 2
                    while i < n and depth > 0:
                        cc = text[i]
                        if cc == "{":
                            depth += 1
                            i += 1
                        elif cc == "}":
                            depth -= 1
                            i += 1
                        elif cc in ('"', "'"):
                            q = cc
                            i += 1
                            while i < n:
                                if text[i] == "\\":
                                    i += 2
                                    continue
                                if text[i] == q:
                                    i += 1
                                    break
                                i += 1
                        elif cc == "#":
                            j = text.find("\n", i)
                            i = n if j < 0 else j
                        else:
                            i += 1
                    continue
                if c == '"':
                    end = i + 1
                    strings.append({"start": start, "end": end,
                                    "body": "".join(buf), "quote": '"',
                                    "interp": interp})
                    _mask_range(mask, start, end)
                    i = end
                    break
                buf.append(c)
                i += 1
            continue
        if ch == "'":
            start = i
            i += 1
            buf = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n and text[i + 1] in ("\\", "'"):
                    buf.append(c)
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if c == "'":
                    end = i + 1
                    strings.append({"start": start, "end": end,
                                    "body": "".join(buf), "quote": "'",
                                    "interp": False})
                    _mask_range(mask, start, end)
                    i = end
                    break
                buf.append(c)
                i += 1
            continue
        i += 1
    return "".join(mask), strings


def _unescape_double(body):
    """按 Ruby 双引号字符串语义还原字面量（单遍，正确处理 `\\\\n`）。"""
    out = []
    i = 0
    n = len(body)
    simple = {"n": "\n", "r": "\r", "t": "\t", "s": " ", "e": "\x1b",
              "a": "\a", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
    while i < n:
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        if i + 1 >= n:
            out.append("\\")
            break
        e = body[i + 1]
        if e == "\\":
            out.append("\\")
            i += 2
        elif e in ('"', "'", "#"):
            out.append(e)
            i += 2
        elif e in simple:
            out.append(simple[e])
            i += 2
        elif e == "x":
            m = re.match(r"[0-9a-fA-F]{1,2}", body[i + 2:])
            if m:
                try:
                    out.append(chr(int(m.group(0), 16)))
                except ValueError:
                    pass
                i += 2 + len(m.group(0))
            else:
                out.append("x")
                i += 2
        elif e == "u":
            m = re.match(r"\{([0-9a-fA-F]{1,6})\}|([0-9a-fA-F]{4})",
                         body[i + 2:])
            if m:
                hx = m.group(1) or m.group(2)
                try:
                    out.append(chr(int(hx, 16)))
                except ValueError:
                    pass
                i += 2 + len(m.group(0))
            else:
                out.append("u")
                i += 2
        elif e in "1234567":
            m = re.match(r"[0-7]{1,3}", body[i + 1:])
            try:
                out.append(chr(int(m.group(0), 8)))
            except ValueError:
                pass
            i += 1 + len(m.group(0))
        elif e == "c":
            if i + 2 < n:
                out.append(chr(ord(body[i + 2]) & 0x1f))
                i += 3
            else:
                out.append("c")
                i += 2
        else:
            out.append(e)
            i += 2
    return "".join(out)


def _unescape_single(body):
    return body.replace("\\'", "'").replace("\\\\", "\\")


def _intl_spans(text):
    """`_INTL(...)` / `_ISPRINTF(...)` 调用覆盖的源码区间。"""
    spans = []
    n = len(text)
    for m in re.finditer(
            r"(?<![A-Za-z0-9_])(?:_INTL|_ISPRINTF)\s*\(", text):
        i = m.end()
        depth = 1
        while i < n and depth > 0:
            c = text[i]
            if c in ('"', "'"):
                q = c
                i += 1
                while i < n:
                    if text[i] == "\\":
                        i += 2
                        continue
                    if text[i] == q:
                        i += 1
                        break
                    i += 1
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            i += 1
        spans.append((m.start(), i))
    return spans


def _in_spans(pos, spans):
    for a, b in spans:
        if a <= pos < b:
            return True
        if a > pos:
            break
    return False


def _depth_prefix(mask):
    """括号深度：只算圆括号 / 方括号（Ruby 代码块的花括号跨行不算续行）。"""
    depth = [0] * (len(mask) + 1)
    d = 0
    for i, ch in enumerate(mask):
        if ch in "([":
            d += 1
        elif ch in ")]":
            d = max(0, d - 1)
        depth[i + 1] = d
    return depth


_CONT_END = (",", "+", "=", "(", "[", "{", ".", "\\", "&&", "||",
              "and", "or", "?", ":")


def _stmt_bounds(mask, depth, start, end):
    """字面量所在语句的 [s, e)（按括号深度与续行符拼接多行语句）。"""
    n = len(mask)
    ls = mask.rfind("\n", 0, start) + 1
    s = ls
    for _ in range(10):
        if s == 0:
            break
        if depth[s] > 0:
            s = mask.rfind("\n", 0, s - 1) + 1
            continue
        prev_end = s - 1
        pls = mask.rfind("\n", 0, prev_end) + 1
        prev = mask[pls:prev_end].strip()
        if not prev:
            break
        if prev.endswith(_CONT_END):
            s = pls
            continue
        cur_ls = mask.rfind("\n", 0, start) + 1
        if mask[cur_ls:start].lstrip().startswith((".", "&.")):
            s = pls
            continue
        break

    le = mask.find("\n", end)
    e = n if le < 0 else le
    for _ in range(10):
        if e >= n:
            break
        if depth[e] > 0:
            nxt = mask.find("\n", e + 1)
            e = n if nxt < 0 else nxt
            continue
        line_start = mask.rfind("\n", 0, e) + 1
        line_txt = mask[line_start:e].rstrip()
        if line_txt.endswith(_CONT_END):
            nxt = mask.find("\n", e + 1)
            e = n if nxt < 0 else nxt
            continue
        nxt_start = e + 1
        if nxt_start < n:
            nxt_end = mask.find("\n", nxt_start)
            nxt_end = n if nxt_end < 0 else nxt_end
            if mask[nxt_start:nxt_end].lstrip().startswith((".", "&.")):
                e = nxt_end
                continue
        break
    return s, e


def _looks_visible(s):
    """字面量像不像给玩家看的文案（不依赖上下文）。"""
    if not s:
        return False
    st = s.strip()
    if len(st) < 2:
        return False
    if SI.has_cjk(s):
        return False
    if "#{" in s:
        return False
    if _PATHLIKE_RE.match(s) or _URL_RE.match(s):
        return False
    if _EXT_RE.search(st) and " " not in st:
        return False
    if "/" in st and " " not in st:
        return False
    if _LOWER_ID_RE.match(st):
        return False
    eff = _CTRL_RE.sub("", s)
    eff = re.sub(r"%(?:[-+0# ]*\d*(?:\.\d+)?[diouxXeEfgGscp%])", "", eff)
    eff = re.sub(r"\{\d+\}", "", eff).strip()
    if not _LETTER_RE.search(eff):
        return False
    if re.fullmatch(r"[\s0-9a-fA-FxXeE,.;:/()%+\-*#]*", eff):
        return False
    # 纯代码片段（如 push_script 里的 "pbNoticePlayer(get_self)"）
    if re.search(r"=>|\bdef\b|\bend\b|\bclass\b|\brequire\b", eff):
        return False
    return True


def _callee_before(mask, pos):
    """取 pos 处左括号前的被调方法名（含 Foo.bar / @obj.bar 形式）。"""
    j = pos - 1
    while j >= 0 and mask[j] in " \t":
        j -= 1
    k = j
    while k >= 0 and (mask[k].isalnum() or mask[k] in "_!?@$.:"):
        k -= 1
    return mask[k + 1:j + 1]


def _visible_context(mask, depth, rec):
    """判断字面量是否真的作为显示调用的参数 / text 赋值出现。"""
    start, end = rec["start"], rec["end"]
    s, e = _stmt_bounds(mask, depth, start, end)
    before = mask[s:start]
    after = mask[end:e]
    if _SPRITE_INDEX_RE.search(before.rstrip()):
        return False
    if _HASH_KEY_AFTER_RE.match(after):
        return False
    if after.lstrip().startswith("."):
        return False
    # 拼接 / 格式化后的字符串与字面量不再相等，映射表命中不了
    if re.match(r"\s*[+%]", after):
        return False
    if re.search(r"[+]\s*$", before) and not re.search(r"\(\s*$", before):
        return False

    stack = []
    for i in range(s, start):
        c = mask[i]
        if c in "([{":
            stack.append((c, i))
        elif c in ")]}":
            if stack:
                stack.pop()
    if stack:
        for op, pos in reversed(stack):
            if op == "{":
                return False
            if op == "(":
                callee = _callee_before(mask, pos)
                last = callee.split(".")[-1].split("::")[-1]
                if _VISIBLE_NAME_RE.match(last):
                    return True
                if _VISIBLE_WINDOW_RE.match(callee.lstrip("@$")):
                    return True
                return False
            # op == "["：数组元素，继续看外层是不是可见调用 / text 赋值
            continue
        prefix = mask[s:stack[0][1]]
        return bool(_ASSIGN_TEXT_RE.search(prefix))

    # 没有未闭合括号：右值赋值 / 无括号调用
    if _ASSIGN_TEXT_RE.search(before):
        return True
    m = re.search(r"([A-Za-z_][\w!?]*)\s*$", before)
    return bool(m and _VISIBLE_NAME_RE.match(m.group(1)))


# ================================================================
# 扫描脚本 + 插件
# ================================================================
def _skip_generated(rel, text):
    if "RawTextTranslator" in os.path.basename(str(rel or "")):
        return True
    if text and (MARKER in text[:400] or "module RawTextTranslator" in text[:800]):
        return True
    return False


def _add_hit(out, key, rel, line):
    rec = out.setdefault(key, {"files": [], "lines": [], "count": 0})
    rec["count"] += 1
    if len(rec["files"]) < 8 and rel not in rec["files"]:
        rec["files"].append(rel)
    if len(rec["lines"]) < 8:
        rec["lines"].append(int(line))


def scan_text(text, rel, out):
    """扫描一份 Ruby 源码，把命中的硬编码可见文本登记进 out。"""
    if not text or _skip_generated(rel, text):
        return 0
    mask, strings = _scan_source(text)
    if not strings:
        return 0
    spans = _intl_spans(text)
    depth = _depth_prefix(mask)
    hits = 0
    for rec in strings:
        if rec["interp"]:
            continue
        if _in_spans(rec["start"], spans):
            continue
        body = rec["body"]
        key = _unescape_double(body) if rec["quote"] == '"' \
            else _unescape_single(body)
        if not _looks_visible(key):
            continue
        if not _visible_context(mask, depth, rec):
            continue
        line = text.count("\n", 0, rec["start"]) + 1
        _add_hit(out, key, rel, line)
        hits += 1
    return hits


def _script_entries(game):
    for mode, key, _path, title, text in GS.collect_scripts(
            game, allow_backup=False):
        if mode == "file":
            rel = str(key).replace("\\", "/")
        else:
            rel = "Scripts.rxdata::%s" % (title or key)
        yield rel, text


def _plugin_entries(game):
    for p in PI.iter_rb(game):
        try:
            text = CM.read_text(p)
        except Exception:
            continue
        rel = os.path.relpath(p, game).replace("\\", "/")
        yield rel, text


def scan_game(game):
    """扫描全部脚本 + 插件 → (out, stats)。"""
    out = {}
    stats = {"scripts": 0, "plugins": 0, "hits": 0}
    for rel, text in _script_entries(game):
        if _skip_generated(rel, text):
            continue
        stats["scripts"] += 1
        stats["hits"] += scan_text(text, rel, out)
    for rel, text in _plugin_entries(game):
        if _skip_generated(rel, text):
            continue
        stats["plugins"] += 1
        stats["hits"] += scan_text(text, rel, out)
    return out, stats


def work_path(game):
    d = MC.cache_dir(game)
    return os.path.join(d, WORK_FILE)


# ================================================================
# extract
# ================================================================
def extract(game):
    out, stats = scan_game(game)
    wp = work_path(game)
    old = CM.json_read(wp, {}) if os.path.isfile(wp) else {}
    old_items = old.get("items") if isinstance(old, dict) else {}
    if not isinstance(old_items, dict):
        old_items = {}
    items = {}
    meta = {}
    kept = 0
    for k in sorted(out):
        rec = out[k]
        prev = str(old_items.get(k) or "")
        if prev and prev != k:
            kept += 1
        items[k] = prev if prev != k else ""
        meta[k] = {"files": rec["files"], "lines": rec["lines"],
                   "count": rec["count"]}
    prompt = {}
    try:
        prompt = MC.build_prompt(SECTION, list(items))
    except Exception:
        prompt = {}
    payload = {
        "type": "rawtext",
        "file": "",
        "cache": "",
        "translated": "",
        "section": SECTION,
        "note": _NOTE,
        "prompt": prompt,
        "items": items,
        "meta": meta,
    }
    if os.path.isfile(wp):
        try:
            TS.backup_copy(wp, game, tag="rawtext")
        except Exception:
            pass
    CM.json_write(wp, payload)
    todo = sum(1 for v in items.values() if not str(v or "").strip())
    st = {"ok": True, "work_json": wp, "total": len(items), "todo": todo,
          "kept": kept, "files": stats["scripts"] + stats["plugins"],
          "scripts": stats["scripts"], "plugins": stats["plugins"],
          "hits": stats["hits"],
          "samples": [{"key": k, "meta": meta[k]}
                      for k in sorted(items)[:20]]}
    # 报告（持久状态，不是临时文件）
    try:
        rdir = os.path.join(CM.state_dir(game), "rawtext")
        os.makedirs(rdir, exist_ok=True)
        CM.json_write(os.path.join(rdir, "extract_report.json"), st)
    except Exception:
        pass
    return st


# ================================================================
# apply：生成并安装 RawTextTranslator 映射脚本
# ================================================================
def _ruby_lit(s):
    out = ['"']
    for ch in str(s):
        o = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "#":
            out.append("\\#")
        elif o < 0x20 or o == 0x7f:
            out.append("\\x%02x" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


_SCRIPT_HEAD = r'''# encoding: utf-8
# pokemon-game-localize:rawtext
# RawTextTranslator —— 硬编码界面文案的「显示期」中文映射脚本。
# 由 pokemon-game-localize 自动生成；要改译文请改 RAW_TEXTS 工作单后重新
# 执行 `python pkmn.py rawtext apply`，不要直接手改本文件。
# 它只在显示文本时把 TABLE 里的原文映射成中文，不改变任何内部索引 / 变量 / 存档。
module RawTextTranslator
  TABLE = {
'''

_SCRIPT_MID = r'''  }.freeze

  EXTRA = {
  }.freeze

  @external_loaded = false

  class << self
    def _zh_lang_name?(entry)
      parts = entry.is_a?(Array) ? entry : [entry]
      parts.any? do |v|
        t = v.to_s.downcase
        t.include?("chinese") || t.include?("中文") || t.include?("简中") ||
          t.include?("汉化") || t == "zh" || t.start_with?("zh-") ||
          t.start_with?("zh_")
      end
    end

    def chinese?
      return false if !defined?($PokemonSystem) || !$PokemonSystem
      langs = (defined?(Settings) && Settings.const_defined?(:LANGUAGES)) ? Settings::LANGUAGES : nil
      return false if !langs
      idx = $PokemonSystem.language
      return false if !idx.is_a?(Integer) || !langs[idx]
      return _zh_lang_name?(langs[idx])
    end

    def enabled?
      return false if defined?($ce_raw_text_translator_on) && $ce_raw_text_translator_on == false
      return chinese?
    end

    def load_external
      return if @external_loaded
      @external_loaded = true
      ["Text_chinese_game/RawTextTranslator_Extra.txt", "RawTextTranslator_Extra.txt"].each do |path|
        next if !FileTest.exist?(path)
        File.open(path, "r:bom|utf-8") do |f|
          f.each_line do |line|
            line = line.strip
            next if line.empty? || line.start_with?("#")
            k, v = line.split("=", 2)
            next if k.nil? || v.nil? || k.strip.empty?
            TABLE[k.strip] = v.strip
          end
        end
        break
      end
    rescue
    end

    def translate(text)
      return text if !text.is_a?(String) || text.empty?
      return text if !enabled?
      load_external
      TABLE[text] || text
    end
  end
end

module RawTextTranslatorBoot
  class << self
    def _has_method?(mod, name)
      mod.method_defined?(name) ||
        (mod.respond_to?(:private_method_defined?) && mod.private_method_defined?(name))
    end

    def _const(name)
      return nil if !Object.const_defined?(name)
      Object.const_get(name)
    rescue NameError
      nil
    end

    def install
      return if @installed
      @installed = true
      patch_draw_text
      patch_draw_text_ex
      patch_window_text
      patch_command_window
      patch_partner_name
    rescue
    end

    def patch_draw_text
      return if !_has_method?(Object, :pbDrawTextPositions)
      return if _has_method?(Object, :__rtt_orig_pbDrawTextPositions)
      Object.send(:alias_method, :__rtt_orig_pbDrawTextPositions, :pbDrawTextPositions)
      Object.send(:define_method, :pbDrawTextPositions) do |bitmap, textpos|
        if RawTextTranslator.enabled? && textpos.is_a?(Array)
          textpos.each do |entry|
            next if !entry.is_a?(Array) || !entry[0].is_a?(String)
            entry[0] = RawTextTranslator.translate(entry[0])
          end
        end
        __rtt_orig_pbDrawTextPositions(bitmap, textpos)
      end
      Object.send(:private, :pbDrawTextPositions)
    end

    def patch_draw_text_ex
      return if !_has_method?(Object, :drawTextEx)
      return if _has_method?(Object, :__rtt_orig_drawTextEx)
      Object.send(:alias_method, :__rtt_orig_drawTextEx, :drawTextEx)
      Object.send(:define_method, :drawTextEx) do |bitmap, x, y, width, numlines, text, baseColor, shadowColor|
        if RawTextTranslator.enabled? && text.is_a?(String)
          text = RawTextTranslator.translate(text)
        end
        __rtt_orig_drawTextEx(bitmap, x, y, width, numlines, text, baseColor, shadowColor)
      end
      Object.send(:private, :drawTextEx)
    end

    def _patch_text_arg(klass, method_name, new_name)
      return if klass.nil? || !klass.is_a?(Class)
      return if !_has_method?(klass, method_name)
      return if _has_method?(klass, new_name)
      klass.send(:alias_method, new_name, method_name)
      klass.send(:define_method, method_name) do |*args, &blk|
        if RawTextTranslator.enabled? && !args.empty?
          if args[0].is_a?(String)
            args[0] = RawTextTranslator.translate(args[0])
          elsif args[0].is_a?(Array)
            args[0] = args[0].map do |v|
              v.is_a?(String) ? RawTextTranslator.translate(v) : v
            end
          end
        end
        send(new_name, *args, &blk)
      end
    end

    def patch_window_text
      [
        ["Window_UnformattedTextPokemon", [:text=]],
        ["Window_AdvancedTextPokemon", [:text=, :setText, :setTextToFit]],
        ["Window_Message", [:text=]],
        ["SpriteWindow_Text", [:text=]],
      ].each do |cname, methods|
        klass = _const(cname)
        next if !klass
        methods.each do |mname|
          _patch_text_arg(klass, mname, :"__rtt_orig_#{mname.to_s.gsub(/[^0-9A-Za-z_]/, '_')}")
        end
      end
    end

    def patch_command_window
      [
        ["Window_CommandPokemon", [:initialize, :commands=]],
        ["Window_AdvancedCommandPokemon", [:initialize, :commands=]],
        ["Window_CommandPokemonEx", [:initialize, :commands=]],
        ["Window_AdvancedCommandPokemonEx", [:initialize, :commands=]],
      ].each do |cname, methods|
        klass = _const(cname)
        next if !klass
        methods.each do |mname|
          _patch_text_arg(klass, mname, :"__rtt_orig_#{mname.to_s.gsub(/[^0-9A-Za-z_]/, '_')}")
        end
      end
    end

    def patch_partner_name
      return if !defined?(BattleCreationHelperMethods)
      mod = BattleCreationHelperMethods
      return if !mod.respond_to?(:set_up_player_trainers)
      return if mod.respond_to?(:__rtt_orig_set_up_player_trainers)
      mod.singleton_class.send(:alias_method, :__rtt_orig_set_up_player_trainers, :set_up_player_trainers)
      mod.define_singleton_method(:set_up_player_trainers) do |foe_party|
        trainers, ally_items, party_array, party_starts =
          __rtt_orig_set_up_player_trainers(foe_party)
        if RawTextTranslator.enabled? && trainers.is_a?(Array) && trainers[1]
          ally = trainers[1]
          ally.name = RawTextTranslator.translate(ally.name) if ally.respond_to?(:name=)
        end
        return trainers, ally_items, party_array, party_starts
      end
    rescue
    end

    def hook_plugins
      return if !defined?(PluginManager) || !PluginManager.respond_to?(:runPlugins)
      return if PluginManager.respond_to?(:__rtt_orig_runPlugins)
      PluginManager.singleton_class.send(:alias_method, :__rtt_orig_runPlugins, :runPlugins)
      PluginManager.define_singleton_method(:runPlugins) do |*args, &blk|
        ret = __rtt_orig_runPlugins(*args, &blk)
        RawTextTranslatorBoot.install
        ret
      end
    rescue
    end
  end
end

RawTextTranslatorBoot.hook_plugins
RawTextTranslatorBoot.install if RawTextTranslatorBoot._has_method?(Object, :pbDrawTextPositions)
'''


def render_script(table):
    """table: {原文: 译文} → RawTextTranslator Ruby 源码。"""
    lines = []
    for src in sorted(table):
        dst = table[src]
        lines.append("    %s => %s,\n" % (_ruby_lit(src), _ruby_lit(dst)))
    return _SCRIPT_HEAD + "".join(lines) + _SCRIPT_MID


def _merge_pending_batches(game, wp, data):
    """把尚未 merge 的批次里已填 dst 并进工作单 items。返回改动条数。"""
    bdir = os.path.join(game, ".pkmn_localize", "batches")
    if not os.path.isdir(bdir):
        return 0
    items = data.get("items")
    if not isinstance(items, dict):
        items = {}
        data["items"] = items
    want = os.path.abspath(wp)
    changed = 0
    for fn in sorted(os.listdir(bdir)):
        if not fn.endswith(".json"):
            continue
        bd = CM.json_read(os.path.join(bdir, fn), {}) or {}
        if os.path.abspath(str(bd.get("source_file") or "")) != want:
            continue
        for it in bd.get("items") or []:
            k = str(it.get("key") or "")
            dst = str(it.get("dst") or "").strip()
            if k and dst and str(items.get(k) or "") != dst:
                items[k] = dst
                changed += 1
    if changed:
        try:
            TS.backup_copy(wp, game, tag="rawtext-batch")
        except Exception:
            pass
        CM.json_write(wp, data)
    return changed


def _existing_generated(game):
    """找已安装过的 RawTextTranslator 脚本文件（按 marker / 文件名）。"""
    out = []
    for root in GS.script_dirs(game):
        for dp, dn, fs in os.walk(root):
            dn[:] = [d for d in dn if d not in ("backup_pkmn", "__pycache__")]
            for fn in sorted(fs):
                if not fn.lower().endswith(".rb"):
                    continue
                low = fn.lower()
                if "rawtexttranslator" not in low:
                    continue
                p = os.path.join(dp, fn)
                try:
                    head = CM.read_text(p)[:600]
                except Exception:
                    head = ""
                if MARKER in head or "module RawTextTranslator" in head:
                    out.append(p)
    return out


def _install_script(game, source):
    """把生成的映射脚本落到游戏里，旧文件先备份到 temp/backups。"""
    targets = []
    backups = []
    W = len(source.encode("utf-8"))
    sdirs = GS.script_dirs(game)
    existing = _existing_generated(game)
    if existing:
        p = existing[0]
        if os.path.isfile(p):
            b = TS.backup_copy(p, game, tag="rawtext")
            if b:
                backups.append(b)
        CM.write_text(p, source)
        targets.append(p)
    elif sdirs:
        root = sdirs[0]
        base = os.path.abspath(root)
        data_scripts = os.path.abspath(os.path.join(game, "Data", "Scripts"))
        subdirs = [d for d in os.listdir(root)
                   if os.path.isdir(os.path.join(root, d))]
        if base.lower() == data_scripts.lower() and subdirs:
            custom = None
            for d in sorted(subdirs):
                if "custom" in d.lower():
                    custom = d
                    break
            if not custom:
                custom = "022_custom"
            folder = os.path.join(root, custom)
            os.makedirs(folder, exist_ok=True)
            p = os.path.join(folder, GEN_BASENAME)
        else:
            p = os.path.join(root, GEN_BASENAME)
        if os.path.isfile(p):
            b = TS.backup_copy(p, game, tag="rawtext")
            if b:
                backups.append(b)
        CM.write_text(p, source)
        targets.append(p)
    # v21 有些游戏同时跑 Data/Scripts.rxdata；存在实质脚本容器时也 upsert 一份
    rx = os.path.join(game, "Data", "Scripts.rxdata")
    rx_entries = 0
    if os.path.isfile(rx):
        try:
            got, _total = GS.read_rxdata_entries(rx)
            rx_entries = len(got)
        except Exception:
            rx_entries = 0
    if rx_entries >= 10:
        b = TS.backup_copy(rx, game, tag="rawtext")
        if b:
            backups.append(b)
        idx, added = GS.upsert_rxdata_script(rx, GEN_TITLE, source)
        targets.append("%s#%s" % (rx, idx))
    if not targets:
        return None
    return {"targets": targets, "backups": backups, "bytes": W}


def apply(game):
    wp = work_path(game)
    if not os.path.isfile(wp):
        return {"ok": False, "error": "没有 RAW_TEXTS 工作单，请先运行 "
                                      "python pkmn.py rawtext extract"}
    data = CM.json_read(wp, {}) or {}
    merged = 0
    try:
        merged = _merge_pending_batches(game, wp, data)
    except Exception:
        merged = 0
    items = data.get("items") or {}
    if not isinstance(items, dict):
        items = {}
    table = {}
    for k, v in items.items():
        s = str(k or "")
        d = str(v or "").strip()
        if s and d and d != s:
            table[s] = d
    pending = sum(1 for k, v in items.items()
                  if not str(v or "").strip() or str(v).strip() == str(k))
    if not table:
        return {"ok": False, "error": "工作单里还没有已填译文",
                "total": len(items), "pending": pending, "merged": merged}
    source = render_script(table)
    inst = _install_script(game, source)
    if not inst:
        return {"ok": False, "error": "找不到可写入的脚本位置（既没有 "
                                      "Data/Scripts / loader 脚本目录，也没有 Scripts.rxdata）",
                "table": len(table), "total": len(items),
                "pending": pending, "merged": merged}
    st = {"ok": True, "table": len(table), "total": len(items),
          "pending": pending, "merged": merged,
          "script": inst["targets"][0], "targets": inst["targets"],
          "backups": inst["backups"], "bytes": inst["bytes"],
          "work_json": wp}
    try:
        rdir = os.path.join(CM.state_dir(game), "rawtext")
        os.makedirs(rdir, exist_ok=True)
        CM.json_write(os.path.join(rdir, "apply_report.json"),
                      {k: v for k, v in st.items() if k != "work_json"})
        with open(os.path.join(rdir, GEN_BASENAME), "w",
                  encoding="utf-8", newline="") as f:
            f.write(source)
    except Exception:
        pass
    return st


# ================================================================
# check：校检工作单与当前脚本
# ================================================================
def check(game, sample=30):
    wp = work_path(game)
    data = CM.json_read(wp, {}) if os.path.isfile(wp) else {}
    if not isinstance(data, dict):
        data = {}
    items = data.get("items") if isinstance(data.get("items"), dict) else {}
    total = len(items)
    filled = 0
    untranslated = []
    for k, v in items.items():
        s = str(k or "")
        d = str(v or "").strip()
        if d and d != s:
            filled += 1
        else:
            untranslated.append(s)
    try:
        found, _stats = scan_game(game)
        found_keys = set(found)
    except Exception:
        found, found_keys = {}, set()
    missing = sorted(k for k in found_keys if k not in items)
    report_dir = CM.reports_dir(game)
    rp = os.path.join(report_dir, "qa_rawtext.md")
    lines = ["# 硬编码可见文本校检（RawTextTranslator）", "",
             "- 工作单：`%s`" % wp,
             "- 扫描到硬编码可见文本：%d 条" % len(found_keys),
             "- 工作单条目：%d 条；已填译文 %d 条；待翻 %d 条" % (
                 total, filled, len(untranslated)),
             "- 当前脚本里新增、尚未进工作单：%d 条" % len(missing), ""]
    if untranslated:
        lines += ["## 待翻条目（样例）", ""]
        for k in untranslated[:sample]:
            lines.append("- `%s`" % k.replace("`", "'").replace("\n", "\\n"))
        lines.append("")
    if missing:
        lines += ["## 新增但不在工作单（样例）", ""]
        for k in missing[:sample]:
            lines.append("- `%s`" % k.replace("`", "'").replace("\n", "\\n"))
        lines.append("")
    try:
        with open(rp, "w", encoding="utf-8", newline="") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass
    return {"total": total, "filled": filled,
            "untranslated": len(untranslated), "missing": len(missing),
            "report": rp,
            "untranslated_samples": untranslated[:sample],
            "missing_samples": missing[:sample]}
