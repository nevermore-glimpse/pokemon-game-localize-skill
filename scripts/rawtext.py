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
  3. `python pkmn.py rawtext discover`
     找出「像玩家文案但没命中显示上下文」的候选串 + 上下文排行，并给规则模板；
     不同游戏的显示函数 / 容器变量不同，用 `<游戏>/.pkmn_localize/rawtext/rules.json`
     （extra_calls / extra_vars / extra_assign / ignore / include_candidates）扩展，
     或直接 `rawtext extract --include-candidates` 把所有候选纳入工作单。
  4. `python pkmn.py rawtext apply`
     读取已填译文，生成 `RawTextTranslator` 风格的 Ruby 映射脚本并安装到
     游戏脚本里（Data/Scripts/022_custom/997_RawTextTranslator.rb，或在
     Scripts.rxdata 里 upsert `RawTextTranslator` 条目；旧文件先备份到
     `<游戏>/temp*/backups/`）。脚本只在显示文本时按原文查表替换成中文，
     **不改变任何内部索引 / 存档数据**。

不提取：
  · `_INTL(...)` / `_ISPRINTF(...)` 内的文本（已有语言包流程）；
  · 资源路径 / 文件名 / 纯控制码 / 已含中文 / 带 `#{...}` 插值的串；
  · 资源索引（`@sprites["xxx"]` 的键、位图资源名等）。

识别方式（不固定具体函数名）：
  · 已知 Essentials 显示函数 + 语义名字（函数名含 text/message/label/command/
    menu/title/hud 等 UI 词）；窗口 `Window_*Text/Command/Message` 构造；
  · 变量传播：传给显示调用 / `.text =` 的变量（如 textpos、commands），它的
    `var = [...]`、`var << [...]`、`var.push([...])`、`var.unshift(...)` 都算；
  · 数组元素 / 赋值目标含上述变量或 UI 语义名（如 `textpos.push(["Easy Mode", ...])`）；
  · 规则文件补充任意调用名 / 变量名 / 赋值目标（支持 * 通配）。
"""
import bisect
import fnmatch
import json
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

# ================================================================
# 规则文件：不同游戏的显示入口 / 变量名不同，不把任何调用名写死
# ================================================================
# <游戏>/.pkmn_localize/rawtext/rules.json 可写：
#   {
#     "extra_calls": ["myShowText", "RenderHUD*"],   # 当作显示调用（支持 * 通配）
#     "extra_vars":  ["hudLines", "textpos*"],       # 当作存放显示文案的容器变量
#     "extra_assign": ["caption", "hud_title"],      # 当作显示文案赋值目标
#     "ignore":      ["some_internal_key"],          # 永不提取的原文（支持 * 通配）
#     "include_candidates": false                    # 等价于 extract --include-candidates
#   }
_RULES_REL = ("rawtext", "rules.json")


def rules_path(game):
    d = os.path.join(CM.state_dir(game), "rawtext")
    return os.path.join(d, "rules.json")


def load_rules(game):
    """读用户自定义规则（不存在就用空规则）。"""
    p = rules_path(game)
    raw = CM.json_read(p, {}) if os.path.isfile(p) else {}
    if not isinstance(raw, dict):
        raw = {}

    def _lst(k):
        v = raw.get(k)
        if isinstance(v, str):
            v = [v]
        return [str(x).strip() for x in (v or []) if str(x or "").strip()]

    return {
        "extra_calls": _lst("extra_calls"),
        "extra_vars": _lst("extra_vars"),
        "extra_assign": _lst("extra_assign"),
        "ignore": _lst("ignore"),
        "include_candidates": bool(raw.get("include_candidates", False)),
        "file": p,
        "exists": os.path.isfile(p),
    }


def _matches(name, pats):
    """通配符匹配（大小写不敏感）。"""
    if not name or not pats:
        return False
    low = str(name).lower()
    for pat in pats:
        if fnmatch.fnmatchcase(low, str(pat).lower()):
            return True
    return False


# 通用的 UI 语义词：任何方法名 / 变量名 / 赋值目标含有这些词，就当作显示文案入口。
# 不是把某个游戏的具体函数名写死，而是按「这段代码在干嘛」判断。
_UI_NOUNS = (
    "text", "label", "message", "msg", "caption", "title", "subtitle",
    "hint", "prompt", "notice", "toast", "tooltip", "dialog", "dialogue",
    "banner", "hud", "speech", "command", "commands", "cmd", "cmds",
    "menu", "option", "options", "choice", "choices", "button", "buttons",
    "help", "helpwindow",
)
_UI_STOP_NAMES = {
    "context", "contexts", "contextual", "contents", "content",
    "texture", "textures", "pretext", "subtext_file",
}
# 这些开头的方法多半是「取 / 读 / 格式化」内部数据，不当作显示调用
_CALL_BLOCK_FIRST = {
    "get", "find", "load", "read", "write", "save", "store", "cache",
    "register", "parse", "format", "translate", "convert", "encode",
    "decode", "split", "join", "match", "scan", "sub", "gsub", "replace",
    "delete", "remove", "clear", "include", "require", "respond_to",
    "is_a", "kind_of", "instance_of", "to_s", "to_i", "to_sym", "to_str",
    "lookup", "fetch", "query", "search", "select", "filter", "check",
    "valid", "validate", "normalize", "hash", "eql", "equal", "send",
    "public_send", "slice", "map", "grep", "index", "rindex", "count",
    "size", "length", "empty", "nil", "present", "blank", "dup", "clone",
    "log", "logger", "debug", "trace", "console", "print", "puts", "pp",
    "warn", "warning", "err", "error", "raise", "fail", "abort",
}
_VAR_BLOCK_FIRST = {
    "log", "logger", "debug", "trace", "console", "print", "puts", "pp",
    "warn", "warning", "err", "error",
}
# 修改变量 / 容器时用的方法名（textpos.push([...]) / textpos.unshift(...)）
_PUSH_METHODS = {
    "push", "unshift", "concat", "insert", "append", "prepend", "add",
}
# 已知的显示调用（兜底；未知的按上面语义规则 / 规则文件识别）
_VISIBLE_NAME_RE = re.compile(
    r"^(?:pb(?:Message\w*|ConfirmMessage\w*|Display\w*|ShowCommands\w*|"
    r"Choose\w*|Notice\w*|DrawTextPositions\w*)"
    r"|showMessage\w*|showText\w*|displayMessage\w*"
    r"|drawText\w*|draw_text\w*|setText\w*)$")
_VISIBLE_WINDOW_RE = re.compile(
    r"^(?:[A-Za-z_]\w*::)*Window_(?:Advanced)?(?:Command|Text|Message|Choice|"
    r"Option|Menu|Prompt|Dialog|Input)\w*(?:\.[a-z_]\w*[!?]?)?$")
_GENERIC_WINDOW_RE = re.compile(
    r"^(?:[A-Za-z_]\w*::)*Window_\w*(?:Text|Message|Command|Choice|Menu|Prompt)"
    r"\w*(?:\.[a-z_]\w*[!?]?)?$", re.I)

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
_KEYWORDS = {
    "if", "unless", "while", "until", "case", "when", "then", "else",
    "elsif", "end", "do", "begin", "rescue", "ensure", "retry", "return",
    "yield", "next", "break", "redo", "true", "false", "nil", "self",
    "super", "and", "or", "not", "def", "class", "module", "in", "for",
}


def _name_tokens(name):
    """`pbDrawTextPositions` / `text_pos` / `@textPos` → 小写词元列表。"""
    s = re.sub(r"^[@$]+", "", str(name or ""))
    s = re.sub(r"[^A-Za-z0-9]+", " ", s)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return [t.lower() for t in s.split() if t]


def _token_has_ui_word(token):
    if not token or token in _UI_STOP_NAMES:
        return False
    for w in _UI_NOUNS:
        if token == w or token.startswith(w) or token.endswith(w):
            return True
    return False


def _is_ui_name(name):
    """名字里带 UI 语义词（text/message/label/command/menu…）→ 显示相关。"""
    toks = _name_tokens(name)
    if not toks:
        return False
    return any(_token_has_ui_word(t) for t in toks)


def _park_callee(callee):
    return str(callee or "").split(".")[-1].split("::")[-1]


def _is_visible_callee(callee, ctx):
    """返回 (是否显示调用, 判定方式说明)。"""
    raw = str(callee or "").lstrip("@$")
    last = _park_callee(raw)
    if not last:
        return False, ""
    if _matches(last, ctx.get("extra_calls")) or \
            _matches(raw, ctx.get("extra_calls")):
        return True, "rule_call:%s" % last
    if _VISIBLE_NAME_RE.match(last):
        return True, "call:%s" % last
    if _VISIBLE_WINDOW_RE.match(raw) or _GENERIC_WINDOW_RE.match(raw):
        return True, "window:%s" % raw
    toks = _name_tokens(last)
    if not toks or toks[0] in _CALL_BLOCK_FIRST:
        return False, ""
    if any(_token_has_ui_word(t) for t in toks):
        return True, "ui_call:%s" % last
    return False, ""


def _var_is_text(name, containers, ctx):
    """变量 / 赋值目标是否属于显示文案容器。返回 (bool, 说明)。"""
    n = str(name or "").lstrip("@$")
    if not n:
        return False, ""
    if n in containers:
        return True, "container:%s" % n
    if _matches(n, ctx.get("extra_vars")):
        return True, "rule_var:%s" % n
    if _matches(n, ctx.get("extra_assign")):
        return True, "rule_assign:%s" % n
    # 全大写常量（MENU_WINDOWSKINS / SPEECH_* 之类）默认不当文案变量，除非用户规则点名
    if re.fullmatch(r"[A-Z][A-Z0-9_]*", n):
        return False, ""
    toks = _name_tokens(n)
    if toks and toks[0] in _VAR_BLOCK_FIRST:
        return False, ""
    if _is_ui_name(n):
        return True, "ui_var:%s" % n
    return False, ""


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
        if ch == "#":
            j = text.find("\n", i)
            if j < 0:
                j = n
            _mask_range(mask, i, j)
            i = j
            continue
        if ch == "=" and text.startswith("=begin", i) and \
                (i == 0 or text[i - 1] == "\n"):
            j = text.find("\n=end", i)
            j = n if j < 0 else text.find("\n", j + 1)
            if j < 0:
                j = n
            _mask_range(mask, i, j)
            i = j
            continue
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
                    buf.append("#{}")          # 保留插值占位，拼模板时变成 *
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
    if "\x1b" in s:                     # 控制台 ANSI 输出，不是游戏界面文案
        return False
    if re.match(r"^\.[A-Za-z0-9]{1,6}$", st):
        return False
    if _EXT_RE.search(st) and " " not in st:
        return False
    if "/" in st and " " not in st:
        return False
    if _LOWER_ID_RE.match(st):
        return False
    # 无空格且含下划线的写法（TV_Scene_Reporter / item_key 这类标识符）不是文案
    if " " not in st and "_" in st:
        return False
    eff = _CTRL_RE.sub("", s)
    eff = re.sub(r"%(?:[-+0# ]*\d*(?:\.\d+)?[diouxXeEfgGscp%])", "", eff)
    eff = re.sub(r"\{\d+\}", "", eff).strip()
    if not _LETTER_RE.search(eff):
        return False
    if re.fullmatch(r"[\s0-9a-fA-FxXeE,.;:/()%+\-*#]*", eff):
        return False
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


def _match_paren(mask, open_pos, end_limit=None):
    """mask 里 open_pos 处 `(` 的配对 `)` 下标；找不到返回 -1。"""
    n = len(mask) if end_limit is None else min(len(mask), end_limit)
    d = 0
    for i in range(open_pos, n):
        c = mask[i]
        if c == "(":
            d += 1
        elif c == ")":
            d -= 1
            if d == 0:
                return i
    return -1


def _assign_target(prefix):
    """字面量前缀若是赋值 / 追加目标，返回 (目标名, 运算符)；否则 ("", "")。"""
    s = str(prefix or "").rstrip()
    if not s or s.endswith(("==", "!=", ">=", "<=", "=>", "=~", "!~")):
        return "", ""
    op = ""
    for cand in ("||=", "+=", "<<", "="):
        if s.endswith(cand):
            op = cand
            break
    if not op:
        return "", ""
    lhs = s[:-len(op)].rstrip()
    if not lhs or lhs.endswith(("=", "!", ">", "<", "+", "-", "*", "/", "%",
                                "|", "&", ",", "?", ":")):
        return "", ""
    m = re.search(r"([A-Za-z_]\w*)\s*$", lhs)
    if not m:
        # 索引赋值：text[i] = [...] / table[key][sub] = "..." → 取容器变量名
        # （text[i] = ["A","B"] 这类按表格存放的界面文案，靠容器语义名识别）
        base = re.sub(r"(?:\s*\[[^\]]*\])+\s*$", "", lhs)
        m = re.search(r"(?:^|[^\w])([@$]?[A-Za-z_]\w*)\s*$", base)
    if not m or m.group(1) in _KEYWORDS:
        return "", ""
    return m.group(1).lstrip("@$"), op


def _scope_ranges(mask):
    """按 `def` 行把源码切成近似方法作用域（数据流传播只在方法内做）。"""
    defs = [m.start() for m in re.finditer(r"(?m)^[ \t]*def\s+", mask)]
    if not defs:
        return [(0, len(mask))]
    ranges = []
    if defs[0] > 0:
        ranges.append((0, defs[0]))
    for i, pos in enumerate(defs):
        end = defs[i + 1] if i + 1 < len(defs) else len(mask)
        ranges.append((pos, end))
    return ranges


def _collect_containers(mask, start, end, ctx):
    """收集这个方法作用域里「传给显示调用 / 显示赋值的变量名」。"""
    cont = set()
    seg_end = min(len(mask), end)
    for m in re.finditer(r"\(", mask[start:seg_end]):
        pos = start + m.start()
        callee = _callee_before(mask, pos)
        ok, _why = _is_visible_callee(callee, ctx)
        if not ok:
            last = _park_callee(callee)
            # 也收集 `.text = var` 右侧的变量
            continue
        close = _match_paren(mask, pos, seg_end)
        if close < 0:
            continue
        args = mask[pos + 1:close]
        # ★ 只看「直接参数」里的变量：嵌套调用（如 pbMessage(_INTL(..., var))）
        #   里的 var 是把数据交给 _INTL 格式化，不是显示文案本身。
        pdepth = 0
        k = 0
        na = len(args)
        while k < na:
            c = args[k]
            if c == "(":
                pdepth += 1
                k += 1
                continue
            if c == ")":
                pdepth = max(0, pdepth - 1)
                k += 1
                continue
            if pdepth == 0 and (c.isalpha() or c in "_@$"):
                m2 = re.match(r"[@$]?[A-Za-z_][A-Za-z0-9_]*", args[k:])
                if m2:
                    name = m2.group(0)
                    endk = k + len(name)
                    nxt = args[endk:endk + 1]
                    prev = args[k - 1:k] if k > 0 else ""
                    if not (prev.isalnum() or prev in "_.$@") and \
                            nxt not in ("(", "!", "?", ".") and \
                            not re.match(r"^[A-Z]", name.lstrip("@$")):
                        raw = name.lstrip("@$")
                        if raw and raw not in _KEYWORDS:
                            cont.add(name)
                            cont.add(raw)
                    k = endk
                    continue
            k += 1
    # `.text = msg` / `.label = txt` 这类：右侧单变量也是文案来源
    for m in re.finditer(
            r"\.([A-Za-z_]\w*)[ \t]*=[ \t]*(?![=])"
            r"([@$]?[a-z_][A-Za-z0-9_]*)(?![\w!?(.])", mask[start:seg_end]):
        prop = m.group(1)
        if _is_ui_name(prop):
            var = m.group(2)
            cont.add(var)
            cont.add(var.lstrip("@$"))
    return cont


def _add_hit(out, key, rel, line, reason="", tag=""):
    rec = out.setdefault(key, {"files": [], "lines": [], "count": 0,
                               "reasons": [], "tags": []})
    rec["count"] += 1
    if len(rec["files"]) < 8 and rel not in rec["files"]:
        rec["files"].append(rel)
    if len(rec["lines"]) < 8:
        rec["lines"].append(int(line))
    r = str(reason or "")
    rs = rec.setdefault("reasons", [])
    if r and len(rs) < 8 and r not in rs:
        rs.append(r)
    if tag:
        tg = rec.setdefault("tags", [])
        if tag not in tg and len(tg) < 4:
            tg.append(tag)


def _context_of(mask, depth, rec, containers, ctx):
    """判定字面量上下文 → ("match"|"excluded"|"unmatched", 说明, 上下文信息)。"""
    start, end = rec["start"], rec["end"]
    s, e = _stmt_bounds(mask, depth, start, end)
    before = mask[s:start]
    after = mask[end:e]
    if _SPRITE_INDEX_RE.search(before.rstrip()):
        return "excluded", "", {}
    if _HASH_KEY_AFTER_RE.match(after):
        return "excluded", "", {}
    if after.lstrip().startswith("."):
        return "excluded", "", {}
    # 拼接 / 格式化后的字符串与字面量不再相等，映射表命中不了
    if re.match(r"\s*[+%]", after):
        return "excluded", "", {}
    if re.search(r"[+]\s*$", before) and not re.search(r"\(\s*$", before):
        return "excluded", "", {}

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
                return "excluded", "", {}
            if op == "(":
                callee = _callee_before(mask, pos)
                last = _park_callee(callee)
                ok, why = _is_visible_callee(callee, ctx)
                if ok:
                    return "match", why, {"kind": "call", "name": last}
                # textpos.push([...]) / arr.unshift([...]) 等容器追加
                if last.lower() in _PUSH_METHODS and "." in callee:
                    base = callee.rsplit(".", 1)[0]
                    bvar = base.rsplit("::", 1)[-1].split(".")[-1] \
                        .split("[")[0].strip().lstrip("@$")
                    hit, why2 = _var_is_text(bvar, containers, ctx)
                    if hit:
                        return "match", "push:%s(%s)" % (bvar, why2), \
                            {"kind": "push", "name": bvar}
                    return "unmatched", "", {"kind": "push", "name": bvar}
                return "unmatched", "", {"kind": "call", "name": last}
            # op == "["：数组元素，继续看外层是不是可见调用 / 容器赋值
            continue
        first_pos = stack[0][1]
        prefix = mask[s:first_pos]
        tgt, op = _assign_target(prefix)
        if not tgt:
            return "unmatched", "", {"kind": "array", "name": ""}
        hit, why = _var_is_text(tgt, containers, ctx)
        if hit:
            return "match", "array:%s(%s%s)" % (tgt, why,
                                                "" if op == "=" else " " + op), \
                {"kind": "array", "name": tgt}
        return "unmatched", "", {"kind": "assign", "name": tgt}

    # 没有未闭合括号：右值赋值 / 无括号调用
    tgt, op = _assign_target(before)
    if tgt:
        hit, why = _var_is_text(tgt, containers, ctx)
        if hit:
            return "match", "assign:%s(%s)" % (tgt, why), \
                {"kind": "assign", "name": tgt}
        return "unmatched", "", {"kind": "assign", "name": tgt}
    m = re.search(
        r"([@$]?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*[!?]?)*)\s*$", before)
    if m:
        callee = m.group(1)
        last = _park_callee(callee)
        # 无括号写法：textpos.push "..." / arr.unshift "..."
        if last.lower() in _PUSH_METHODS and "." in callee:
            base = callee.rsplit(".", 1)[0].rsplit("::", 1)[-1]
            bvar = base.split(".")[-1].split("[")[0].strip().lstrip("@$")
            hit, why2 = _var_is_text(bvar, containers, ctx)
            if hit:
                return "match", "push:%s(%s)" % (bvar, why2), \
                    {"kind": "push", "name": bvar}
            return "unmatched", "", {"kind": "push", "name": bvar}
        ok, why = _is_visible_callee(callee, ctx)
        if ok:
            return "match", why, {"kind": "call", "name": last}
        return "unmatched", "", {"kind": "call", "name": last}
    return "unmatched", "", {"kind": "other", "name": ""}


# ================================================================
# 拼接句：合成句（模板）/ 片段
# ================================================================
_BOUND_RE = re.compile(
    r'<<=|\+=|\|\|=|<<|(?<![=<>!])=(?!=)|[;,\n(\[{]')
_TAIL_BOUND_RE = re.compile(
    r'<<=|\+=|\|\|=|<<|(?<![=<>!])=(?!=)|[;,\n)\]}=]')
_VARISH_RE = re.compile(r'[A-Za-z0-9_@$]')


def _stmt_is_text(seg_mask, containers, ctx):
    """整条语句（masked 源码）是否属于显示文案上下文。

    覆盖：赋值 / 追加到 UI 变量（含索引赋值 `text[i] = ...`）、
    `textpos.push(...)` 等 push 到文本容器、可见显示调用参数。
    """
    if not seg_mask or not seg_mask.strip():
        return False
    m = re.search(r'<<=|\+=|\|\|=|<<|(?<![=<>!~])=(?!=)', seg_mask)
    if m:
        tgt, _op = _assign_target(seg_mask[:m.start()] + m.group(0))
        if tgt and _var_is_text(tgt, containers, ctx)[0]:
            return True
    for m2 in re.finditer(
            r'([@$]?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*[!?]?)*)\s*\.\s*'
            r'([A-Za-z_]\w*[!?]?)\s*[\( ]', seg_mask):
        recv, meth = m2.group(1), m2.group(2)
        if meth.lower() in _PUSH_METHODS:
            base = recv.split('.')[-1].split('::')[-1].lstrip('@$')
            if _var_is_text(base, containers, ctx)[0]:
                return True
    for m3 in re.finditer(
            r'([@$]?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*[!?]?)*)\s*\(', seg_mask):
        callee = m3.group(1)
        last = _park_callee(callee)
        if last in _KEYWORDS or last in _CALL_BLOCK_FIRST:
            continue
        if _is_visible_callee(callee, ctx)[0]:
            return True
    return False


def _split_string_chains(recs, mask):
    """把同一语句里的字符串字面量按「拼接链」分组（逗号/分号/=> 分链）。"""
    chains, cur = [], []
    for rec in recs:
        if cur and re.search(r'[,;:?]|=>', mask[cur[-1]["end"]:rec["start"]]):
            chains.append(cur)
            cur = []
        cur.append(rec)
    if cur:
        chains.append(cur)
    return chains


def _interp_to_star(body):
    """双引号串正文里的 `#{...}` → `*`（拼模板用）。"""
    out = []
    i, n = 0, len(body)
    while i < n:
        c = body[i]
        if c == "\\" and i + 1 < n:
            out.append(body[i:i + 2])
            i += 2
            continue
        if c == "#" and i + 1 < n and body[i + 1] == "{":
            depth, j = 1, i + 2
            while j < n and depth > 0:
                if body[j] == "{":
                    depth += 1
                elif body[j] == "}":
                    depth -= 1
                j += 1
            out.append("*")
            i = j
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _lit_of(rec, spans):
    """字符串字面量的文本；在 `_INTL` 内返回 None（当占位变量）。"""
    if _in_spans(rec["start"], spans):
        return None
    body = rec["body"]
    if rec["interp"]:
        body = _interp_to_star(body)
    if rec["quote"] == '"':
        return _unescape_double(body)
    return _unescape_single(body)


def _head_has_var(text, mask, stmt_s, first_start):
    head = mask[stmt_s:first_start]
    last = None
    for m in re.finditer(_BOUND_RE, head):
        last = m
    hs = stmt_s + (last.end() if last else 0)
    seg = mask[hs:first_start]
    return "+" in seg and bool(_VARISH_RE.search(seg))


def _tail_has_var(text, mask, last_end, stmt_e):
    tail = mask[last_end:stmt_e]
    m = _TAIL_BOUND_RE.search(tail)
    te = last_end + (m.start() if m else len(tail))
    seg = mask[last_end:te]
    return "+" in seg and bool(_VARISH_RE.search(seg))


def _chain_template(text, mask, chain, stmt_s, stmt_e, spans):
    """把一条拼接链拼成「模板/合成句」：字面量保留，变量与插值占 `*`。"""
    first, last = chain[0], chain[-1]
    parts = []
    if _head_has_var(text, mask, stmt_s, first["start"]):
        parts.append("*")
    for i, rec in enumerate(chain):
        lit = _lit_of(rec, spans)
        parts.append("*" if lit is None else lit)
        if i + 1 < len(chain):
            gap = mask[rec["end"]:chain[i + 1]["start"]]
            if _VARISH_RE.search(gap):
                parts.append("*")
    if _tail_has_var(text, mask, last["end"], stmt_e):
        parts.append("*")
    tmpl = re.sub(r"\*+", "*", "".join(parts)).strip()
    if "*" in tmpl.strip("*"):
        pass
    return tmpl


_CONT_TEXT = (",", "+", "=", "(", "[", "{", ".", "\\", "&&", "||",
              "and", "or", "?", ":")


def _stmt_bounds_text(text, start, end):
    """按**原始源码**确定语句 [s, e)：字符串里的运算符不算续行。

    `_stmt_bounds` 用遮蔽后的 mask 判断续行，字符串被遮成空格后
    行尾的 `+ "<br>"` 会变成落单的 `+`，把下一行错误并进来；拼接句
    判定必须按原文，否则不同语句的字符串会被拼到一起。
    """
    n = len(text)
    ls = text.rfind("\n", 0, start) + 1
    s = ls
    for _ in range(10):
        if s == 0:
            break
        prev_end = s - 1
        pls = text.rfind("\n", 0, prev_end) + 1
        prev = text[pls:prev_end].strip()
        if not prev or prev.startswith("#"):
            break
        cur_ls = text.rfind("\n", 0, start) + 1
        if text[cur_ls:start].lstrip().startswith((".", "&.")):
            s = pls
            continue
        if prev.endswith(_CONT_TEXT):
            s = pls
            continue
        break
    le = text.find("\n", end)
    e = n if le < 0 else le
    for _ in range(10):
        if e >= n:
            break
        line_txt = text[text.rfind("\n", 0, e) + 1:e].rstrip()
        # 行尾是字符串引号时已经写完，不是续行；只有落单运算符才算
        if line_txt.endswith(_CONT_TEXT) and \
                not line_txt.endswith(("'", '"')):
            nxt = text.find("\n", e + 1)
            e = n if nxt < 0 else nxt
            continue
        nxt_start = e + 1
        if nxt_start < n:
            nxt_end = text.find("\n", nxt_start)
            nxt_end = n if nxt_end < 0 else nxt_end
            if text[nxt_start:nxt_end].lstrip().startswith((".", "&.")):
                e = nxt_end
                continue
        break
    return s, e


def _template_visible(tmpl):
    """模板 / 合成句是否像玩家可见文案（`*` 视作占位符）。"""
    if not tmpl or len(tmpl.strip()) < 3:
        return False
    if tmpl.count("*") > 3:
        return False
    probe = tmpl.replace("*", " ")
    probe = _CTRL_RE.sub(" ", probe)
    words = re.findall(r"[A-Za-z][A-Za-z'’\-]*", probe)
    if not words:
        return False
    if len(words) < 2 and len("".join(words)) < 5:
        return False
    return _looks_visible(tmpl.replace("*", "x"))


def _scan_concat_stmt(text, mask, recs, stmt_s, stmt_e, spans, out, rel):
    """扫描一条文本上下文语句里的拼接链 → 合成句（tag composite）与片段（tag fragment）。

    返回被链消费掉的字符串起点集合（调用方不再对该字面量做单条判定）。
    """
    handled = set()
    if all(_in_spans(r["start"], spans) for r in recs):
        return handled
    line = text.count("\n", 0, recs[0]["start"]) + 1
    for chain in _split_string_chains(recs, mask):
        if all(_in_spans(r["start"], spans) for r in chain):
            continue
        lits = [_lit_of(r, spans) for r in chain]
        natural = any(l and len(l.strip()) >= 3 and _looks_visible(l)
                      for l in lits)
        if not natural:
            continue
        tmpl = _chain_template(text, mask, chain, stmt_s, stmt_e, spans)
        is_concat = ("*" in tmpl) or len(chain) > 1
        if not is_concat:
            continue
        if _template_visible(tmpl):
            _add_hit(out, tmpl, rel, line,
                     "concat:" + ("template" if "*" in tmpl else "literal"),
                     tag="composite")
        for r in chain:
            handled.add(r["start"])
            lit = _lit_of(r, spans)
            if lit and "*" not in lit and len(lit.strip()) >= 3 and _looks_visible(lit):
                _add_hit(out, lit, rel, line, "concat:fragment", tag="fragment")
    return handled


def _add_candidate(sink, key, rel, line, info, text, s, e):
    if sink is None:
        return
    rec = sink.setdefault(key, {"key": key, "count": 0, "files": [],
                                "lines": [], "contexts": [], "snippets": []})
    rec["count"] += 1
    if len(rec["files"]) < 5 and rel not in rec["files"]:
        rec["files"].append(rel)
    if len(rec["lines"]) < 5:
        rec["lines"].append(int(line))
    label = "%s:%s" % (info.get("kind") or "other",
                       info.get("name") or "")
    if len(rec["contexts"]) < 6 and label not in rec["contexts"]:
        rec["contexts"].append(label)
    if len(rec["snippets"]) < 3:
        snip = " ".join(str(text[s:e]).split())
        if len(snip) > 200:
            snip = snip[:197] + "..."
        if snip not in rec["snippets"]:
            rec["snippets"].append(snip)


def _ctx_from_rules(rules):
    r = rules or {}
    return {
        "extra_calls": list(r.get("extra_calls") or []),
        "extra_vars": list(r.get("extra_vars") or []),
        "extra_assign": list(r.get("extra_assign") or []),
        "ignore": list(r.get("ignore") or []),
        "include_candidates": bool(r.get("include_candidates", False)),
    }


def _make_ctx(rules=None):
    """兼容旧调用：把规则 dict 转成上下文参数。"""
    return _ctx_from_rules(rules)


# ================================================================
# 扫描脚本 + 插件
# ================================================================
def _skip_generated(rel, text):
    if "RawTextTranslator" in os.path.basename(str(rel or "")):
        return True
    if text and (MARKER in text[:400] or "module RawTextTranslator" in text[:800]):
        return True
    return False


def scan_text(text, rel, out, rules=None, candidates=None,
              include_candidates=False):
    """扫描一份 Ruby 源码，把命中的硬编码可见文本登记进 out。

    通用识别（不固定具体函数名）：
      1. 已知 Essentials 显示函数 + 语义名字（名字含 text/message/label/command…）；
      2. 变量传播：传给显示调用 / `.text =` 的变量（如 textpos、commands），
         它的 `变量 = [...]`、`变量 << [...]`、`变量.push([...])` 都算显示文案；
      3. 自定义规则 rules.json 的 extra_calls / extra_vars / extra_assign；
      4. discover 模式额外记录未命中的「像玩家文案」的候选串。
    """
    if not text or _skip_generated(rel, text):
        return 0
    mask, strings = _scan_source(text)
    if not strings:
        return 0
    ctx = _ctx_from_rules(rules)
    spans = _intl_spans(text)
    depth = _depth_prefix(mask)
    scopes = _scope_ranges(mask)
    scope_starts = [a for a, _b in scopes]
    envs = [_collect_containers(mask, a, b, ctx) for a, b in scopes]
    hits = 0
    # ---- 拼接句：文本上下文里的 + / << / 插值链 → 合成句（模板）+ 片段 ----
    handled = set()
    groups = {}
    for rec in strings:
        s, e = _stmt_bounds_text(text, rec["start"], rec["end"])
        groups.setdefault((s, e), []).append(rec)
    for (s, e), recs in groups.items():
        # @sprites["xxx"] / @window["xxx"] 之类资源键不是文案，不能进拼接链
        recs = [r for r in recs
                if not _SPRITE_INDEX_RE.search(
                    mask[max(0, r["start"] - 60):r["start"]].rstrip())]
        if not recs:
            continue
        recs.sort(key=lambda r: r["start"])
        seg = mask[s:e]
        if not (any(r["interp"] for r in recs) or "+" in seg or "<<" in seg):
            continue
        idx = bisect.bisect_right(scope_starts, recs[0]["start"]) - 1
        containers = envs[idx] if 0 <= idx < len(envs) else set()
        if not _stmt_is_text(seg, containers, ctx):
            continue
        handled |= _scan_concat_stmt(text, mask, recs, s, e, spans, out, rel)
    hits += len(handled)

    for rec in strings:
        if rec["interp"]:
            continue
        if rec["start"] in handled:
            continue
        if _in_spans(rec["start"], spans):
            continue
        body = rec["body"]
        key = _unescape_double(body) if rec["quote"] == '"' \
            else _unescape_single(body)
        if not _looks_visible(key):
            continue
        if _matches(key, ctx["ignore"]):
            continue
        idx = bisect.bisect_right(scope_starts, rec["start"]) - 1
        containers = envs[idx] if 0 <= idx < len(envs) else set()
        state, why, info = _context_of(mask, depth, rec, containers, ctx)
        if state == "excluded":
            continue
        line = text.count("\n", 0, rec["start"]) + 1
        if state == "match":
            _add_hit(out, key, rel, line, why)
            hits += 1
        else:
            s, e = _stmt_bounds(mask, depth, rec["start"], rec["end"])
            _add_candidate(candidates, key, rel, line,
                           info or {"kind": "other", "name": ""}, text, s, e)
            if include_candidates:
                _add_hit(out, key, rel, line,
                         "candidate:%s:%s" % (
                             (info or {}).get("kind") or "other",
                             (info or {}).get("name") or ""))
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


def _top_contexts(candidates):
    """候选串按上下文分组（给 discover 报告 / 规则建议）。"""
    groups = {}
    for rec in (candidates or {}).values():
        for ctx_label in rec.get("contexts") or []:
            g = groups.setdefault(ctx_label, {"label": ctx_label, "strings": 0,
                                               "samples": []})
            g["strings"] += 1
            if len(g["samples"]) < 3:
                g["samples"].append(rec["key"])
    rows = sorted(groups.values(), key=lambda r: (-r["strings"], r["label"]))
    return rows


def scan_game(game, rules=None, candidate_sink=None,
              include_candidates=False):
    """扫描全部脚本 + 插件 → (out, stats)。"""
    if rules is None:
        rules = load_rules(game)
    ctx = _ctx_from_rules(rules)
    if candidate_sink is None:
        candidate_sink = {}
    out = {}
    stats = {"scripts": 0, "plugins": 0, "hits": 0, "candidates": 0,
             "rules_file": rules.get("file") or rules_path(game),
             "include_candidates": bool(include_candidates or
                                        ctx.get("include_candidates"))}
    for rel, text in _script_entries(game):
        if _skip_generated(rel, text):
            continue
        stats["scripts"] += 1
        stats["hits"] += scan_text(text, rel, out, rules=rules,
                                   candidates=candidate_sink,
                                   include_candidates=include_candidates or
                                   ctx.get("include_candidates"))
    for rel, text in _plugin_entries(game):
        if _skip_generated(rel, text):
            continue
        stats["plugins"] += 1
        stats["hits"] += scan_text(text, rel, out, rules=rules,
                                   candidates=candidate_sink,
                                   include_candidates=include_candidates or
                                   ctx.get("include_candidates"))
    stats["candidates"] = len(candidate_sink)
    stats["top_contexts"] = _top_contexts(candidate_sink)[:12]
    return out, stats


def work_path(game):
    d = MC.cache_dir(game)
    return os.path.join(d, WORK_FILE)


# ================================================================
# extract
# ================================================================
def extract(game, include_candidates=False):
    rules = load_rules(game)
    sink = {}
    out, stats = scan_game(game, rules=rules, candidate_sink=sink,
                           include_candidates=include_candidates)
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
                   "count": rec["count"],
                   "reasons": rec.get("reasons") or [],
                   "tags": rec.get("tags") or []}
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
          "hits": stats["hits"], "candidates": stats["candidates"],
          "include_candidates": stats["include_candidates"],
          "rules_file": stats["rules_file"],
          "rules_exists": bool(rules.get("exists")),
          "top_contexts": stats["top_contexts"],
          "samples": [{"key": k, "meta": meta[k]}
                      for k in sorted(items)[:20]]}
    try:
        rdir = os.path.join(CM.state_dir(game), "rawtext")
        os.makedirs(rdir, exist_ok=True)
        CM.json_write(os.path.join(rdir, "extract_report.json"), st)
    except Exception:
        pass
    return st


# ================================================================
# discover：找出所有「像玩家文案」的候选串 + 上下文，不预设函数名
# ================================================================
def _md_escape(s):
    return str(s).replace("`", "'").replace("\n", "\\n").replace("|", "\\|")


def discover(game, sample=200):
    rules = load_rules(game)
    sink = {}
    out, stats = scan_game(game, rules=rules, candidate_sink=sink,
                           include_candidates=False)
    candidates = sorted(sink.values(), key=lambda r: (-r["count"], r["key"]))
    rows = _top_contexts(sink)
    report_dir = CM.reports_dir(game)
    rp = os.path.join(report_dir, "rawtext_discover.md")
    jp = os.path.join(CM.state_dir(game), "rawtext", "discover.json")
    lines = ["# 硬编码文本发现报告（rawtext discover）", "",
             "- 已识别（会/已进工作单）：**%d** 条" % len(out),
             "- 未命中上下文、但像玩家文案的候选：**%d** 条" % len(sink),
             "- 自定义规则：`%s`（%s）" % (
                 stats.get("rules_file"),
                 "存在" if rules.get("exists") else "不存在，可按需新建"),
             "",
             "> 候选只表示「看起来像文案但没命中显示上下文」，**不是自动翻译清单**。",
             "> 把实际是显示入口的方法 / 变量 / 赋值目标加进规则文件后重跑",
             "> `rawtext extract`；或确认全部是可见文案时直接 ",
             "> `rawtext extract --include-candidates`。", ""]
    if rows:
        lines += ["## 候选上下文排行（加规则优先看这些）", "",
                  "| 上下文 | 候选串数 | 样例原文 |", "| --- | --- | --- |"]
        for r in rows[:40]:
            lines.append("| `%s` | %d | %s |" % (
                _md_escape(r["label"]), r["strings"],
                " / ".join("`%s`" % _md_escape(x) for x in r["samples"])))
        lines.append("")
    # 规则建议：按前缀归类
    call_names = []
    var_names = []
    assign_names = []
    for r in rows:
        kind, _, name = r["label"].partition(":")
        if kind == "call" and name:
            call_names.append(name)
        elif kind in ("push", "array") and name:
            var_names.append(name)
        elif kind == "assign" and name:
            assign_names.append(name)
    lines += ["## 规则文件模板", "",
              "写入 `%s`（`*` 支持通配）：" % stats.get("rules_file"), "",
              "```json", "{",
              '  "extra_calls": %s,' % json.dumps(call_names[:20],
                                                  ensure_ascii=False),
              '  "extra_vars": %s,' % json.dumps(
                  sorted(set(var_names))[:20], ensure_ascii=False),
              '  "extra_assign": %s,' % json.dumps(
                  sorted(set(assign_names))[:20], ensure_ascii=False),
              '  "ignore": [],',
              '  "include_candidates": false',
              "}", "```", ""]
    if candidates:
        lines += ["## 候选明细（最多 %d 条）" % sample, "",
                  "| 原文 | 次数 | 上下文 | 位置 / 语句 |", "| --- | --- | --- | --- |"]
        for rec in candidates[:sample]:
            loc = ""
            if rec.get("files"):
                loc = "%s:%s" % (rec["files"][0],
                                 (rec.get("lines") or ["?"])[0])
            if rec.get("snippets"):
                loc += " · `%s`" % _md_escape(rec["snippets"][0])
            lines.append("| `%s` | %d | %s | %s |" % (
                _md_escape(rec["key"]), rec["count"],
                "、".join("`%s`" % _md_escape(c) for c in rec.get("contexts") or []),
                loc))
        lines.append("")
    try:
        with open(rp, "w", encoding="utf-8", newline="") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        rp = ""
    try:
        os.makedirs(os.path.dirname(jp), exist_ok=True)
        CM.json_write(jp, {
            "matched": sorted(out),
            "candidate_count": len(candidates),
            "contexts": rows,
            "candidates": candidates[:2000],
            "rules_file": stats.get("rules_file"),
        })
    except Exception:
        jp = ""
    return {"ok": True, "matched": len(out), "candidates": len(candidates),
            "report": rp, "json": jp, "rules_file": stats.get("rules_file"),
            "top_contexts": rows[:12],
            "samples": [{"key": r["key"], "count": r["count"],
                         "contexts": r["contexts"]}
                        for r in candidates[:20]]}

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

  # 片段兜底：整串 / 模板都没命中时，把已知片段替换成中文（按片段长度降序）
  FRAGMENTS = {
__FRAGMENTS__
  }.freeze

  # 合成句（模板）映射：键里的 * 是动态片段占位，先整串精确匹配、再模板、最后片段兜底
  TEMPLATES = [
__TEMPLATES__
  ].freeze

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
      hit = TABLE[text]
      return hit if hit
      return text if text !~ /[A-Za-z]/
      TEMPLATES.each do |re, dst, lead|
        m = re.match(text)
        next if !m
        caps = m.captures
        next if caps.any? { |c| c.nil? || c.length > 60 || c.include?(",") || c.include?("\n") }
        # 以 * 开头的模板：开头捕获通常只是颜色/控制标签（不是整段英文）
        next if lead && caps[0].length > 24
        return text.sub(re, dst)
      end
      @frag_re ||= {}
      FRAGMENTS.each do |src, dst|
        next if !text.include?(src)
        re = (@frag_re[src] ||= begin
          s = Regexp.escape(src)
          s = "(?<![A-Za-z])" + s if src =~ /\A[A-Za-z]/
          s = s + "(?![A-Za-z])" if src =~ /[A-Za-z]\z/
          Regexp.new(s)
        end)
        text = text.gsub(re) { dst }
      end
      text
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


def _template_ruby(src, dst):
    """合成句模板 → (Ruby 正则源码, Ruby 替换串源码)；`*` 占位数量不一致返回 None。"""
    n = src.count("*")
    if n == 0 or dst.count("*") != n:
        return None
    parts = src.split("*")
    dparts = dst.split("*")
    rexpr = "Regexp.new(" + _ruby_lit(r"\A")
    for i, p in enumerate(parts):
        if i:
            rexpr += ' + "(.+?)"'
        if p:
            rexpr += " + Regexp.escape(" + _ruby_lit(p) + ")"
    rexpr += " + " + _ruby_lit(r"\z") + ", Regexp::MULTILINE)"
    rep = ""
    for i, p in enumerate(dparts):
        if i:
            rep += "\\" + str(i)
        rep += p
    return rexpr, _ruby_lit(rep)


def render_script(table, fragments=None, templates=None):
    """table: {原文: 译文}；fragments: {片段: 译文}；templates: [(模板, 译文), ...]。

    → RawTextTranslator Ruby 源码。translate 顺序：整串精确 TABLE →
    模板 TEMPLATES → 片段兜底 FRAGMENTS。
    """
    lines = []
    for src in sorted(table):
        dst = table[src]
        lines.append("    %s => %s,\n" % (_ruby_lit(src), _ruby_lit(dst)))
    frag_lines = []
    for src in sorted(fragments or {}, key=lambda s: (-len(s), s)):
        frag_lines.append("    %s => %s,\n" % (
            _ruby_lit(src), _ruby_lit((fragments or {})[src])))
    tmpl_lines = []
    for src, dst in (templates or []):
        r = _template_ruby(src, dst)
        if not r:
            continue
        tmpl_lines.append("    [%s, %s, %s],\n" % (
            r[0], r[1], "true" if src.startswith("*") else "false"))
    mid = _SCRIPT_MID.replace("__FRAGMENTS__", "".join(frag_lines))
    mid = mid.replace("__TEMPLATES__", "".join(tmpl_lines))
    return _SCRIPT_HEAD + "".join(lines) + mid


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
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    templates = []
    fragments = {}
    for k, d in table.items():
        if "*" in k:
            if "*" in d and k.count("*") == d.count("*"):
                lead = k.startswith("*")
                words = re.findall(r"[A-Za-z][A-Za-z'’\-]*", k[1:]) if lead else []
                # 以 * 开头的单占位短片段（颜色标签 + 一两个词）只走片段兜底，
                # 不当整串模板，避免把整段英文当作开头捕获吞掉
                if not (lead and k.count("*") == 1 and len(words) <= 2):
                    templates.append((k, d))
            continue
        if len(k.strip()) >= 2 and re.search(r"[A-Za-z]", k):
            fragments[k] = d
    templates.sort(key=lambda kv: (-len(kv[0]), kv[0]))
    source = render_script(table, fragments=fragments, templates=templates)
    inst = _install_script(game, source)
    if not inst:
        return {"ok": False, "error": "找不到可写入的脚本位置（既没有 "
                                      "Data/Scripts / loader 脚本目录，也没有 Scripts.rxdata）",
                "table": len(table), "total": len(items),
                "pending": pending, "merged": merged}
    st = {"ok": True, "table": len(table), "total": len(items),
          "pending": pending, "merged": merged,
          "fragments": len(fragments),
          "templates": sum(1 for kv in templates if _template_ruby(*kv)),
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
