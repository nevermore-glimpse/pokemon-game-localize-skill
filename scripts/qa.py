# -*- coding: utf-8 -*-
"""全量校检：文本错位、漏翻、控制码、术语一致性、插件残留。"""
import os
import re

import common as CM
import checker
import parser as P
import processor as PR
import term_fix as TFX
import term_pairs as TP
import cat_prompts as CP
import plugin_i18n as PI

_CJK = re.compile(r"[\u4e00-\u9fff]")


def _write_md(path, title, sections):
    lines = ["# " + title, "", "生成时间：%s" % CM.now_stamp(), ""]
    for head, body in sections:
        lines.append("## " + head)
        lines.append("")
        lines.append(body.rstrip())
        lines.append("")
    CM.write_text(path, "\n".join(lines).rstrip() + "\n")


def _translated_pairs(game, limit_files=None):
    """逐个文本目录产出 (源文件, 译文文件, 源行, 译行, entries, special)。"""
    n = 0
    for d in CM.text_dirs(game):
        for src in CM.source_files(d):
            # 纯名字文件归术语报告管，避免同一批词在文本报告里再报一遍；
            # 四类描述文件仍按整句检查。
            if CM.is_name_file(src) and not TP.is_desc_file(src):
                continue
            out = CM.translated_path(game, src)
            if not os.path.isfile(out):
                continue
            yield src, out
            n += 1
            if limit_files and n >= limit_files:
                return


def check_text(game):
    """行数 / 条目 / 控制码 / 漏翻。返回汇总 dict。"""
    hits_all = []
    files = 0
    line_mismatch = []
    missing = 0
    for src_path, out_path in _translated_pairs(game):
        files += 1
        try:
            src_lines, _ = P.read_file(src_path, "utf-8-sig")
            out_lines, _ = P.read_file(out_path, "utf-8-sig")
        except Exception as e:
            line_mismatch.append({"file": src_path, "issue": "读取失败：%s" % e})
            continue
        if len(src_lines) != len(out_lines):
            line_mismatch.append({
                "file": out_path,
                "issue": "行数不一致：原文 %d / 译文 %d" % (len(src_lines), len(out_lines)),
            })
            continue
        entries, special = P.extract_entries(src_lines)
        rep = os.path.join(CM.reports_dir(game),
                           os.path.splitext(os.path.basename(out_path))[0] + "_report.txt")
        got = checker.check(out_lines, entries, special, rep)
        for h in got:
            h = dict(h)
            h["file"] = out_path
            hits_all.append(h)
        missing += sum(1 for h in got if h.get("kind") == "疑似未翻译")
    by_kind = {}
    for h in hits_all:
        by_kind[h.get("kind") or "其它"] = by_kind.get(h.get("kind") or "其它", 0) + 1
    out = {"files": files, "problems": len(hits_all), "by_kind": by_kind,
           "line_mismatch": line_mismatch, "sample": hits_all[:200]}
    CM.json_write(os.path.join(CM.reports_dir(game), "qa_text.json"), out)

    body = []
    body.append("- 检查文件：%d" % files)
    body.append("- 问题总数：%d" % len(hits_all))
    if by_kind:
        body.append("- 分类：" + "、".join("%s %d" % (k, v)
                                          for k, v in sorted(by_kind.items())))
    if line_mismatch:
        body.append("")
        body.append("### 行数错位（必须先修，否则检查结果不可信）")
        for it in line_mismatch[:30]:
            body.append("- `%s`：%s" % (os.path.basename(it["file"]),
                                        it["issue"]))
    if hits_all:
        body.append("")
        body.append("### 问题样例（最多 60 条）")
        for h in hits_all[:60]:
            body.append("- `%s` 行 %s [%s] %s" % (
                os.path.basename(h.get("file", "")), h.get("line_no"),
                h.get("kind"), h.get("detail", "")))
            body.append("  - 原文：%s" % str(h.get("src", ""))[:180])
            body.append("  - 译文：%s" % str(h.get("dst", ""))[:180])
    _write_md(os.path.join(CM.reports_dir(game), "qa_text.md"),
              "文本校检报告", [("汇总", "\n".join(body))])
    return out


def check_terms(game):
    """术语缓存检查（空译名 / 回显原文 / 残留英文 / 同词不同译）。"""
    hits = []
    seen = set()
    for d in CM.text_dirs(game):
        try:
            got = TFX.check_terms(d)
        except Exception as e:
            hits.append({"kind": "检查失败", "src": "", "dst": "",
                         "detail": str(e), "path": d})
            continue
        for h in got:
            key = (h.get("path"), h.get("src"), h.get("kind"))
            if key in seen:
                continue
            seen.add(key)
            hits.append(h)
    by_kind = {}
    for h in hits:
        by_kind[h.get("kind") or "其它"] = by_kind.get(h.get("kind") or "其它", 0) + 1
    out = {"problems": len(hits), "by_kind": by_kind, "sample": hits[:300]}
    CM.json_write(os.path.join(CM.reports_dir(game), "qa_terms.json"), out)

    body = ["- 问题总数：%d" % len(hits)]
    if by_kind:
        body.append("- 分类：" + "、".join("%s %d" % (k, v)
                                          for k, v in sorted(by_kind.items())))
    if hits:
        body.append("")
        body.append("### 条目（最多 100 条）")
        for h in hits[:100]:
            body.append("- [%s] %s → %s  （%s）" % (
                h.get("kind"), h.get("src"), h.get("dst") or "（空）",
                h.get("detail", "")))
    _write_md(os.path.join(CM.reports_dir(game), "qa_terms.md"),
              "术语校检报告", [("汇总", "\n".join(body))])
    return out


def check_consistency(game, limit=300):
    """术语前后一致性：原文命中术语，译文里找不到该术语的既定译名。"""
    issues = []
    checked = 0
    for src_path, out_path in _translated_pairs(game):
        section = ""
        try:
            section = CP.section_for(src_path) or ""
        except Exception:
            pass
        src_lines, _ = P.read_file(src_path, "utf-8-sig")
        out_lines, _ = P.read_file(out_path, "utf-8-sig")
        if len(src_lines) != len(out_lines):
            continue
        entries, _special = P.extract_entries(src_lines)
        for ln, src in entries:
            if ln >= len(out_lines):
                continue
            dst = out_lines[ln].strip()
            if not dst or not _CJK.search(dst):
                continue
            checked += 1
            try:
                terms = PR.find_terms(src)
            except Exception:
                continue
            for tsrc, tdst in terms:
                try:
                    variants = PR.term_dst_variants(tsrc, section=section or None)
                except Exception:
                    variants = [tdst]
                variants = [v for v in (variants or [tdst]) if v]
                if any(v in dst for v in variants):
                    continue
                issues.append({"file": out_path, "line_no": ln,
                               "term": tsrc, "expect": " / ".join(variants),
                               "src": src, "dst": dst})
    out = {"checked_lines": checked, "issues": len(issues),
           "sample": issues[:limit]}
    CM.json_write(os.path.join(CM.reports_dir(game), "qa_consistency.json"), out)
    body = ["- 检查行数：%d" % checked, "- 术语不一致：%d" % len(issues)]
    if issues:
        body.append("")
        body.append("### 样例（最多 80 条）")
        for it in issues[:80]:
            body.append("- `%s` 行 %s：术语 `%s` 应作「%s」" % (
                os.path.basename(it["file"]), it["line_no"],
                it["term"], it["expect"]))
            body.append("  - 译文：%s" % it["dst"][:160])
    _write_md(os.path.join(CM.reports_dir(game), "qa_consistency.md"),
              "术语一致性报告", [("汇总", "\n".join(body))])
    return out


def check_shift(game, limit=80):
    """文本错位嗅探：同一译文对应多条不相似原文 / 译文等于别的原文。"""
    issues = []
    for src_path, _out_path in _translated_pairs(game):
        cache = CM.cache_dict(game, src_path)
        if not cache:
            continue
        srcs = set(cache.keys())
        by_dst = {}
        for src, dst in cache.items():
            dst = str(dst or "").strip()
            if len(dst) < 10:
                continue
            by_dst.setdefault(dst, []).append(src)
            if dst in srcs and dst != src:
                issues.append({"file": src_path, "kind": "译文等于别的原文",
                               "src": src, "dst": dst})
        for dst, srcs2 in by_dst.items():
            if len(srcs2) < 2:
                continue
            uniq = list(dict.fromkeys(srcs2))
            if len(uniq) < 2:
                continue
            issues.append({"file": src_path, "kind": "多条原文共用同一译文",
                           "src": " | ".join(uniq[:3]), "dst": dst})
        if len(issues) >= limit * 4:
            break
    out = {"issues": len(issues), "sample": issues[:limit]}
    CM.json_write(os.path.join(CM.reports_dir(game), "qa_shift.json"), out)
    body = ["- 可疑条目：%d" % len(issues)]
    for it in issues[:limit]:
        body.append("- [%s] `%s`" % (it["kind"], os.path.basename(it["file"])))
        body.append("  - 原文：%s" % str(it["src"])[:160])
        body.append("  - 译文：%s" % str(it["dst"])[:160])
    _write_md(os.path.join(CM.reports_dir(game), "qa_shift.md"),
              "文本错位嗅探", [("汇总", "\n".join(body))])
    return out


def check_plugin(game):
    got = PI.check(game)
    body = ["- 插件可译 `_INTL` 字符串：%d" % got.get("total", 0),
            "- 未进 SCRIPT_TEXTS.txt（需补源文本）：%d" % got.get(
                "missing", got["leftover"]),
            "- 已进 SCRIPT_TEXTS.txt 但未翻：%d" % got.get("untranslated", 0),
            "- 合计待处理：%d" % got["leftover"],
            "- 插件源码不回填（走 SCRIPT_TEXTS 语言包）"]
    for it in got["samples"][:50]:
        body.append("- [%s] `%s` 行 %s：%s" % (
            it.get("kind", "未翻"), it["file"], it["lines"],
            it["key"][:160]))
    for it in got.get("ctrl_samples", [])[:20]:
        body.append("- 控制码：%s → %s（原 %s / 译 %s）" % (
            it["src"][:80], it["dst"][:80], it["src_ctrl"], it["dst_ctrl"]))
    _write_md(os.path.join(CM.reports_dir(game), "qa_plugin.md"),
              "插件校检报告", [("汇总", "\n".join(body))])
    CM.json_write(os.path.join(CM.reports_dir(game), "qa_plugin.json"), got)
    return got


def check_all(game):
    text = check_text(game)
    terms = check_terms(game)
    cons = check_consistency(game)
    shift = check_shift(game)
    plugin = check_plugin(game)
    lines = [
        "# 全量校检总报告", "",
        "生成时间：%s" % CM.now_stamp(), "",
        "## 结论", "",
        "| 项目 | 问题数 |", "| --- | --- |",
        "| 文本（漏翻/控制码/标点） | %d |" % text["problems"],
        "| 行数错位文件 | %d |" % len(text["line_mismatch"]),
        "| 术语缓存 | %d |" % terms["problems"],
        "| 术语前后不一致 | %d |" % cons["issues"],
        "| 文本错位嗅探 | %d |" % shift["issues"],
        "| 插件残留 | %d |" % plugin["leftover"],
        "",
        "## 分类", "",
        "- 文本：" + ("、".join("%s %d" % (k, v)
                                for k, v in sorted(text["by_kind"].items()))
                      or "无"),
        "- 术语：" + ("、".join("%s %d" % (k, v)
                                for k, v in sorted(terms["by_kind"].items()))
                      or "无"),
        "",
        "详细报告：`qa_text.md` / `qa_terms.md` / `qa_consistency.md` / "
        "`qa_shift.md` / `qa_plugin.md`",
    ]
    CM.write_text(os.path.join(CM.reports_dir(game), "qa_full.md"),
                  "\n".join(lines) + "\n")
    return {"text": text, "terms": terms, "consistency": cons,
            "shift": shift, "plugin": plugin}
