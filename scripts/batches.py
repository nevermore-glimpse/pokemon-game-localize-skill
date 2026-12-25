# -*- coding: utf-8 -*-
"""翻译批次：把工作单切成带上下文 / 术语 / 角色卡的小批，翻完再合并。"""
import os
import re

import common as CM
import chars as CH
import processor as PR
import term_pairs as TP


def _char_map(game):
    p = os.path.join(CM.state_dir(game), "chars", "characters.json")
    cards = CM.json_read(p, [])
    out = {}
    if isinstance(cards, list):
        for c in cards:
            name = str(c.get("name") or "").strip()
            if name:
                out[name.lower()] = c
                for a in (c.get("aliases") or []):
                    a = str(a or "").strip()
                    if a:
                        out.setdefault(a.lower(), c)
    return out


def _card_brief(c):
    if not c:
        return None
    persona = c.get("persona") or {}
    rules = c.get("translation_rules") or {}
    return {
        "name": c.get("name"),
        "aliases": c.get("aliases") or [],
        "oneLiner": c.get("oneLiner") or "",
        "personality": persona.get("personality") or [],
        "speech_style": persona.get("speech_style") or "",
        "background": persona.get("background") or "",
        "name_policy": rules.get("name_policy") or "",
        "tone": rules.get("tone") or "",
        "forbidden": rules.get("forbidden") or [],
        "consistency_notes": rules.get("consistency_notes") or "",
    }


def _glossary_for(sources, section):
    terms = {}
    for s in sources:
        try:
            for src, dst in PR.find_terms(s):
                terms.setdefault(src, dst)
        except Exception:
            pass
        if section:
            try:
                hit = PR.match_whole_term(s, section=section)
                if hit:
                    terms.setdefault(hit[0], hit[1])
            except Exception:
                pass
    # 配对术语条目：名字 / 描述两侧分别取
    if section and ":" in (sources[0] if sources else ""):
        pass
    if len(terms) > 250:
        terms = dict(list(terms.items())[:250])
    return terms


def _speaker_of(src):
    try:
        return CH._speaker(src)[0]
    except Exception:
        return ""


def _line_map(data, typ):
    """工作单 key → 源文本行号（1 起）。术语键取冒号左侧名字的行号。"""
    path = str(data.get("file") or "")
    out = {}
    if not path or not os.path.isfile(path):
        return out
    try:
        _lines, entries, _special, _nl = CM.text_entries(path)
    except Exception:
        return out
    for ln, src in entries:
        key = src
        if typ == "term":
            key = str(src).split(":", 1)[0]
        out.setdefault(key, ln + 1)
    return out


def _source_sequence(data, typ):
    """读取源文本文件（EVENT_TEXTS.txt / SCRIPT_TEXTS.txt …）的完整条目顺序。

    句子缓存工作单只保存待翻条目，不能拿它当上下文；这里直接读 `data["file"]`
    指向的源文本，返回 [{"src", "line"}, ...]（line 为该条目译文行 1 起）。
    """
    path = str(data.get("file") or "")
    if typ in ("plugin", "rawtext") or not path or not os.path.isfile(path):
        return []
    try:
        _lines, entries, _special, _nl = CM.text_entries(path)
    except Exception:
        return []
    return [{"src": src, "line": ln + 1} for ln, src in entries if src]


def _dst_lookup(data, old_dst=None, src_file_abs=""):
    """原文 → 已有译文：工作单已填值 + 翻译缓存 + 未合并批次里已填的 dst。"""
    out = {}
    cache_path = str(data.get("cache") or "")
    if cache_path and os.path.isfile(cache_path):
        cached = CM.json_read(cache_path, {}) or {}
        if isinstance(cached, dict):
            for k, v in cached.items():
                if str(v or "").strip():
                    out[str(k)] = str(v)
    for k, v in (data.get("items") or {}).items():
        if str(v or "").strip():
            out[str(k)] = str(v)
    for (sf, k), v in (old_dst or {}).items():
        if sf == src_file_abs and str(v or "").strip():
            out.setdefault(str(k), str(v))
    return out


def _instructions(section):
    sec = str(section or "").upper()
    base = ("逐条翻译 items 的 src，把中文写进 dst。\n"
            "· 译文只能由当前 agent 模型自己写：禁止调用任何机翻接口 / 翻译 API / "
            "翻译库，也不许转交别的模型代翻。单轮 800–1000 条，超出先分轮次。\n"
            "· 只改 dst，key / src / 条数 / 顺序都不能动。\n"
            "· 控制码（\\n \\c[n] \\v[n] \\PN \\tg[...] <...> &quot; 等）数量、"
            "顺序、位置原样保留；译文绝不新增原文没有的控制码。\n"
            "· 术语表里的词必须照表翻译，不另造译名。\n"
            "· 不要翻译腔，不要 AI 味：按中文口语习惯重组句子，不要逐词硬贴。\n")
    if sec == "EVENT_TEXTS":
        base += ("· 这是剧情对话。先看 speaker 和 characters 里的角色卡，"
                 "用该角色的口吻、称呼、句尾习惯来译；同一角色前后必须一致。\n"
                 "· context 是从源文本文件 EVENT_TEXTS.txt 里当前批次之前的位置"
                 "直接读取的前文（原文 ⇒ 已有译文），只用来接指代、语气和话轮，"
                 "不要重复翻译、不要输出。\n"
                 "· 动手前先打开 `file` / `context_file` 指向的源文本文件，"
                 "对照上下文再填序列化缓存；不要只看句子缓存工作单。\n"
                 "· 台词里的专有名词、地名、招式名照术语表；人名照角色卡的 name_policy。\n")
    elif sec in ("ITEM_DESCRIPTIONS", "ABILITY_DESCRIPTIONS",
                 "MOVE_DESCRIPTIONS", "POKEDEX_ENTRIES"):
        base += ("· 这是说明文。用官方中文图鉴 / 道具说明的简洁书面语，"
                 "不要口语化，不要加原文没有的设定。\n"
                 "· 句子要完整，不要逐词直译成病句。\n")
    elif sec.endswith("_NAMES") or sec in ("SPECIES_NAMES", "MOVE_NAMES",
                                           "ITEM_NAMES", "ABILITY_NAMES"):
        base += ("· 这是专有名词。优先用官方简中译名；术语表 / known 里已有的一律照用。\n"
                 "· 译文只写名字本身，不要加解释、括号或标点。\n")
    elif sec == "SCRIPT_TEXTS":
        base += ("· 这是脚本 / 插件界面文案。短语要短、能塞进原 UI；"
                 "按钮 / 菜单用中文游戏惯用说法。\n"
                 "· 上下文直接从源文本文件 SCRIPT_TEXTS.txt 读取；条目相邻位置"
                 "就是它在游戏里的前后界面文案，先读源文件再填缓存。\n")
    elif sec == "PLUGIN":
        base += ("· 这是插件界面文案。保持简短；变量占位符（{1}、%s、#{…}）原样保留。\n")
    elif sec == "RAW_TEXTS":
        base += ("· 这是脚本 / 插件里硬编码显示的文案，只用于生成显示时映射脚本，"
                 "不得改内部索引值。短句、界面口吻；控制码与占位符原样保留。\n")
    return base


def _batch_size_chars(section):
    sec = str(section or "").upper()
    if sec == "EVENT_TEXTS":
        return 4500
    if sec.endswith("_NAMES"):
        return 7000
    if sec == "PLUGIN":
        return 4000
    return 6000


def split(game, file=None, size=40, context=6):
    work_files = CM.work_json_files(game)
    if file:
        work_files = [p for p in work_files
                      if os.path.abspath(p) == os.path.abspath(file)]
    bdir = CM.batches_dir(game)
    targets = {os.path.abspath(p) for p in work_files}
    # ★ 重新切批前先把已有批次里填好的 dst 收起来，别把没合并的译稿清掉
    old_dst = {}
    keep = set()
    if os.path.isdir(bdir):
        for fn in os.listdir(bdir):
            if not fn.endswith(".json"):
                continue
            p = os.path.join(bdir, fn)
            old = CM.json_read(p, {}) or {}
            sf = os.path.abspath(str(old.get("source_file") or ""))
            if sf not in targets:
                keep.add(fn)
                continue
            for it in old.get("items") or []:
                dst = str(it.get("dst") or "").strip()
                if dst:
                    old_dst[(sf, it.get("key"))] = dst
    for fn in os.listdir(bdir):
        if fn.endswith(".json") and fn not in keep:
            os.remove(os.path.join(bdir, fn))

    cmap = _char_map(game)
    report = []
    for wp in work_files:
        data = CM.json_read(wp, {}) or {}
        typ = str(data.get("type") or "")
        items = data.get("items") or {}
        keys = [k for k, v in items.items() if not str(v or "").strip()]
        if not keys:
            continue
        section = str(data.get("section") or "")
        all_keys = list(items.keys())
        line_map = _line_map(data, typ)
        source_seq = _source_sequence(data, typ)
        seq_index = {}
        for si, entry in enumerate(source_seq):
            seq_index.setdefault(entry["src"], si)
        dst_map = _dst_lookup(data, old_dst, os.path.abspath(wp))
        stem = os.path.splitext(os.path.basename(wp))[0]
        max_chars = _batch_size_chars(section)
        batches = []
        cur = []
        cur_chars = 0
        for k in keys:
            if cur and (len(cur) >= size or cur_chars + len(k) > max_chars):
                batches.append(cur)
                cur, cur_chars = [], 0
            cur.append(k)
            cur_chars += len(k)
        if cur:
            batches.append(cur)

        for bi, group in enumerate(batches, 1):
            sources = list(group)
            glossary = _glossary_for(sources, section)
            speakers = []
            entries = []
            for k in group:
                src = k
                spk = _speaker_of(src) if section == "EVENT_TEXTS" else ""
                if spk and spk not in speakers:
                    speakers.append(spk)
                lk = str(src).split(":", 1)[0] if typ == "term" else src
                line = line_map.get(lk, 0)
                if source_seq and lk in seq_index:
                    line = source_seq[seq_index[lk]]["line"]
                if typ in ("plugin", "rawtext"):
                    meta = (data.get("meta") or {}).get(k) or {}
                    line = (meta.get("lines") or [0])[0]
                entries.append({"key": k, "src": src, "speaker": spk,
                                "line": line, "dst": old_dst.get(
                                    (os.path.abspath(wp), k), "")})
            pos = all_keys.index(group[0]) if group and group[0] in all_keys else 0
            ctx = []
            if source_seq and group and group[0] in seq_index:
                # 从源文本文件读取上下文：前文按源文件真实顺序取，已翻过的
                # 用工作单/缓存里的译文补上，而不是只看工作单里剩下的条目。
                start = seq_index.get(group[0], 0)
                for entry in source_seq[max(0, start - context):start]:
                    ctx.append({
                        "src": entry["src"],
                        "dst": str(dst_map.get(entry["src"], "") or "").strip(),
                        "line": entry["line"],
                        "speaker": _speaker_of(entry["src"])
                        if section == "EVENT_TEXTS" else ""})
            elif typ not in ("plugin", "rawtext"):
                for k in all_keys[max(0, pos - context):pos]:
                    src = k
                    dst = str(items.get(k) or "").strip()
                    lk = str(src).split(":", 1)[0] if typ == "term" else src
                    ctx.append({"src": src, "dst": dst,
                                "line": line_map.get(lk, 0),
                                "speaker": _speaker_of(src)
                                if section == "EVENT_TEXTS" else ""})
            chars = [_card_brief(cmap.get(s.lower())) for s in speakers]
            instr = _instructions(section)
            if typ == "term" and data.get("pair"):
                pr = data["pair"]
                nl = pr.get("name_label") or "名字"
                dl = pr.get("desc_label") or "描述"
                instr += ("· 键的格式是「%s:%s」，第一个冒号是分隔符；"
                          "译文必须写成「%s译文:%s译文」，保留冒号，"
                          "不要把一条拆成两条。\n" % (nl, dl, nl, dl))
            payload = {
                "batch_id": "%s_%04d" % (stem, bi),
                "source_file": os.path.abspath(wp),
                "context_file": str(data.get("file") or "")
                if source_seq else "",
                "section": section,
                "instructions": instr,
                "glossary": glossary,
                "characters": [c for c in chars if c],
                "context": ctx,
                "items": entries,
            }
            out = os.path.join(bdir, payload["batch_id"] + ".json")
            CM.json_write(out, payload)
            report.append(out)
    return report


def merge(game):
    bdir = CM.batches_dir(game)
    st = {"batches": 0, "items": 0, "files": 0, "backups": []}
    if not os.path.isdir(bdir):
        return st
    by_file = {}
    for fn in sorted(os.listdir(bdir)):
        if not fn.endswith(".json"):
            continue
        data = CM.json_read(os.path.join(bdir, fn), {}) or {}
        src_file = str(data.get("source_file") or "")
        if not src_file:
            continue
        st["batches"] += 1
        for it in data.get("items") or []:
            dst = str(it.get("dst") or "").strip()
            if not dst:
                continue
            by_file.setdefault(src_file, {})[it.get("key")] = dst
            st["items"] += 1
    for src_file, fixes in by_file.items():
        data = CM.json_read(src_file, None)
        if not isinstance(data, dict):
            continue
        items = data.setdefault("items", {})
        changed = 0
        for k, v in fixes.items():
            if k in items and str(items[k] or "").strip() != v:
                items[k] = v
                changed += 1
        if changed:
            bak = CM.backup_file(src_file, "merged")
            if bak:
                st["backups"].append(bak)
            CM.json_write(src_file, data)
            st["files"] += 1
    return st


def status(game):
    out = []
    for p in CM.work_json_files(game):
        data = CM.json_read(p, {}) or {}
        items = data.get("items") or {}
        total = len(items)
        filled = sum(1 for v in items.values() if str(v or "").strip())
        out.append({"file": p, "type": data.get("type") or "",
                    "section": data.get("section") or "",
                    "total": total, "filled": filled,
                    "pending": total - filled})
    return out
