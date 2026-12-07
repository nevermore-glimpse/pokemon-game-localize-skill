# -*- coding: utf-8 -*-
"""术语缓存 ↔ PBS 对应关系校验 / 修复。

术语工作单的键是 `名字:描述`（宝可梦是 `名字:图鉴`）。这里拿游戏 PBS 里
真实的「Name ↔ Description/Pokedex」逐条比对，防止：
  · 描述串到了别的名字上（错位）；
  · PBS 在提取后被重新导出，缓存里的描述已过期；
  · 名字本身不在 PBS 里（说明文件与 PBS 不是同一版）。
"""
import os

import common as CM
import term_pairs as TP

_LABELS = {"ABILITY_DESCRIPTIONS": "特性说明", "ITEM_DESCRIPTIONS": "道具说明",
           "MOVE_DESCRIPTIONS": "招式说明", "POKEDEX_ENTRIES": "图鉴说明"}


def _term_files(game):
    return [p for p in CM.work_json_files(game, "term")]


def verify(game, sample=40):
    files = _term_files(game)
    report = {"files": [], "total": 0, "ok": 0, "issues": 0,
              "details": []}
    for wp in files:
        data = CM.json_read(wp, {}) or {}
        pair = data.get("pair") or {}
        desc_file = str(pair.get("desc_file") or "")
        desc_sec = str(pair.get("desc_section") or "")
        if not desc_sec:
            report["files"].append({
                "file": wp, "label": "（无描述配对，跳过 PBS 校验）",
                "total": len(data.get("items") or {}), "ok": 0, "issues": []})
            report["skipped"] = report.get("skipped", 0) + 1
            continue
        pairs = TP.name_desc_map(desc_file or game, desc_sec) if desc_sec else {}
        index = TP.combo_index(pairs)
        items = data.get("items") or {}
        rec = {"file": wp, "label": _LABELS.get(desc_sec, desc_sec),
               "total": len(items), "ok": 0, "issues": []}
        for key in items:
            report["total"] += 1
            if key in index:
                rec["ok"] += 1
                report["ok"] += 1
                continue
            got = TP.split_combo(key, index)
            name = got[0] if got else str(key).split(":", 1)[0]
            if name in pairs:
                if pairs[name] != (got[1] if got else ""):
                    issue = "描述与 PBS 不一致"
                    expect = pairs[name]
                else:
                    issue = "键不在配对索引里"
                    expect = pairs.get(name, "")
            else:
                issue = "PBS 里没有这个名字"
                expect = ""
            rec["issues"].append({"key": key, "name": name,
                                  "issue": issue, "expect": expect})
            report["issues"] += 1
            if len(report["details"]) < sample * 4:
                report["details"].append({"file": wp, "key": key,
                                          "name": name, "issue": issue,
                                          "expect": expect})
        report["files"].append(rec)
    CM.json_write(os.path.join(CM.reports_dir(game), "term_pairs.json"), report)

    lines = ["# 术语缓存 ↔ PBS 校验", "",
             "生成时间：%s" % CM.now_stamp(), "",
             "| 工作单 | 类别 | 条目 | 命中 | 问题 |",
             "| --- | --- | --- | --- | --- |"]
    for r in report["files"]:
        lines.append("| %s | %s | %d | %d | %d |" % (
            os.path.basename(r["file"]), r["label"], r["total"],
            r["ok"], len(r["issues"])))
    lines += ["", "合计：%d 条，命中 %d，问题 %d" % (
        report["total"], report["ok"], report["issues"]), ""]
    if report["issues"]:
        lines.append("## 问题（最多 %d 条）" % sample)
        lines.append("")
        for it in report["details"][:sample]:
            lines.append("- `%s`：%s" % (it["name"], it["issue"]))
            lines.append("  - 缓存键：%s" % it["key"][:200])
            if it["expect"]:
                lines.append("  - PBS 里是：%s" % it["expect"][:200])
    CM.write_text(os.path.join(CM.reports_dir(game), "term_pairs.md"),
                  "\n".join(lines) + "\n")
    return report


def term_name_fixes(game):
    """从术语工作单里取「名字侧」译文 → {原文: 译名}，用于纠正术语表已有条目。"""
    out = {}
    for wp in _term_files(game):
        data = CM.json_read(wp, {}) or {}
        for key, val in (data.get("items") or {}).items():
            val = str(val or "").strip()
            if not val:
                continue
            if ":" in key:
                name = key.split(":", 1)[0]
                import re
                m = re.search(r"[:：]", val)
                dst = val[:m.start()].strip() if m else val
            else:
                name, dst = key, val
            if name and dst and dst != name:
                out[name] = dst
    return out


def fix(game, dry_run=False):
    """按 PBS 纠正 `名字:描述` 的右侧，保留已填译文。"""
    fixed = 0
    details = []
    for wp in _term_files(game):
        data = CM.json_read(wp, {}) or {}
        pair = data.get("pair") or {}
        desc_sec = str(pair.get("desc_section") or "")
        if not desc_sec:
            continue
        pairs = TP.name_desc_map(pair.get("desc_file") or game, desc_sec)
        index = TP.combo_index(pairs)
        items = data.get("items") or {}
        new_items = {}
        changed = 0
        for key, val in items.items():
            if key in index:
                new_items[key] = val
                continue
            got = TP.split_combo(key, index)
            name = got[0] if got else str(key).split(":", 1)[0]
            if name not in pairs:
                new_items[key] = val
                continue
            new_key = TP.combo_key(name, pairs[name])
            new_items[new_key] = val
            changed += 1
            details.append({"file": wp, "old": key, "new": new_key})
        known = data.get("known") or {}
        if known:
            new_known = {}
            for key, val in known.items():
                got = TP.split_combo(key, index)
                name = got[0] if got else str(key).split(":", 1)[0]
                if name in pairs:
                    new_known[TP.combo_key(name, pairs[name])] = val
                else:
                    new_known[key] = val
            data["known"] = new_known
        if changed:
            data["items"] = new_items
            fixed += changed
            if not dry_run:
                CM.backup_file(wp, "termfix")
                CM.json_write(wp, data)
    return {"fixed": fixed, "dry_run": dry_run, "sample": details[:50]}
