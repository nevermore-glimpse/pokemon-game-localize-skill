# -*- coding: utf-8 -*-
"""本技能统一临时目录与备份目录。

规则（与用户约定一致）：
  · 临时根目录固定是 `<游戏根目录>/temp`；若该目录不是本技能建立的
    （没有 `.pkmn_temp` 标记），依次改用 `temp1`、`temp2`……
    不覆盖、不改名、不删除已有目录。
  · **所有临时文件与备份文件都放在该临时目录里**，不再在游戏
    `Data/`、`Plugins/`、`Text_*` 等位置散落 `.bak` / `backup_pkmn/`。
  · 备份按原文件相对游戏根目录的路径镜像到 `<temp>/backups/`，
    例如 `Data/messages_chinese_game.dat` →
    `<temp>/backups/Data/messages_chinese_game.20261225-120000.compile.bak`
    （备份名去掉原扩展名，避免游戏把 `.rb.bak` 当插件脚本再次加载）。
"""
import os
import shutil
import time

TEMP_MARK = ".pkmn_temp"
BACKUP_DIR = "backups"


def _has_mark(path):
    return os.path.isdir(path) and os.path.isfile(os.path.join(path, TEMP_MARK))


def find_temp_root(game):
    """返回已存在的本技能临时目录；还没有建立则返回 ""。"""
    game = os.path.abspath(str(game or ""))
    for n in range(100):
        name = "temp" if n == 0 else "temp%d" % n
        p = os.path.join(game, name)
        if _has_mark(p):
            return p
    return ""


def temp_root(game, create=True):
    """取（必要时创建）本技能临时目录：`<game>/temp`、`temp1` …"""
    game = os.path.abspath(str(game or ""))
    for n in range(100):
        name = "temp" if n == 0 else "temp%d" % n
        p = os.path.join(game, name)
        if os.path.isdir(p):
            if os.path.isfile(os.path.join(p, TEMP_MARK)):
                return p
            continue
        if os.path.exists(p):
            continue
        if not create:
            return p
        try:
            os.makedirs(p, exist_ok=True)
            with open(os.path.join(p, TEMP_MARK), "w", encoding="utf-8") as f:
                f.write("pokemon-game-localize temp dir\n")
        except OSError:
            continue
        return p
    raise RuntimeError("工作目录下找不到可用的 temp 目录：%s" % game)


def temp_subdir(game, *parts):
    p = os.path.join(temp_root(game), *parts)
    os.makedirs(p, exist_ok=True)
    return p


def staged_tmp(target, game=None):
    """给原子写用的临时文件路径（放在 `<temp>/staging/`，不在目标旁边留 `.tmp`）。"""
    game = os.path.abspath(game) if game else find_game(target)
    if game:
        d = os.path.join(temp_root(game), "staging")
    else:
        # 技能自身文件（白名单 / 术语表等）：放工作区技能目录的 temp/staging
        d = os.path.join(_skill_temp_root(), "staging")
    os.makedirs(d, exist_ok=True)
    base = os.path.basename(str(target))
    p = os.path.join(d, "%s.%d.tmp" % (base, os.getpid()))
    i = 2
    while os.path.exists(p):
        p = os.path.join(d, "%s.%d.%d.tmp" % (base, os.getpid(), i))
        i += 1
    return p


def _skill_temp_root():
    """技能目录下的工作区临时目录（技能自身文件的原子写中转用）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    d = os.path.join(root, "temp")
    os.makedirs(d, exist_ok=True)
    return d


def find_game(path):
    """从任意文件/目录向上找游戏根目录（含 Data 或 .pkmn_localize）；找不到返回 ""。"""
    raw = os.path.abspath(str(path or ""))
    cur = raw if os.path.isdir(raw) else os.path.dirname(raw)
    for _ in range(12):
        if os.path.isdir(os.path.join(cur, "Data")) or \
                os.path.isdir(os.path.join(cur, ".pkmn_localize")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def guess_game(path):
    """从任意文件/目录向上找游戏根目录（含 Data 或 .pkmn_localize）。"""
    found = find_game(path)
    if found:
        return found
    raw = os.path.abspath(str(path or ""))
    return os.path.dirname(raw) if not os.path.isdir(raw) else raw


def _rel_to_game(path, game):
    try:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(game))
    except ValueError:
        rel = os.path.basename(path)
    if rel.startswith("..") or os.path.isabs(rel):
        rel = os.path.basename(path)
    return rel


def _stamp():
    return time.strftime("%Y%m%d-%H%M%S")


def backup_path(src_path, game=None, tag=""):
    """为 src_path 生成一个位于 `<temp>/backups/` 下的不重名备份路径。"""
    game = os.path.abspath(game or guess_game(src_path))
    rel = _rel_to_game(src_path, game)
    rel_dir, base = os.path.split(rel)
    stem, _ext = os.path.splitext(base)
    out_dir = os.path.join(temp_root(game), BACKUP_DIR, rel_dir)
    os.makedirs(out_dir, exist_ok=True)
    stamp = _stamp()
    suffix = ("." + tag) if tag else ""
    dst = os.path.join(out_dir, "%s.%s%s.bak" % (stem, stamp, suffix))
    i = 2
    while os.path.exists(dst):
        dst = os.path.join(out_dir, "%s.%s%s.%d.bak" % (stem, stamp, suffix, i))
        i += 1
    return dst


def backup_copy(path, game=None, tag=""):
    """把文件复制一份到临时目录的 backups 下，返回备份路径；文件不存在返回 ""。"""
    if not path or not os.path.isfile(path):
        return ""
    dst = backup_path(path, game=game, tag=tag)
    shutil.copyfile(path, dst)
    return dst


def backup_bytes(path, data, game=None, tag=""):
    """把字节内容写到备份路径（原文件可能已被改写/不存在）。"""
    dst = backup_path(path, game=game, tag=tag)
    with open(dst, "wb") as f:
        f.write(data)
    return dst


def backup_once(path, game=None, tag="orig"):
    """第一次写前留底：备份到 `<temp>/backups/<相对路径>/<原文件名>.<tag>`。

    已有同名留底就不重复写（保留最初那份原始文件）；返回备份路径。
    """
    if not path or not os.path.isfile(path):
        return ""
    game = os.path.abspath(game or guess_game(path))
    rel = _rel_to_game(path, game)
    rel_dir, base = os.path.split(rel)
    out_dir = os.path.join(temp_root(game), BACKUP_DIR, rel_dir)
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "%s.%s" % (base, tag))
    if not os.path.exists(dst):
        shutil.copyfile(path, dst)
    return dst


def marked_backup_copy(path, mark, game=None):
    """按 `_backup` 风格复制：`<temp>/backups/<相对路径>/<原文件名><mark><stamp>.bak`。"""
    game = os.path.abspath(game or guess_game(path))
    rel = _rel_to_game(path, game)
    rel_dir, base = os.path.split(rel)
    out_dir = os.path.join(temp_root(game), BACKUP_DIR, rel_dir)
    os.makedirs(out_dir, exist_ok=True)
    stamp = _stamp() + "%03d" % (int(time.time() * 1000) % 1000)
    dst = os.path.join(out_dir, "%s%s%s.bak" % (base, mark, stamp))
    shutil.copyfile(path, dst)
    return dst


def list_marked_backups(game, mark):
    """列出 `<temp>/backups/` 里带 mark 的备份 → [(备份路径, 原文件路径), ...]。"""
    game = os.path.abspath(game)
    root = find_temp_root(game)
    if not root:
        return []
    bdir = os.path.join(root, BACKUP_DIR)
    if not os.path.isdir(bdir):
        return []
    out = []
    for dp, _dn, fs in os.walk(bdir):
        for fn in fs:
            if mark not in fn or not fn.endswith(".bak"):
                continue
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, bdir)
            rel_dir, base = os.path.split(rel)
            target_base = base.split(mark)[0]
            target = os.path.join(game, rel_dir, target_base) if rel_dir \
                else os.path.join(game, target_base)
            out.append((p, target))
    out.sort(key=lambda kv: kv[0])
    return out
