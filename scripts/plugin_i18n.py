# -*- coding: utf-8 -*-
"""插件 _INTL 文本：扫描 → 缺失项补进 SCRIPT_TEXTS.txt 缓存工作单 → 校检。

新流程（2026-12 起）：
  · **不回填插件源码**，也不重编译 PluginScripts.rxdata。插件里的 `_INTL("…")`
    仍然按原文键去查语言表；只要把缺失的原文补进 SCRIPT_TEXTS.txt（以及
    `Text_chinese_cache/SCRIPT_TEXTS.json` 工作单），走正常句子翻译 + 编译
    语言包，游戏就会显示中文。
  · 索引图片 / 资源名的 `_INTL`（如
    `@sprites["memo"].bitmap = RPG::Cache.load_bitmap(@directory, _INTL("memo"))`）
    一律保持原文，不提取、不翻译。
"""
import os
import re

import common as CM
import config
import game_scripts as GS
import intl_text as IT
import parser as P
import script_intl as SI
import manual_cache as MC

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
    """返回 {key: {"lines":[n], "raw":[...]}}（已跳过索引图片 / 资源名行）。"""
    text = CM.read_text(path)
    out = {}
    for m in SI._LIT_RE.finditer(text):
        body = m.group(1)
        if SI.should_skip_intl(text, m.start()):
            continue
        try:
            key = SI.string_to_key(SI.unescape(body))
        except Exception:
            continue
        if _skip_string(key):
            continue
        line = text.count("\n", 0, m.start()) + 1
        rec = out.setdefault(key, {"lines": [], "raw": []})
        if line not in rec["lines"]:
            rec["lines"].append(line)
        if body not in rec["raw"]:
            rec["raw"].append(body)
    return out


def scan_plugins(game):
    """扫描全部插件脚本 → {key: {"files": [...], "lines": [...], "raw": [...]}}。"""
    out = {}
    files = 0
    for path in iter_rb(game):
        found = scan_file(path)
        if not found:
            continue
        files += 1
        rel = os.path.relpath(path, game).replace("\\", "/")
        for key, rec in found.items():
            item = out.setdefault(key, {"files": [], "lines": [], "raw": []})
            if rel not in item["files"]:
                item["files"].append(rel)
            for ln in rec.get("lines") or []:
                item["lines"].append(ln)
            for raw in rec.get("raw") or []:
                if raw not in item["raw"]:
                    item["raw"].append(raw)
    return files, out


def find_script_texts(game):
    """在已提取的文本目录里找 SCRIPT_TEXTS.txt。"""
    for d in CM.text_dirs(game):
        p = os.path.join(d, "SCRIPT_TEXTS.txt")
        if os.path.isfile(p):
            return p
    return ""


def unpack(game):
    res = GS.unpack_plugin_scripts(game, emit=CM.log)
    return res


def sync_script_texts(game):
    """把插件里有、SCRIPT_TEXTS.txt 里没有的 `_INTL` 原文补进去。

    补进源文本后调用手工缓存提取流程生成 / 刷新
    `Text_chinese_cache/SCRIPT_TEXTS.json` 工作单；插件源码一个字不改。
    """
    files, found = scan_plugins(game)
    path = find_script_texts(game)
    if not path:
        return {"ok": False, "error": "没有找到 SCRIPT_TEXTS.txt，请先运行 extract",
                "files": files, "strings": len(found), "missing": [],
                "added": [], "script_texts": "", "work": 0, "work_json": ""}
    existing = IT.script_text_keys(path)
    missing = sorted(k for k in found
                     if SI.string_to_key(k) not in existing)
    added = IT.append_script_text_entries(path, missing) if missing else []
    work_json = ""
    work_count = 0
    try:
        # 通过 cache 缓存工作单的方式接入正常句子翻译流程
        mst = MC.extract_sentences([path])
        work_json = mst.get("written")[0] if mst.get("written") else ""
        work_count = mst.get("todo", 0)
    except Exception as e:                       # noqa: BLE001
        CM.log("  ⚠ 刷新 SCRIPT_TEXTS 缓存工作单失败：%s" % e)
    return {"ok": True, "files": files, "strings": len(found),
            "missing": missing, "added": added, "script_texts": path,
            "work": work_count, "work_json": work_json}


def extract(game):
    """导出插件文案覆盖情况，并把缺失项补进 SCRIPT_TEXTS 缓存工作单。"""
    st = sync_script_texts(game)
    if not st.get("ok"):
        return st
    report = {
        "plugin_files": st["files"],
        "strings": st["strings"],
        "added": st["added"],
        "missing_count": len(st["added"]),
        "script_texts": st["script_texts"],
        "work_json": st["work_json"],
        "plugin_worklist": "已停用（不再回填插件；统一走 SCRIPT_TEXTS 缓存工作单）",
    }
    rpath = os.path.join(CM.state_dir(game), "plugin", "intl_report.json")
    CM.json_write(rpath, report)
    st["report"] = rpath
    return st


def apply(game):
    """不回填插件；只刷新 SCRIPT_TEXTS 缓存并把已填译文写回句子缓存/译文文件。"""
    st = sync_script_texts(game)
    if not st.get("ok"):
        return st
    wb = {}
    try:
        wb = MC.writeback(game, mode="sentence")
    except Exception as e:                       # noqa: BLE001
        st["writeback_error"] = str(e)
    st["writeback"] = wb
    return st


def check(game, sample=30):
    """校检插件 `_INTL` 是否已进入 SCRIPT_TEXTS.txt 且已有中文译文。"""
    _files, found = scan_plugins(game)
    path = find_script_texts(game)
    missing = []
    untranslated = []
    source_keys = IT.script_text_keys(path) if path else set()
    dst_map = {}
    if path:
        cache = CM.cache_dict(game, path)
        if isinstance(cache, dict):
            for k, v in cache.items():
                if str(v or "").strip():
                    dst_map[SI.string_to_key(
                        IT.denormalize_value(str(k)))] = str(v)
        tp = CM.translated_path(game, path)
        if os.path.isfile(tp):
            try:
                _sl, src_lines, _sp, _nl = CM.text_entries(path)
                out_lines, _ = P.read_file(tp, "utf-8-sig")
                if len(src_lines) == len(out_lines):
                    for ln, src in src_lines:
                        if ln < len(out_lines):
                            v = out_lines[ln].strip()
                            if v and v != src:
                                dst_map.setdefault(SI.string_to_key(
                                    IT.denormalize_value(src)), v)
            except Exception:
                pass

    for key, rec in sorted(found.items()):
        nk = SI.string_to_key(key)
        if nk not in source_keys:
            missing.append({"file": rec["files"][0] if rec["files"] else "",
                            "lines": rec["lines"], "key": key,
                            "kind": "missing_in_script_texts"})
            continue
        dst = dst_map.get(nk, "")
        if not dst or dst == nk or not SI.has_cjk(dst):
            untranslated.append({"file": rec["files"][0] if rec["files"] else "",
                                 "lines": rec["lines"], "key": key,
                                 "kind": "untranslated"})
    leftover = len(missing) + len(untranslated)
    return {"total": len(found), "missing": len(missing),
            "untranslated": len(untranslated), "leftover": leftover,
            "control_mismatch": 0,
            "samples": (missing + untranslated)[:sample],
            "missing_samples": missing[:sample],
            "untranslated_samples": untranslated[:sample]}
