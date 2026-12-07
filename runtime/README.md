# 可选便携 Python 环境

仓库**不附带** Python 运行时。`pkmn.py` 默认使用系统 Python 3.9+，
依赖用 `pip install -r requirements.txt` 安装。

如果你想把环境隔离在技能目录里，在这里建一个虚拟环境：

```bash
python -m venv runtime/python
runtime/python/Scripts/python.exe -m pip install -r requirements.txt
```

目录结构必须是：

```
runtime/python/Scripts/python.exe   （Windows）
runtime/python/bin/python           （Linux/macOS）
```

建好后 `pkmn.py` 会优先使用它；删掉也不影响系统 Python 方式的运行。
