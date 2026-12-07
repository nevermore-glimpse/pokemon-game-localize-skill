# -*- coding: utf-8 -*-
"""插件脚本文本：解包 → 提取 _INTL 文案 → 回写 → 编译回容器 → 校检。"""
import os
import re

import common as CM
import config
import game_scripts as GS
import script_intl as SI
import processor as PR

_CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff01-\uff60]")
_LETTERS = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{2,}")
_PATHLIKE = re.compile(r"^\s*(?:Graphics|Audio|Data|Fonts|PBS|Plugins)/", re.I)


def plugin_roots(game):
    """需要扫描的插件源码目录：解包目录优先，其次游戏自带 Plugins。"""
    roots = []
    for name in ("Plugins-p", "Plugins"):
        p = os.path.join(game, name)
        if os.path.isdir(p):
            roots.append(p)
    return roots


def iter_rb(game):
    seen = set()
    for root in plugin_roots(game):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames
                           if d not in ("backup_pkmn", "__pycache__")]
            for fn in sorted(filenames):
                if not fn.lower().endswith(".rb"):
                    continue
                p = os.path.join(dirpath, fn)
                rp = os.path.realpath(p)
                if rp in seen:
                    continue
                seen.add(rp)
                yield p


def _skip_string(s):
    if not s or not s.strip():
        return True
    if _CJK.search(s):
        return True
    if "#{" in s:
        return True
    if len(s.strip()) < 2:
        return True
    if _PATHLIKE.match(s):
        return True
    if not _LETTERS.search(s):
        return True
    # 纯资源名 / 变量名：没有空格且全是标识符风格
    st = s.strip()
    if " " not in st and re.match(r"^[A-Za-z0-9_./\\:-]+$", st):
        if not re.search(r"[a-z]{2,}[A-Z]?|[A-Z][a-z]{2,}", st):
            return True
    return False


def scan_file(path):
    """返回 {key: {"lines":[n], "raw":[...]}}。"""
    text = CM.read_text(path)
    out = {}
    for m in SI._LIT_RE.finditer(text):
        body = m.group(1)
        line = text.count("\n", 0, m.start()) + 1
        if SI.should_skip_line(SI.line_of(text, m.start())):
            continue
        try:
            key = SI.string_to_key(SI.unescape(body))
        except Exception:
            continue
        if _skip_string(key):
            continue
        rec = out.setdefault(key, {"lines": [], "raw": []})
        if line not in rec["lines"]:
            rec["lines"].append(line)
        if body not in rec["raw"]:
            rec["raw"].append(body)
    return out


def _work_name(game, path):
    rel = os.path.relpath(path, game).replace("\\", "/")
    rel = re.sub(r"[:*?\"<>|]", "_", rel)
    return rel.replace("/", "__") + ".json"


def unpack(game):
    res = GS.unpack_plugin_scripts(game, emit=CM.log)
    return res


def extract(game):
    """扫描插件源码，把待翻 _INTL 文案写成工作单。

    返回 {"files":..., "strings":..., "work":[...]}
    """
    work_dir = os.path.join(CM.state_dir(game), "plugin", "work")
    os.makedirs(work_dir, exist_ok=True)
    total = 0
    files = 0
    outs = []
    for path in iter_rb(game):
        found = scan_file(path)
        if not found:
            continue
        files += 1
        total += len(found)
        name = _work_name(game, path)
        out = os.path.join(work_dir, name)
        old = CM.json_read(out, {}) or {}
        old_items = old.get("items") if isinstance(old.get("items"), dict) else {}
        items = {}
        meta = {}
        for k, rec in found.items():
            items[k] = str(old_items.get(k) or "")
            meta[k] = rec
        payload = {
            "type": "plugin",
            "file": os.path.abspath(path),
            "section": "PLUGIN",
            "note": "只改 items 右边的译文；键是 Ruby 的 _INTL 字符串原文，"
                    "不要动。控制码（\\n、\\c[n]、{1}、#{…}）原样保留。",
            "items": items,
            "meta": meta,
        }
        CM.json_write(out, payload)
        outs.append(out)
    return {"files": files, "strings": total, "work": outs}


def apply(game):
    """把工作单里填好的译文写回 .rb 文件。返回统计。"""
    work_dir = os.path.join(CM.state_dir(game), "plugin", "work")
    st = {"files": 0, "changed": 0, "skipped": 0, "missing": 0, "backups": []}
    if not os.path.isdir(work_dir):
        return st
    for fn in sorted(os.listdir(work_dir)):
        if not fn.endswith(".json"):
            continue
        data = CM.json_read(os.path.join(work_dir, fn), {}) or {}
        path = str(data.get("file") or "")
        items = data.get("items") or {}
        table = {}
        for k, v in items.items():
            v = str(v or "").strip()
            if not v or v == k:
                st["skipped"] += 1
                continue
            table[SI.string_to_key(k)] = v
        if not table:
            continue
        if not os.path.isfile(path):
            st["missing"] += 1
            continue
        old = CM.read_text(path)
        new, n = SI.rewrite_text(old, table)
        if n and new != old:
            bak = CM.backup_file(path, "plugin")
            if bak:
                st["backups"].append(bak)
            CM.write_text(path, new)
            st["files"] += 1
            st["changed"] += n
        else:
            st["skipped"] += len(table)
    return st


def compile_back(game):
    from game_scripts import compile_back_plugin_scripts
    return compile_back_plugin_scripts(game, emit=CM.log)


def check(game, sample=30):
    """校检插件里是否还有未翻 / 控制码不一致。"""
    leftover = []
    total = 0
    for path in iter_rb(game):
        found = scan_file(path)
        if not found:
            continue
        total += len(found)
        for k, rec in found.items():
            leftover.append({"file": os.path.abspath(path),
                             "key": k, "lines": rec["lines"]})
    # 已翻条目的控制码比对
    bad_ctrl = []
    work_dir = os.path.join(CM.state_dir(game), "plugin", "work")
    if os.path.isdir(work_dir):
        for fn in sorted(os.listdir(work_dir)):
            if not fn.endswith(".json"):
                continue
            data = CM.json_read(os.path.join(work_dir, fn), {}) or {}
            for src, dst in (data.get("items") or {}).items():
                dst = str(dst or "").strip()
                if not dst or dst == src:
                    continue
                a = PR.control_symbols(src)
                b = PR.control_symbols(dst)
                if sorted(a) != sorted(b):
                    bad_ctrl.append({"src": src, "dst": dst,
                                     "src_ctrl": a, "dst_ctrl": b})
    return {"leftover": total, "samples": leftover[:sample],
            "control_mismatch": len(bad_ctrl), "ctrl_samples": bad_ctrl[:sample]}
