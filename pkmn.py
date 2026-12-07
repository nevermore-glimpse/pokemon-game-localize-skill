#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""宝可梦同人游戏汉化技能 —— 启动器。

需要 Python 3.9+ 和四个依赖：
    pip install -r requirements.txt

也支持可选的便携环境：把任意 Python 虚拟环境放到 runtime/python/
（Windows 下 python.exe 在 runtime/python/Scripts/，其它平台在
runtime/python/bin/），启动器会优先使用它。
"""
import importlib.util
import os
import sys


ROOT = os.path.dirname(os.path.abspath(__file__))
RUNTIME_PY = os.path.join(ROOT, "runtime", "python", "Scripts", "python.exe")
if os.name != "nt":
    RUNTIME_PY = os.path.join(ROOT, "runtime", "python", "bin", "python")

REQUIRED = (
    ("requests", "requests"),
    ("openpyxl", "openpyxl"),
    ("PIL", "pillow"),
    ("rubymarshal", "rubymarshal"),
)


def _reexec_runtime():
    """有可选便携环境就切过去；没有就继续用当前解释器。"""
    if os.environ.get("PKMN_NO_REEXEC") == "1":
        return
    if not os.path.isfile(RUNTIME_PY):
        return
    if os.path.abspath(sys.executable).lower() == os.path.abspath(RUNTIME_PY).lower():
        return
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PKMN_NO_REEXEC"] = "1"
    import subprocess
    try:
        rc = subprocess.call([RUNTIME_PY, os.path.abspath(__file__)]
                             + sys.argv[1:], env=env)
    except OSError:
        return
    raise SystemExit(rc)


def _utf8():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _check_env():
    if sys.version_info < (3, 9):
        print("✘ 需要 Python 3.9 或更高版本，当前是 %s"
              % sys.version.split()[0], file=sys.stderr)
        print("  下载：https://www.python.org/downloads/", file=sys.stderr)
        raise SystemExit(2)
    missing = [pkg for mod, pkg in REQUIRED
               if importlib.util.find_spec(mod) is None]
    if missing:
        print("✘ 缺少 Python 依赖：%s" % "、".join(missing), file=sys.stderr)
        print("  在技能目录执行（默认清华源）：", file=sys.stderr)
        print('    python -m pip install -r "%s" -i '
              'https://pypi.tuna.tsinghua.edu.cn/simple'
              % os.path.join(ROOT, "requirements.txt"), file=sys.stderr)
        script = "install_env.bat" if os.name == "nt" else "install_env.sh"
        print("  或直接运行：%s（清华失败会自动回官方源）" % script,
              file=sys.stderr)
        raise SystemExit(2)


_reexec_runtime()
_utf8()
_check_env()

sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "lib"))

try:
    import cli
except ImportError as e:
    print("✘ 加载失败：%s" % e, file=sys.stderr)
    print("  请确认技能目录完整，并已安装 requirements.txt 里的依赖。",
          file=sys.stderr)
    raise SystemExit(2)

if __name__ == "__main__":
    raise SystemExit(cli.main())
