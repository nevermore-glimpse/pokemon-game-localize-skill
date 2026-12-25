# 插件文本翻译规程

> **硬性约束（不可变通）**：本文件的译文只能由当前 agent 模型自己逐条写出。
> 禁止调用任何机翻接口 / 翻译 API / 翻译库（含仓库内 `lib/translator.py`、
> `lib/providers.py` 与任何本地或云端模型端点），也不许转交给子 agent 代翻。
> 单轮 800–1000 条，超出必须先分轮次；每轮落盘后再继续。

## 新流程（不再回填插件源码）

插件脚本里的可译文案通常是 `_INTL("…")` / `_ISPRINTF("…")` 包起来的界面文本。
**不回填插件 `.rb`、不重编译 `PluginScripts.rxdata`**：这些文案和游戏脚本里的
`_INTL` 一样，走 `SCRIPT_TEXTS.txt` → 语言包流程。

```bash
python pkmn.py plugin extract    # 扫插件 _INTL；缺失的原文补进 SCRIPT_TEXTS.txt，并刷新 SCRIPT_TEXTS.json 工作单
python pkmn.py batch status
python pkmn.py batch split --size 40
#   agent 逐条填 items[].dst（键 = 原文，值 = 中文），单轮 800–1000 条
python pkmn.py batch merge
python pkmn.py sentences writeback   # 或 plugin apply：刷新缓存 + 写回译文文件
python pkmn.py compile               # 编译语言包；游戏才能看到插件文案的中文
python pkmn.py plugin check          # 校检插件 _INTL 是否都已进 SCRIPT_TEXTS 且已翻
```

- 插件源码缺的 `_INTL` 文本由 `plugin extract` 自动追加到 `SCRIPT_TEXTS.txt`，
  并生成 / 刷新 `Text_chinese_cache/SCRIPT_TEXTS.json` 手工缓存工作单；
  已有译文保留。
- `plugin apply` 等价于「刷新同步 + `sentences writeback`」，不写插件 `.rb`；
  `plugin compile` 只打印说明，不再重编译 `PluginScripts.rxdata`。
- 工作单只改 `items` 右边的值，键不动；回写按原文键精确匹配语言表。
- **资源 / 图片索引 `_INTL` 不翻**：例如
  `@sprites["memo"].bitmap = RPG::Cache.load_bitmap(@directory, _INTL("memo"))`
  里的 `"memo"` 是位图资源名，`plugin extract` / `script_intl` 会跳过，保持原文。
- **硬编码可见文本**（没被 `_INTL` 包起来的 `pbMessage("…")`、`.text = "…"`、
  命令列表等）不走本工作单，走 `rawtext` 流程（见 `assets/prompts/rawtext.md`：
  `rawtext extract/apply/check` 生成显示期映射脚本，不改内部索引）。

## 只翻什么

- `_INTL("...")`、`_ISPRINTF("...")` 里的自然语言（排除资源索引 / 路径）。
- 菜单项、按钮、提示、错误信息、对话框正文、成就 / 图鉴 / 图鉴插件 UI。
- 插件自带的说明文本（如果它在 `_INTL` 里）。

## 不翻什么

- 注释（`# ...`）—— 不提取、不翻译。
- 资源路径：`Graphics/...`、`Audio/...`、`Data/...`、`Fonts/...`。
- 资源 / 图片索引：`load_bitmap(..., _INTL("memo"))`、`AnimatedBitmap.new(_INTL("..."))`
  等加载位图 / 位图设置语句里的 `_INTL` 文本（工具自动跳过）。
- 键名、符号、JSON key、文件扩展名、`@sprites["..."]` 的下标。
- 纯格式串：`%s`、`{1}`、`\\n`、`<c2>...</c2>` 只有这些的串。
- 含 `#{...}` 插值的动态串（工具自动跳过）。
- 单个字母、纯数字、纯符号。

## 怎么翻

- 界面文案短：按钮 2–4 字，菜单 2–6 字，提示一句。
- 保留占位符：`{1}`、`{2}`、`%s`、`%d`、`\\n`、`\\c[n]`、`<b>` 等原样。
- 保留 Ruby 转义：`\\n` 不要写成真换行；`\\"` 保持转义。
- 术语照 `glossary`；插件名、作者名、版本号保留原文。
- 错误信息要能让玩家看懂，不要直译成「发生了一个错误」这种废话。

## 校检与交付前自检

- [ ] 插件 `_INTL` 的原文都已进 `SCRIPT_TEXTS.txt`（`plugin check` 缺失 0）。
- [ ] 所有译文非空且是中文；控制码数量、顺序一致；`%s` 数量与原文一致。
- [ ] 没有把资源路径 / 索引图片名 / 键名翻掉。
- [ ] 只跑了 `compile` 编译语言包；没有改插件 `.rb`、没有重编译 `PluginScripts.rxdata`。
- [ ] 硬编码可见文本已另行跑 `rawtext extract → 翻译 → rawtext apply`。
