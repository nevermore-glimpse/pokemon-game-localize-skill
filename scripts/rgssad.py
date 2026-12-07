# -*- coding: utf-8 -*-
"""RGSSAD / RGSS2A / RGSS3A 加密资源检测与解包。

优先调用用户自己的 RPGMakerDecrypter 修改版 GUI（Windows，自动填路径并点按钮）；
没有工具 / 不是 Windows / 工具失败时，对 RPG Maker XP 的 .rgssad 使用内置
纯 Python 解包器（无第三方依赖，Windows / Linux / Android Termux 都能跑）。

无论走哪条路，都先解到临时目录，再**只补游戏目录里缺失的文件**；
默认不覆盖已有文件，避免把已经改过的 Data / Scripts 打回旧版本。
"""
import ctypes
import os
import shutil
import struct
import subprocess
import time
from ctypes import wintypes

import common as CM

ARCHIVE_EXTS = (".rgssad", ".rgss2a", ".rgss3a")
DEFAULT_TOOL_PATHS = (
    r"E:\RPGMakerDecrypter-master\RPGMakerDecrypter-GUI.exe",
)
RESOURCE_DIRS = ("Graphics", "Audio", "Data", "Fonts")


# ================================================================
# 检测
# ================================================================
def find_archives(game):
    out = []
    try:
        names = sorted(os.listdir(game))
    except OSError:
        return out
    for fn in names:
        low = fn.lower()
        if not low.endswith(ARCHIVE_EXTS):
            continue
        p = os.path.join(game, fn)
        if os.path.isfile(p):
            out.append({"path": p, "name": fn,
                        "ext": os.path.splitext(low)[1],
                        "size": os.path.getsize(p)})
    return out


def _dir_empty(path):
    try:
        return not os.listdir(path)
    except OSError:
        return True


def missing_resources(game):
    """看游戏根目录缺哪些关键资源目录。"""
    missing = []
    for name in ("Graphics", "Audio", "Data"):
        p = os.path.join(game, name)
        if not os.path.isdir(p) or _dir_empty(p):
            missing.append(name)
    if not os.path.isdir(os.path.join(game, "Fonts")):
        missing.append("Fonts")
    return missing


def needs_extract(game):
    """只有「关键资源确实缺」才解包。

    ★ 不能把 Audio / Fonts 缺失当成必须解包：有些游戏音频/字体本来就在外面
      或走 RTP，归档里根本没有；否则每次 doctor 都会白解一遍。
    """
    arcs = find_archives(game)
    if not arcs:
        return False
    g = os.path.join(game, "Graphics")
    if not os.path.isdir(g) or _dir_empty(g):
        return True
    data = os.path.join(game, "Data")
    if not os.path.isdir(data) or _dir_empty(data):
        return True
    return False


def default_tool():
    env = os.environ.get("PKMN_RPGDECRYPT_EXE")
    if env and os.path.isfile(env):
        return env
    for p in DEFAULT_TOOL_PATHS:
        if os.path.isfile(p):
            return p
    here = os.path.join(CM.SKILL_DIR, "tools",
                        "RPGMakerDecrypter-GUI.exe")
    if os.path.isfile(here):
        return here
    return ""


# ================================================================
# GUI 自动化（用户修改版）
# ================================================================
_WM_SETTEXT = 0x000C
_WM_CLOSE = 0x0010
_BM_CLICK = 0x00F5


def _win_text(hwnd):
    n = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _win_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _children(hwnd):
    rows = []
    user32 = ctypes.windll.user32
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p,
                                   ctypes.c_void_p)

    def cb(h, _l):
        rows.append((h, _win_class(h), _win_text(h)))
        return True

    user32.EnumChildWindows(hwnd, proc_type(cb), 0)
    return rows


def _find_window(timeout=30):
    user32 = ctypes.windll.user32
    end = time.time() + timeout
    while time.time() < end:
        h = user32.FindWindowW(None, "RPG Maker Decrypter")
        if h:
            return h
        time.sleep(0.3)
    return 0


def _click(hwnd):
    ctypes.windll.user32.SendMessageW(hwnd, _BM_CLICK, 0, 0)


def _set_text(hwnd, value):
    ctypes.windll.user32.SendMessageW(
        hwnd, _WM_SETTEXT, 0, ctypes.c_wchar_p(value))


def _static_texts(hwnd):
    return [t for _h, c, t in _children(hwnd) if "Static" in c]


def _gui_extract(tool, archive, out_dir, emit=None, timeout=1800):
    """启动修改版 GUI，填归档 / 输出路径，点「读取归档信息」→「开始解包」。"""
    if os.name != "nt":
        return {"ok": False, "error": "GUI 自动化只支持 Windows"}
    if not os.path.isfile(tool):
        return {"ok": False, "error": "找不到工具：%s" % tool}

    say = emit or (lambda *_a: None)
    os.makedirs(out_dir, exist_ok=True)
    proc = subprocess.Popen([tool])
    hwnd = 0
    try:
        hwnd = _find_window(30)
        if not hwnd:
            return {"ok": False, "error": "工具窗口没有出现"}
        rows = _children(hwnd)
        edits = [h for h, c, _t in rows if "Edit" in c]
        if len(edits) < 2:
            return {"ok": False, "error": "工具界面里找不到两个路径输入框"}
        _set_text(edits[0], os.path.abspath(archive))
        _set_text(edits[1], os.path.abspath(out_dir))

        buttons = {}
        for h, c, t in rows:
            if "Button" in c and t:
                buttons.setdefault(t, h)
        read_btn = (buttons.get("读取归档信息") or buttons.get("读取归档")
                    or buttons.get("Load"))
        start_btn = (buttons.get("开始解包") or buttons.get("解包")
                     or buttons.get("Extract"))
        if not read_btn or not start_btn:
            return {"ok": False,
                    "error": "工具界面里找不到「读取归档信息 / 开始解包」按钮"}

        say("  读取归档信息…")
        _click(read_btn)
        end = time.time() + 90
        loaded = False
        while time.time() < end:
            time.sleep(0.5)
            if any(("文件数" in t or "Version" in t or "版本：" in t)
                   for t in _static_texts(hwnd)):
                loaded = True
                break
            if proc.poll() is not None:
                break
        if not loaded:
            return {"ok": False, "error": "读取归档信息超时 / 失败"}

        say("  开始解包（大归档可能要一两分钟）…")
        _click(start_btn)
        end = time.time() + timeout
        done = False
        last = ""
        while time.time() < end:
            time.sleep(0.5)
            texts = _static_texts(hwnd)
            status = texts[-1] if texts else ""
            if status != last and ("/" in status or "完成" in status):
                say("  " + status)
                last = status
            if any(("完成：" in t or "失败" in t or "错误" in t
                    or "已取消" in t) for t in texts):
                done = True
                break
            if proc.poll() is not None:
                break
        return {"ok": done, "error": "" if done else "解包超时 / 工具提前退出"}
    finally:
        if hwnd:
            try:
                ctypes.windll.user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
            except Exception:
                pass
        try:
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass


# ================================================================
# 内置 RGSSAD v1（XP）解包
# ================================================================
def _safe_rel(name):
    rel = str(name).replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return ""
    return "/".join(parts)


def extract_rgssad_v1(archive, out_dir, emit=None):
    """解 RPG Maker XP 的 .rgssad（版本 1）。返回文件数。"""
    say = emit or (lambda *_a: None)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    total = 0
    with open(archive, "rb") as f:
        header = f.read(8)
        if len(header) < 8 or header[:7] != b"RGSSAD\x00" or header[7] != 1:
            raise ValueError("不是 RPG Maker XP 的 RGSSAD v1：%s"
                             % os.path.basename(archive))
        key = 0xDEADCAFE
        while True:
            raw = f.read(4)
            if len(raw) < 4:
                break
            name_len = struct.unpack("<I", raw)[0] ^ key
            key = (key * 7 + 3) & 0xFFFFFFFF
            if name_len == 0:
                break
            if name_len > 4096:
                raise ValueError("归档条目长度异常（%d），文件可能损坏"
                                 % name_len)
            name = bytearray(f.read(name_len))
            for i in range(name_len):
                name[i] ^= key & 0xFF
                key = (key * 7 + 3) & 0xFFFFFFFF
            size = struct.unpack("<I", f.read(4))[0] ^ key
            key = (key * 7 + 3) & 0xFFFFFFFF
            rel = _safe_rel(name.decode("utf-8", "replace"))
            if not rel:
                f.seek(size, 1)
                continue
            data = bytearray(f.read(size))
            # ★ 文件数据用 4 字节密钥块 XOR，密钥块逐块推进；
            #   但**不改写主密钥**，下一条名字/长度仍用原 key（实测格式）。
            dk = key
            for i in range(0, size, 4):
                kb = struct.pack("<I", dk)
                remain = min(4, size - i)
                for j in range(remain):
                    data[i + j] ^= kb[j]
                dk = (dk * 7 + 3) & 0xFFFFFFFF
            dest = os.path.join(out_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(dest) or out_dir, exist_ok=True)
            with open(dest, "wb") as o:
                o.write(data)
            total += 1
            if total % 2000 == 0:
                say("  已解 %d 个文件…" % total)
    return total


# ================================================================
# 合并
# ================================================================
def merge_tree(src, dst, overwrite=False, backup_dir="", emit=None):
    """把 src 里的文件补进 dst；默认只补缺失，不覆盖。"""
    say = emit or (lambda *_a: None)
    added = skipped = 0
    bytes_added = 0
    for dirpath, _dirnames, filenames in os.walk(src):
        rel_dir = os.path.relpath(dirpath, src)
        target_dir = dst if rel_dir == "." else os.path.join(dst, rel_dir)
        os.makedirs(target_dir, exist_ok=True)
        for fn in filenames:
            sp = os.path.join(dirpath, fn)
            tp = os.path.join(target_dir, fn)
            if os.path.exists(tp) and not overwrite:
                skipped += 1
                continue
            if os.path.exists(tp) and overwrite and backup_dir:
                bp = os.path.join(backup_dir, rel_dir, fn) \
                    if rel_dir != "." else os.path.join(backup_dir, fn)
                os.makedirs(os.path.dirname(bp), exist_ok=True)
                shutil.copy2(tp, bp)
            shutil.copy2(sp, tp)
            added += 1
            bytes_added += os.path.getsize(sp)
            if added % 3000 == 0:
                say("  已补 %d 个文件…" % added)
    return {"added": added, "skipped": skipped, "bytes": bytes_added}


# ================================================================
# 对外
# ================================================================
def extract(game, tool="", output="", overwrite=False, force=False,
            python_only=False, keep=False, emit=None):
    """检测并解包游戏根目录下的 RGSS 加密归档。

    tool      修改版 GUI 路径（留空自动找）
    output    只解到这个目录，不合并回游戏
    overwrite 合并时覆盖已有文件（默认否）
    force     即使关键资源目录已存在也重新解
    python_only 跳过 GUI，只用内置解包器（仅 .rgssad v1）
    keep      保留临时解包目录
    """
    say = emit or (lambda *_a: None)
    game = os.path.abspath(game)
    arcs = find_archives(game)
    if not arcs:
        return {"ok": False, "error": "游戏目录里没有 .rgssad/.rgss2a/.rgss3a",
                "archives": []}
    if not force and not output and not needs_extract(game):
        return {"ok": True, "skipped": True,
                "archives": arcs,
                "missing": missing_resources(game),
                "message": "关键资源目录已存在，跳过解包（需要重解加 --force）"}

    results = []
    for arc in arcs:
        archive = arc["path"]
        ext = arc["ext"]
        if output:
            stage = os.path.abspath(output)
            merge = False
        else:
            base = os.path.join(CM.temp_dir(game), "rgssad",
                                os.path.splitext(arc["name"])[0])
            stage = base
            merge = True
        if not output and os.path.isdir(stage) and not keep:
            # 上一次中断的默认临时目录：清掉重来
            # ★ 用户用 --output 指定的目录绝不删，避免误删已有文件
            try:
                shutil.rmtree(stage)
            except OSError:
                pass
        os.makedirs(stage, exist_ok=True)

        tool_path = tool or default_tool()
        method = ""
        error = ""
        t0 = time.time()
        if not python_only and os.name == "nt" and tool_path:
            say("使用修改版工具解包：%s" % os.path.basename(tool_path))
            res = _gui_extract(tool_path, archive, stage, emit=say)
            if res.get("ok"):
                method = "gui"
            else:
                error = res.get("error") or "GUI 解包失败"
                say("⚠ %s；尝试内置解包器" % error)

        if not method:
            if ext != ".rgssad":
                return {"ok": False, "archives": arcs,
                        "error": error or ("%s 需要修改版 GUI 工具（内置解包器"
                                           "目前只支持 XP 的 .rgssad）" % ext)}
            say("使用内置 RGSSAD v1 解包器…")
            try:
                n = extract_rgssad_v1(archive, stage, emit=say)
                method = "python"
                say("  解出 %d 个文件" % n)
            except Exception as e:
                return {"ok": False, "archives": arcs,
                        "error": "内置解包失败：%s" % e}

        rec = {"archive": archive, "method": method,
               "seconds": round(time.time() - t0, 1), "stage": stage,
               "added": 0, "skipped": 0, "bytes": 0}
        if merge:
            backup = os.path.join(CM.state_dir(game), "rgssad_backup")
            m = merge_tree(stage, game, overwrite=overwrite,
                           backup_dir=backup, emit=say)
            rec.update(m)
            say("补进游戏目录：新增 %d 个，跳过已存在 %d 个"
                % (m["added"], m["skipped"]))
            if not keep:
                try:
                    shutil.rmtree(stage)
                    parent = os.path.dirname(stage)
                    if os.path.isdir(parent) and not os.listdir(parent):
                        os.rmdir(parent)
                except OSError:
                    pass
        results.append(rec)

    return {"ok": True, "skipped": False, "archives": arcs,
            "results": results}
