# 宝可梦同人游戏汉化技能

术语库、七世代中文插件、字体、提示词和九步汉化流水线。
给 agent 用的入口是 `SKILL.md`；给人看的入口是下面三条命令。

v3.0 起：插件 `_INTL` 不再回填插件源码，缺失文案补进 `SCRIPT_TEXTS.txt` 后走语言包；
脚本 / 插件里硬编码的用户可见文本走 `rawtext` 发现并生成只在显示时生效的中文映射脚本
（`RawTextTranslator`，不改内部索引）；识别不写死函数名——语义名 / 变量传播（含
`textpos.push(["..."])`）/ 规则文件 `rules.json` / `rawtext discover` 候选报告；
资源 / 图片索引类 `_INTL` 保持原文；所有临时与备份文件统一放到临时目录
（`temp*/backups/`、`temp*/staging/`）。

v3.1 起：硬编码文本识别补齐「索引赋值数据表」——`text[i] = ["…", "…"]`、
`tv_data[i] = [["…", "…"], bitmap, true]` 这类按表存放的整屏/多行台词（变量名不含 UI 词时
用 `rules.json` 的 `extra_vars` 点名）；拼接句（`+` / `<<` / `#{}` 插值）按「合成句模板 →
译文」生成映射（`*` 表示动态占位，如 `That Trainer’s name is *.`），整串与模板都没命中时
用「片段兜底」逐个替换；`RawTextTranslator` 依次查 `TABLE` → `TEMPLATES` → `FRAGMENTS`。

v3.2 起：修复老游戏（PBS / `Data/*.dat` 非标准格式、名字↔描述配对建不出来）时
`ABILITY_DESCRIPTIONS` / `ITEM_DESCRIPTIONS` / `MOVE_DESCRIPTIONS` 等描述文件
缺少 `*_translated.txt`、导致 `compile` 把已有语言包里的译文覆盖回原文的问题——
`extract` / `writeback` 会从缓存补齐译文文件，`compile` 对仍缺译文文件的段先从已有
语言包复用译文并打印醒目警告。

## 硬性约束

- **译文只能由使用本技能的 agent 模型自己写。** 不得调用任何机翻接口、
  翻译 API 或翻译库（包括仓库里的 `lib/translator.py`、`lib/providers.py`——
  那是旧 GUI 的遗留链路），也不得转交给别的模型/子 agent 代翻。
- **一轮 800–1000 条。** 待翻条目超过 1000 条必须分多轮，每轮落盘后再继续；
  `pkmn.py batch status` 会直接给出建议轮次。
- **专名必须译。** 人名、书名、公司名、音乐名、地名一律译成中文，译文里不留成块外文。
  `\tg[Owen]` / `\xn[Owen]` 括号里的人名同样要译（`\tg[欧文]`），标签本体和方括号不动。
  只有控制码、资源路径和术语表明确保留的条目例外。

```bash
python pkmn.py doctor                  # 环境 + 游戏自检（检测到 .rgssad 会自动解包）
python pkmn.py resources               # 手动解包加密资源
python pkmn.py status                  # 汉化进度
python pkmn.py plugin extract          # 插件 _INTL → 补 SCRIPT_TEXTS 缓存（不回填 .rb）
python pkmn.py rawtext discover        # 发现硬编码可见文本候选 + 上下文排行 + rules.json 模板
python pkmn.py rawtext extract         # 硬编码可见文本 → RAW_TEXTS 工作单（规则/语义/变量传播）
python pkmn.py rawtext apply           # 生成/安装 RawTextTranslator 显示期映射脚本
python pkmn.py rawtext check           # 硬编码文本待翻 / 新增漏项校检
python pkmn.py --help                  # 全部子命令
```

游戏目录默认取当前工作目录；不在游戏根目录时加 `--game "<游戏目录>"`。

临时文件统一放本技能建立的临时目录（游戏侧 `<游戏>/temp`、技能工作区 `temp`）；
如果 `temp` 已存在但不是本技能建的，就用 `temp1`，再占用就 `temp2`。
不覆盖、不改名已有目录；旧文件备份写到 `<临时目录>/backups/`，原子写中转在
`<临时目录>/staging/`，不在 `Data/`、`Plugins/`、`Text_*` 旁边留 `.bak`/`.orig`/`.tmp`。路径用：

```bash
python pkmn.py temp
```

加密资源（`.rgssad` / `.rgss2a` / `.rgss3a`）默认用你本机的
`E:\RPGMakerDecrypter-master\RPGMakerDecrypter-GUI.exe` 解包，
可用 `--tool` 或环境变量 `PKMN_RPGDECRYPT_EXE` 改路径。
没有 GUI / 不是 Windows 时，XP 的 `.rgssad` 会退回内置纯 Python 解包器。

## 安装

需要 **Python 3.9+**（Windows 安装时勾选 “Add Python to PATH”）。

Windows 双击 `install_env.bat`；Linux/macOS 用：

```bash
bash install_env.sh
```

安装脚本默认先走**清华镜像**，失败自动回**官方 PyPI**。  
手动安装时也可以直接用清华源：

```bash
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

技能不再内置 Python 环境，仓库因此只有约 23MB。  
`pkmn.py` 启动时会检查版本与依赖，缺什么会直接打印对应安装命令。

## 目录

| 路径 | 内容 |
| --- | --- |
| `pkmn.py` | 启动器，检查 Python 3.9+ 与依赖 |
| `lib/` | 工具本体、术语库、插件本体、字体、提示词、参考译文 |
| `scripts/` | 命令行实现（含 RGSS 资源解包、`rawtext.py` 硬编码显示期映射） |
| `assets/prompts/` | 分类翻译规程（含 `plugin.md`、`rawtext.md`） |
| `assets/characters/` | 角色卡模板 |
| `references/` | 格式与角色卡说明 |
| `runtime/` | 可选便携环境（默认不附带） |

## 可选：便携环境

如果不想动系统 Python，可以自己建一个环境放进 `runtime/python/`：

```bash
python -m venv runtime/python
runtime/python/Scripts/python.exe -m pip install -r requirements.txt
```

之后 `pkmn.py` 会优先使用它。Linux/macOS 路径是 `runtime/python/bin/python`。
