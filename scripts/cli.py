# -*- coding: utf-8 -*-
"""宝可梦同人游戏汉化流水线 —— 无交互命令行。

所有步骤都可重复执行：
  提取文本 → 提取 PBS → 术语缓存 → 翻译/回写术语 → 句子缓存 →
  翻译/回写句子 → 插件文本 → 全量校检 → 编译语言包 → 植入中文插件/字体
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import common as CM  # noqa: E402  （它会先把 lib 加进 sys.path）

import config  # noqa: E402
import commands as C  # noqa: E402
import intl_text as IT  # noqa: E402
import pbs_edit as PE  # noqa: E402
import term_extract as TE  # noqa: E402
import term_pairs as TP  # noqa: E402
import manual_cache as MC  # noqa: E402
import plugin_tools as PT  # noqa: E402
import game_scripts as GS  # noqa: E402
import processor as PR  # noqa: E402
import batches as BT  # noqa: E402
import chars as CH  # noqa: E402
import qa as QA  # noqa: E402
import terms as TM  # noqa: E402
import plugin_i18n as PI  # noqa: E402
import rawtext as RT  # noqa: E402
import rgssad as RG  # noqa: E402


def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _game(args):
    return CM.resolve_game(args.game or os.getcwd())


def _common(args):
    game = _game(args)
    st = CM.init_runtime(game, args.src_lang)
    return game, st


# ================================================================
# 环境 / 识别
# ================================================================
def cmd_doctor(args):
    game, st = _common(args)
    ok = True
    print("技能目录：%s" % CM.SKILL_DIR)
    print("Python：%s" % sys.version.split()[0])
    for mod in ("requests", "openpyxl", "PIL", "rubymarshal"):
        try:
            __import__(mod)
            print("  依赖 %-12s OK" % mod)
        except Exception as e:
            ok = False
            print("  依赖 %-12s 缺失（%s）" % (mod, e))
    print("游戏目录：%s" % game)
    arcs = RG.find_archives(game)
    if arcs:
        print("加密资源：%s" % "、".join(
            "%s（%.1f MB）" % (a["name"], a["size"] / 1048576.0)
            for a in arcs))
        if RG.needs_extract(game):
            print("  缺少资源目录：%s" % "、".join(RG.missing_resources(game)))
            if not getattr(args, "no_extract", False):
                print("  检测到加密归档，开始解包（首次可能较慢）…")
                rep = RG.extract(game, emit=print)
                if rep.get("ok"):
                    for r in rep.get("results") or []:
                        print("  解包完成：%s，新增 %d 个文件（%s）" % (
                            os.path.basename(r["archive"]), r["added"],
                            r["method"]))
                    still = RG.missing_resources(game)
                    if still:
                        print("  归档里没有这些目录，保持原样：%s"
                              % "、".join(still))
                else:
                    print("  ✘ 解包失败：%s" % rep.get("error"))
                    print("    可手动跑：pkmn.py resources --game \"%s\"" % game)
            else:
                print("  （--no-extract：跳过解包）")
        else:
            print("  关键资源目录已存在，跳过解包")
    print("术语表：%s（%d 条）" % (config.TERM_FILE,
                                  len(getattr(PR, "_TERM_SINGLE", {}) or {})))
    print("字体：%s" % (config.FONT_FILE if os.path.isfile(config.FONT_FILE)
                        else "缺失"))
    print("源语言：%s → 目标语言：%s" % (config.SOURCE_LANG, config.TARGET_LANG))
    info = PT.detect_plugin_engine(game)
    print("引擎：Essentials %s / 插件变体 %s（依据：%s，指纹重合 %.0f%%）" % (
        info.get("version") or "读不到", info.get("variant"),
        info.get("source"), (info.get("ratio") or 0) * 100))
    sch = IT.detect_scheme(game)
    print("文本方案：%s" % sch.get("scheme"))
    fam, why = PE.detect_family(game)
    print("PBS 版本族：%s（%s）" % (fam or "未识别", why))
    print("文本目录：%s" % ("、".join(CM.text_dirs(game)) or "还没提取"))
    print("待翻工作单：%d 条 / 已填 %d 条" % CM.count_cache(game))
    return 0 if ok else 1


def cmd_detect(args):
    game, st = _common(args)
    info = PT.detect_plugin_engine(game)
    sch = IT.detect_scheme(game)
    fam, why = PE.detect_family(game)
    out = {
        "game": game,
        "source_lang": config.SOURCE_LANG,
        "target_lang": config.TARGET_LANG,
        "essentials": {"version": info.get("version"),
                       "variant": info.get("variant"),
                       "detected_by": info.get("source"),
                       "matched": info.get("matched"),
                       "ratio": info.get("ratio")},
        "text_scheme": sch,
        "text_dirs": CM.text_dirs(game),
        "pbs": {"family": fam, "reason": why},
        "rgssad": RG.find_archives(game),
        "missing_resources": RG.missing_resources(game),
        "term_file": config.TERM_FILE,
    }
    _print_json(out)
    return 0


# ================================================================
# 1 / 2 提取
# ================================================================
def cmd_extract(args):
    game, _st = _common(args)
    reps = C.intl_extract_paths([game], out_path=args.out)
    dirs = CM.text_dirs(game)
    st = CM.load_state(game)
    st["text_dirs"] = dirs
    st["scheme"] = (reps[0] or {}).get("scheme") if reps else ""
    CM.save_state(game, st)
    print("\n文本目录：%s" % ("、".join(dirs) or "（无）"))
    return 0


def cmd_pbs(args):
    game, _st = _common(args)
    fam, why = PE.detect_family(game)
    if not fam:
        CM.die("认不出 PBS 版本族：%s" % why)
    if args.family:
        fam = args.family
    print("PBS 版本族：%s（%s）" % (fam, why))
    res = PE.extract_all(game, fam, emit=CM.log)
    ok = sum(1 for r in res if r.get("ok"))
    print("\n完成：%d/%d 个文件 → %s/PBS" % (ok, len(res), game))
    st = CM.load_state(game)
    st["pbs_family"] = fam
    CM.save_state(game, st)
    return 0 if ok else 1


# ================================================================
# 3 / 4 术语
# ================================================================
def _name_files(game):
    out = []
    seen = set()
    for d in CM.text_dirs(game):
        for p in TE.find_names_files(d):
            rp = os.path.realpath(p)
            if rp in seen:
                continue
            seen.add(rp)
            out.append(p)
    return out


def cmd_terms_extract(args):
    game, _st = _common(args)
    files = _name_files(game)
    if args.files:
        files = [p for p in files
                 if any(os.path.realpath(p) == os.path.realpath(f)
                        for f in args.files)]
    if not files:
        CM.die("没有找到名字类文本（ABILITY_NAMES / ITEM_NAMES / "
               "MOVE_NAMES / SPECIES_NAMES …）。先跑 extract。")
    for p in files:
        TE.ensure_mapinfos_dir(p)
    print("名字文件 %d 个：" % len(files))
    for p in files:
        print("  - %s" % os.path.relpath(p, game))
    st = MC._extract(files, "term", game, progress=lambda i, n, name: None)
    print("\n导出工作单 %d 个；待翻 %d 条；自动命中 %d 条；缓存已有 %d 条" % (
        len(st.get("written") or []), st.get("todo", 0),
        st.get("auto", 0), st.get("cached", 0)))
    if st.get("problems"):
        for p, why in st["problems"][:10]:
            print("  ⚠ %s：%s" % (p, why))
    rep = TM.verify(game)
    print("PBS 校验（仅名字+描述配对类）：%d 条，命中 %d，问题 %d → %s" % (
        rep["total"], rep["ok"], rep["issues"],
        os.path.join(CM.reports_dir(game), "term_pairs.md")))
    # ★ v3.2：配对失败时也要把缓存里已有的描述译文落成 *_translated.txt
    MC.sync_translated_files(game, emit=print)
    return 0 if not rep["issues"] else 3


def cmd_terms_verify(args):
    game, _st = _common(args)
    rep = TM.verify(game)
    print("合计 %d 条，命中 %d，问题 %d" % (
        rep["total"], rep["ok"], rep["issues"]))
    print("报告：%s" % os.path.join(CM.reports_dir(game), "term_pairs.md"))
    return 0 if not rep["issues"] else 3


def cmd_terms_fix(args):
    game, _st = _common(args)
    rep = TM.fix(game, dry_run=args.dry_run)
    print("已纠正 %d 条%s" % (rep["fixed"],
                              "（预览）" if rep["dry_run"] else ""))
    return 0


def cmd_terms_report(args):
    game, _st = _common(args)
    rep = QA.check_terms(game)
    print("术语问题 %d 处" % rep["problems"])
    print("报告：%s" % os.path.join(CM.reports_dir(game), "qa_terms.md"))
    return 0 if not rep["problems"] else 3


def cmd_terms_writeback(args):
    game, _st = _common(args)
    st = MC.writeback(game, mode="term")
    # ★ writeback 只「新增」术语；已存在的旧译名不会改。这里把名字侧译文再
    #   强制写一遍，保证「改译名 → 回写」真的能纠正术语表里的旧条目。
    try:
        import term_sync as TS
        n_fix = TS.save_term_values(TM.term_name_fixes(game))
    except Exception:
        n_fix = 0
    PR.load_terms(force=True)
    print("回写：%d 个文件 / %d 条；缓存新增 %d、更新 %d；术语表新增 %d、改 %d" % (
        st["files"], st["applied"], st["added"], st["updated"],
        st["terms_added"], n_fix))
    print("术语表：%s" % config.TERM_FILE)
    MC.sync_translated_files(game, emit=print)
    return 0


# ================================================================
# 5 句子
# ================================================================
def cmd_sent_extract(args):
    game, _st = _common(args)
    files = []
    for d in CM.text_dirs(game):
        for p in CM.source_files(d):
            if CM.is_name_file(p):
                continue
            if TP.is_desc_file(p):
                continue
            files.append(p)
    if args.files:
        files = [p for p in files
                 if any(os.path.realpath(p) == os.path.realpath(f)
                        for f in args.files)]
    if not files:
        CM.die("没有可处理的句子文件")
    if args.only:
        want = {x.lower() for x in args.only}
        files = [p for p in files
                 if os.path.splitext(os.path.basename(p))[0].lower() in want]
    for p in files:
        TE.ensure_mapinfos_dir(p)
    print("句子文件 %d 个：" % len(files))
    for p in files:
        print("  - %s" % os.path.relpath(p, game))
    st = MC._extract(files, "sentence", game,
                     progress=lambda i, n, name: None)
    print("\n导出工作单 %d 个；待翻 %d 条；自动命中 %d 条；缓存已有 %d 条" % (
        len(st.get("written") or []), st.get("todo", 0),
        st.get("auto", 0), st.get("cached", 0)))
    MC.sync_translated_files(game, emit=print)
    return 0


def cmd_sent_writeback(args):
    game, _st = _common(args)
    st = MC.writeback(game, mode="sentence")
    print("回写：%d 个文件 / %d 条；缓存新增 %d、更新 %d；译文 %d 行" % (
        st["files"], st["applied"], st["added"], st["updated"],
        st["file_lines"]))
    MC.sync_translated_files(game, emit=print)
    return 0


# ================================================================
# 角色卡
# ================================================================
def cmd_chars_scan(args):
    game, _st = _common(args)
    data, p = CH.scan(game)
    sp = data.get("speakers") or {}
    print("说话人 %d 个，带名字的台词 %d / %d 条" % (
        len(sp), data.get("named_lines"), data.get("total_lines")))
    for name, rec in sorted(sp.items(), key=lambda kv: -kv[1]["count"])[:20]:
        print("  %-20s %5d" % (name, rec["count"]))
    print("清单：%s" % p)
    return 0


def cmd_chars_init(args):
    game, _st = _common(args)
    p, n = CH.init_cards(game, force=args.force)
    print("角色卡骨架：%d 个 → %s" % (n, p))
    print("接下来由 agent 按角色卡模板补全：性格、口吻、称呼、禁用译法、原文证据。")
    return 0


def cmd_chars_validate(args):
    game, _st = _common(args)
    rep = CH.validate(game)
    if rep["ok"]:
        print("角色卡校验通过")
        return 0
    print("角色卡有 %d 处待补：" % len(rep["problems"]))
    for p in rep["problems"][:40]:
        print("  - %s：%s" % (p["name"] or "（未命名）", p["issue"]))
    return 3


# ================================================================
# 批次
# ================================================================
def cmd_batch_split(args):
    game, _st = _common(args)
    f = args.file
    if f and not os.path.isfile(f):
        cand = os.path.join(game, "Text_chinese_cache", f)
        if not cand.lower().endswith(".json"):
            cand += ".json"
        if os.path.isfile(cand):
            f = cand
    if f and not os.path.isfile(f):
        CM.die("找不到工作单：%s" % args.file)
    files = BT.split(game, file=f, size=args.size,
                     context=args.context)
    print("生成批次 %d 个 → %s" % (len(files), CM.batches_dir(game)))
    return 0


def cmd_batch_merge(args):
    game, _st = _common(args)
    st = BT.merge(game)
    print("合并：%d 个批次 / %d 条 → %d 个工作单" % (
        st["batches"], st["items"], st["files"]))
    if st["backups"]:
        print("备份：%d 份" % len(st["backups"]))
    return 0


def cmd_batch_status(args):
    game, _st = _common(args)
    rows = BT.status(game)
    if not rows:
        print("还没有工作单")
        return 0
    print("%-46s %-10s %8s %8s %8s" % ("文件", "类型", "总数", "已填", "待翻"))
    for r in rows:
        print("%-46s %-10s %8d %8d %8d" % (
            os.path.basename(r["file"]), r["type"], r["total"],
            r["filled"], r["pending"]))
    total = sum(r["total"] for r in rows)
    filled = sum(r["filled"] for r in rows)
    pending = total - filled
    print("-" * 88)
    print("合计：%d 条，已填 %d，待翻 %d" % (total, filled, pending))
    if pending:
        # 硬约束：一轮 800–1000 条，译文由 agent 模型自己产出，禁止机翻接口
        rounds = max(1, -(-pending // 1000))
        head, rem = rounds - 1, pending - (rounds - 1) * 1000
        if rounds == 1:
            plan = "1 轮 %d 条" % pending
        elif rem <= 0:
            plan = "%d 轮，每轮 1000 条" % rounds
        else:
            plan = "%d 轮：前 %d 轮各约 1000 条，末轮 %d 条" % (rounds, head, rem)
        print("轮次：%s（每轮别超 1000 条）" % plan)
        print("提示：译文必须由当前 agent 模型自己写；禁止 translator/providers/翻译 API。")
    return 0


# ================================================================
# 6 插件
# ================================================================
def cmd_plugin_unpack(args):
    game, _st = _common(args)
    res = PI.unpack(game)
    if not res.get("ok"):
        CM.die("解包失败：%s" % "；".join(res.get("errors") or []))
    print("解包：%d 个插件 / %d 个文件 → %s" % (
        res.get("plugins"), res.get("files"), res.get("root")))
    return 0


def cmd_plugin_extract(args):
    game, _st = _common(args)
    if not PI.plugin_roots(game) and not os.path.isfile(
            os.path.join(game, "Data", "PluginScripts.rxdata")):
        print("这个游戏没有插件源码（没有 Plugins/，也没有 PluginScripts.rxdata），跳过第 6 步。")
        return 0
    if os.path.isfile(os.path.join(game, "Data", "PluginScripts.rxdata")) \
            and not os.path.isdir(os.path.join(game, "Plugins-p")):
        res = PI.unpack(game)
        print("先解包：%d 个文件" % (res.get("files") or 0))
    res = PI.extract(game)
    if not res.get("ok"):
        CM.die(res.get("error") or "插件文本同步失败")
    print("插件源码 %d 个文件，可译 _INTL 文案 %d 条" % (
        res["files"], res["strings"]))
    print("源文本缺少的文案：%d 条（已通过缓存工作单补进 SCRIPT_TEXTS.txt）" % len(
        res.get("added") or []))
    if res.get("work_json"):
        print("工作单：%s（待翻 %d 条）" % (res["work_json"], res.get("work", 0)))
    else:
        print("源文本：%s" % res.get("script_texts"))
    print("报告：%s" % res.get("report"))
    return 0


def cmd_plugin_apply(args):
    game, _st = _common(args)
    st = PI.apply(game)
    if not st.get("ok"):
        CM.die(st.get("error") or "插件文本同步失败")
    wb = st.get("writeback") or {}
    print("插件源码不回填；缺失文案已同步进 SCRIPT_TEXTS.txt（新增 %d 条）" % len(
        st.get("added") or []))
    print("句子缓存回写：%d 个文件 / %d 条；译文 %d 行" % (
        wb.get("files", 0), wb.get("applied", 0), wb.get("file_lines", 0)))
    if wb:
        print("下一步：python pkmn.py compile   # 编译语言包")
    return 0


def cmd_plugin_compile(args):
    game, _st = _common(args)
    print("当前流程不回填插件源码，也不重编译 PluginScripts.rxdata。")
    print("插件文字走 SCRIPT_TEXTS 语言包：请运行 python pkmn.py compile")
    return 0


def cmd_plugin_check(args):
    game, _st = _common(args)
    st = QA.check_plugin(game)
    print("插件 _INTL %d 条：未进 SCRIPT_TEXTS.txt %d 条，未翻 %d 条" % (
        st.get("total", 0), st.get("missing", st["leftover"]),
        st.get("untranslated", 0)))
    print("报告：%s" % os.path.join(CM.reports_dir(game), "qa_plugin.md"))
    return 0 if not st["leftover"] and not st["control_mismatch"] else 3


# ================================================================
# 6.5 硬编码可见文本（显示期映射脚本）
# ================================================================
def cmd_rawtext_extract(args):
    game, _st = _common(args)
    st = RT.extract(game, include_candidates=getattr(
        args, "include_candidates", False))
    if not st.get("ok"):
        CM.die(st.get("error") or "硬编码文本提取失败")
    print("扫描：脚本 %d 个 / 插件 %d 个 → 硬编码可见文本 %d 条"
          "（工作单已有译文 %d 条）" % (
              st.get("scripts", 0), st.get("plugins", 0),
              st.get("total", 0), st.get("kept", 0)))
    if st.get("candidates"):
        if st.get("include_candidates"):
            print("已按 --include-candidates 纳入候选串 %d 条（含未命中显示上下文的）"
                  % st["candidates"])
        else:
            print("另有未命中显示上下文的候选 %d 条；可用 rawtext discover 查看上下文，"
                  "或在规则文件 %s 里补 extra_calls/extra_vars/extra_assign，"
                  "或加 --include-candidates 全部纳入" % (
                      st["candidates"], st.get("rules_file")))
    print("工作单：%s（待翻 %d 条）" % (st["work_json"], st.get("todo", 0)))
    print("提示：用 batch split / merge 翻完后运行 python pkmn.py rawtext apply")
    return 0


def cmd_rawtext_discover(args):
    game, _st = _common(args)
    st = RT.discover(game)
    print("已识别硬编码可见文本 %d 条；候选（像文案但未命中显示上下文）%d 条" % (
        st.get("matched", 0), st.get("candidates", 0)))
    rows = st.get("top_contexts") or []
    if rows:
        print("候选上下文排行（优先把真正的显示入口 / 变量加进 rules.json）：")
        for r in rows[:12]:
            samples = " / ".join(r.get("samples") or [])
            print("  %-34s %4d 条  %s" % (
                r["label"], r["strings"], samples[:80]))
    print("报告：%s" % st.get("report"))
    print("候选 JSON：%s" % st.get("json"))
    print("规则文件：%s（extra_calls / extra_vars / extra_assign / ignore，支持 * 通配）"
          % st.get("rules_file"))
    return 0


def cmd_rawtext_apply(args):
    game, _st = _common(args)
    st = RT.apply(game)
    if not st.get("ok"):
        CM.die(st.get("error") or "映射脚本生成失败")
    print("映射表 %d 条（工作单共 %d 条，未翻 %d 条）；片段兜底 %d 条；合成句模板 %d 条" % (
        st["table"], st["total"], st["pending"],
        st.get("fragments") or 0, st.get("templates") or 0))
    if st.get("merged"):
        print("已自动并入未合并批次的译文：%d 条" % st["merged"])
    for t in st.get("targets") or []:
        print("已安装：%s" % t)
    for b in st.get("backups") or []:
        print("旧文件备份：%s" % b)
    print("说明：只在显示文本时按原文查表替换成中文，不改内部索引 / 存档。")
    return 0


def cmd_rawtext_check(args):
    game, _st = _common(args)
    st = RT.check(game)
    print("硬编码文本 %d 条：已翻 %d 条，待翻 %d 条；脚本新增未入工作单 %d 条" % (
        st["total"], st["filled"], st["untranslated"], st["missing"]))
    print("报告：%s" % st["report"])
    return 0 if not st["untranslated"] and not st["missing"] else 3


# ================================================================
# 7 全量校检
# ================================================================
def cmd_qa(args):
    game, _st = _common(args)
    if args.what == "text":
        rep = QA.check_text(game)
        print("文本问题 %d 处" % rep["problems"])
    elif args.what == "terms":
        rep = QA.check_terms(game)
        print("术语问题 %d 处" % rep["problems"])
    elif args.what == "consistency":
        rep = QA.check_consistency(game)
        print("术语不一致 %d 处" % rep["issues"])
    elif args.what == "shift":
        rep = QA.check_shift(game)
        print("错位可疑 %d 条" % rep["issues"])
    elif args.what == "plugin":
        rep = QA.check_plugin(game)
        print("插件残留 %d 条" % rep["leftover"])
    else:
        rep = QA.check_all(game)
        print("全量校检：文本 %d、术语 %d、一致性 %d、错位 %d、插件 %d" % (
            rep["text"]["problems"], rep["terms"]["problems"],
            rep["consistency"]["issues"], rep["shift"]["issues"],
            rep["plugin"]["leftover"]))
    print("报告目录：%s" % CM.reports_dir(game))
    return 0


# ================================================================
# 8 / 9 编译 / 插件字体
# ================================================================
def cmd_compile(args):
    game, _st = _common(args)
    sources = args.dirs or CM.text_dirs(game)
    if not sources:
        CM.die("没有文本目录可编译，先跑 extract")
    rep = C.intl_compile_paths(game, sources, out_path=args.out,
                               apply_language=not args.no_language)
    if not rep.get("ok", True):
        CM.die("编译失败：%s" % rep.get("error"))
    outs = rep.get("outs") or ([rep.get("out")] if rep.get("out") else [])
    print("编译完成：%d 条 → %s" % (rep.get("entries", 0),
                                   "、".join(str(o) for o in outs) or "（仅地图名）"))
    if rep.get("language"):
        print("语言表：%s" % (rep["language"].get("changed") and "已加入中文"
                              or "已有中文"))
    return 0


def cmd_install(args):
    game, _st = _common(args)
    font = args.font or config.FONT_FILE
    rep = C.plugin_inject_paths([game], font_file=font)
    r = (rep or [{}])[0]
    if not r.get("ok", True):
        CM.die("植入失败：%s" % r.get("error"))
    print("中文文本处理插件 + 字体已植入")
    print("插件本体：Essentials %s 版" % r.get("variant", "?"))
    print("字体：%s" % os.path.basename(font))
    return 0


# ================================================================
# 状态
# ================================================================
def cmd_temp(args):
    game, _st = _common(args)
    print(CM.temp_dir(game))
    return 0


def cmd_resources(args):
    game, _st = _common(args)
    arcs = RG.find_archives(game)
    if not arcs:
        print("没有 .rgssad / .rgss2a / .rgss3a")
        return 0
    print("发现加密归档：")
    for a in arcs:
        print("  - %s（%.1f MB）" % (a["name"], a["size"] / 1048576.0))
    rep = RG.extract(game, tool=args.tool or "", output=args.output or "",
                     overwrite=args.overwrite, force=args.force,
                     python_only=args.python_only, keep=args.keep,
                     emit=print)
    if not rep.get("ok"):
        CM.die("解包失败：%s" % rep.get("error"))
    if rep.get("skipped"):
        print(rep.get("message") or "已跳过")
        return 0
    for r in rep.get("results") or []:
        if args.output:
            n = 0
            for _dp, _dn, fs in os.walk(r["stage"]):
                n += len(fs)
            print("完成：%s → %s（%d 个文件，%s，%.1f 秒）" % (
                os.path.basename(r["archive"]), r["stage"], n,
                r["method"], r["seconds"]))
        else:
            print("完成：%s → 游戏目录（新增 %d / 跳过 %d，%s，%.1f 秒）" % (
                os.path.basename(r["archive"]), r["added"], r["skipped"],
                r["method"], r["seconds"]))
    return 0


def cmd_status(args):
    game, _st = _common(args)
    info = PT.detect_plugin_engine(game)
    total, filled = CM.count_cache(game)
    chars_p = os.path.join(CM.state_dir(game), "chars", "characters.json")
    cards = CM.json_read(chars_p, [])
    print("游戏：%s" % game)
    print("引擎：Essentials %s（插件变体 %s，依据 %s）" % (
        info.get("version") or "读不到", info.get("variant"),
        info.get("source")))
    print("源语言：%s" % config.SOURCE_LANG)
    arcs = RG.find_archives(game)
    if arcs:
        print("加密归档：%s；缺资源：%s" % (
            "、".join(a["name"] for a in arcs),
            "、".join(RG.missing_resources(game)) or "无"))
    print("文本目录：%s" % ("、".join(CM.text_dirs(game)) or "未提取"))
    print("工作单：%d 条，已填 %d 条，待翻 %d 条" % (
        total, filled, total - filled))
    print("角色卡：%d 个" % (len(cards) if isinstance(cards, list) else 0))
    print("术语表：%d 条" % len(getattr(PR, "_TERM_SINGLE", {}) or {}))
    reports = sorted(f for f in os.listdir(CM.reports_dir(game))
                     if f.endswith(".md"))
    print("报告：%s" % ("、".join(reports) or "无"))
    return 0


# ================================================================
# 参数
# ================================================================
def build_parser():
    p = argparse.ArgumentParser(
        prog="pkmn.py",
        description="宝可梦 Essentials 同人游戏汉化流水线")
    p.add_argument("--game", "-g", help="游戏根目录（含 Data）；默认当前目录")
    p.add_argument("--src-lang", help="源语言（英文/德文/法文/西班牙文/…）")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", help="环境 + 游戏自检（检测到加密资源会自动解包）")
    d.add_argument("--no-extract", action="store_true",
                   help="只检测，不自动解包 RGSS 加密资源")
    sub.add_parser("detect", help="识别引擎版本 / 文本方案 / PBS 版本")
    sub.add_parser("status", help="汉化进度")
    sub.add_parser("temp", help="创建/打印本技能的临时目录")

    rs = sub.add_parser("resources", help="解包 Game.rgssad 等加密资源")
    rs.add_argument("--tool", help="修改版 RPGMakerDecrypter GUI 的路径")
    rs.add_argument("--output", help="只解到这个目录，不合并回游戏")
    rs.add_argument("--python-only", action="store_true",
                    help="跳过 GUI，只用内置 RGSSAD v1 解包器")
    rs.add_argument("--overwrite", action="store_true",
                    help="合并时覆盖游戏里已有的同名文件（默认不覆盖）")
    rs.add_argument("--force", action="store_true",
                    help="关键资源目录已存在也重新解包")
    rs.add_argument("--keep", action="store_true", help="保留临时解包目录")

    e = sub.add_parser("extract", help="第 1 步：提取本地化文本")
    e.add_argument("--out", help="输出目录（默认 Text_<语言>/）")

    pb = sub.add_parser("pbs", help="第 2 步：提取 PBS 到游戏目录")
    pb.add_argument("--family", help="强制指定 PBS 版本族（v16..v21）")

    t = sub.add_parser("terms", help="第 3/4 步：术语缓存")
    ts = t.add_subparsers(dest="terms_cmd", required=True)
    te = ts.add_parser("extract", help="导出术语工作单 + PBS 校验")
    te.add_argument("--files", nargs="*", help="只处理这些名字文件")
    ts.add_parser("verify", help="校验术语缓存与 PBS 的对应关系")
    tf = ts.add_parser("fix", help="按 PBS 纠正名字:描述 的右侧")
    tf.add_argument("--dry-run", action="store_true")
    ts.add_parser("report", help="检查术语报告（空译名/回显/残留英文）")
    ts.add_parser("writeback", help="回写已翻术语缓存并记入术语表")

    s = sub.add_parser("sentences", help="第 5 步：句子缓存")
    ss = s.add_subparsers(dest="sent_cmd", required=True)
    se = ss.add_parser("extract", help="导出句子工作单")
    se.add_argument("--files", nargs="*")
    se.add_argument("--only", nargs="*", help="只处理这些 section，如 EVENT_TEXTS")
    ss.add_parser("writeback", help="回写已翻句子缓存")

    ch = sub.add_parser("chars", help="剧情角色卡")
    cs = ch.add_subparsers(dest="chars_cmd", required=True)
    cs.add_parser("scan", help="扫描 EVENT_TEXTS 说话人")
    ci = cs.add_parser("init", help="生成角色卡骨架")
    ci.add_argument("--force", action="store_true", help="覆盖已有角色卡")
    cs.add_parser("validate", help="校验角色卡")

    b = sub.add_parser("batch", help="翻译批次")
    bs = b.add_subparsers(dest="batch_cmd", required=True)
    bp = bs.add_parser("split", help="切批（带术语/角色卡/上下文）")
    bp.add_argument("--file", help="只处理这个工作单")
    bp.add_argument("--size", type=int, default=40)
    bp.add_argument("--context", type=int, default=6)
    bs.add_parser("merge", help="把批次里的 dst 合并回工作单")
    bs.add_parser("status", help="工作单进度")

    q = sub.add_parser("qa", help="第 7 步：校检")
    q.add_argument("what", nargs="?", default="all",
                   choices=["all", "text", "terms", "consistency",
                            "shift", "plugin"])

    pl = sub.add_parser("plugin", help="第 6 步：插件文本")
    ps = pl.add_subparsers(dest="plugin_cmd", required=True)
    ps.add_parser("unpack", help="解包 PluginScripts.rxdata")
    ps.add_parser("extract", help="导出插件 _INTL 工作单")
    ps.add_parser("apply", help="写回插件 .rb 并编译回容器")
    ps.add_parser("compile", help="把 Plugins-p 编译回容器")
    ps.add_parser("check", help="校检插件残留")

    rt = sub.add_parser("rawtext", help="硬编码可见文本 → 显示期中文映射脚本")
    rs2 = rt.add_subparsers(dest="rawtext_cmd", required=True)
    rte = rs2.add_parser(
        "extract", help="扫描脚本/插件硬编码可见文本，生成 RAW_TEXTS 工作单")
    rte.add_argument("--include-candidates", action="store_true",
                     help="把未命中显示上下文、但像玩家文案的候选串也纳入工作单")
    rs2.add_parser("discover",
                   help="列出未命中上下文的候选硬编码文本与规则建议")
    rs2.add_parser("apply",
                   help="按工作单译文生成并安装 RawTextTranslator 映射脚本")
    rs2.add_parser("check", help="校检硬编码文案翻译进度并生成报告")

    cp = sub.add_parser("compile", help="第 8 步：编译语言包并加入中文语言")
    cp.add_argument("--dirs", nargs="*", help="要编译的文本目录")
    cp.add_argument("--out", help="输出 .dat 路径")
    cp.add_argument("--no-language", action="store_true",
                    help="不写入 Settings 的 LANGUAGES")

    ins = sub.add_parser("install", help="第 9 步：植入中文插件 + 字体")
    ins.add_argument("--font", help="字体文件（默认内置萝莉体）")
    return p


def main(argv=None):
    p = build_parser()
    args = p.parse_args(argv)
    table = {
        "doctor": cmd_doctor, "detect": cmd_detect, "status": cmd_status,
        "extract": cmd_extract, "pbs": cmd_pbs,
        "compile": cmd_compile, "install": cmd_install,
        "resources": cmd_resources, "temp": cmd_temp,
    }
    if args.cmd in table:
        return table[args.cmd](args)
    if args.cmd == "terms":
        return {
            "extract": cmd_terms_extract, "verify": cmd_terms_verify,
            "fix": cmd_terms_fix, "report": cmd_terms_report,
            "writeback": cmd_terms_writeback,
        }[args.terms_cmd](args)
    if args.cmd == "sentences":
        return {"extract": cmd_sent_extract,
                "writeback": cmd_sent_writeback}[args.sent_cmd](args)
    if args.cmd == "chars":
        return {"scan": cmd_chars_scan, "init": cmd_chars_init,
                "validate": cmd_chars_validate}[args.chars_cmd](args)
    if args.cmd == "batch":
        return {"split": cmd_batch_split, "merge": cmd_batch_merge,
                "status": cmd_batch_status}[args.batch_cmd](args)
    if args.cmd == "qa":
        return cmd_qa(args)
    if args.cmd == "plugin":
        return {"unpack": cmd_plugin_unpack, "extract": cmd_plugin_extract,
                "apply": cmd_plugin_apply, "compile": cmd_plugin_compile,
                "check": cmd_plugin_check}[args.plugin_cmd](args)
    if args.cmd == "rawtext":
        return {"extract": cmd_rawtext_extract,
                "discover": cmd_rawtext_discover,
                "apply": cmd_rawtext_apply,
                "check": cmd_rawtext_check}[args.rawtext_cmd](args)
    p.print_help()
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[中断]")
        sys.exit(130)
