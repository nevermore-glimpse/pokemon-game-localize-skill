# 硬编码文本翻译规程（RAW_TEXTS → 显示期映射脚本）

> **硬性约束（不可变通）**：本文件的译文只能由当前 agent 模型自己逐条写出。
> 禁止调用任何机翻接口 / 翻译 API / 翻译库（含仓库内 `lib/translator.py`、
> `lib/providers.py` 与任何本地或云端模型端点），也不许转交给子 agent 代翻。
> 单轮 800–1000 条，超出必须先分轮次；每轮落盘后再继续。

## 这是什么

脚本 / 插件里**没有被 `_INTL("…")` / `_ISPRINTF("…")` 包起来、却会直接显示给玩家**
的字符串（硬编码可见文本），例如：

- `pbMessage("Hello there!")`、`@battle.pbDisplay("But it failed!")`
- `pbConfirmMessageSerious("Delete this item?")`
- `@sprites["msg"].text = "Good bye"`
- `commands = ["Save", "Cancel"]`、`Window_CommandPokemon.new(["Yes", "No"])`
- `pbDrawTextPositions(bitmap, [["Welcome!", x, y]])`

这些文本不能用语言包翻（语言包只认 `_INTL` 的原文键），也不能改内部索引
（很多字符串同时是音频/动画键、事件脚本参数或存档数据）。做法是生成一份
**只在显示时生效**的「原文 → 中文」映射脚本 `RawTextTranslator`：

- 工作单：`<游戏>/Text_chinese_cache/RAW_TEXTS.json`
  （`type: rawtext`、`section: RAW_TEXTS`，`items` 键 = 原文，值 = 中文；
   `meta` 记录出现文件与行号）；
- 生成物：`Data/Scripts/022_custom/997_RawTextTranslator.rb`
  （或 `Scripts.rxdata` 里名为 `RawTextTranslator` 的条目）；
- 生效方式：仅在文本绘制 / 窗口 `text=` / `text=` 赋值 / 命令列表 / 伙伴名等
  显示路径上查表替换；查不到就原样返回，**不改任何游戏内部索引、变量与存档**。

## 只翻什么

- 玩家能在界面 / 对话框 / 菜单 / 提示里看到的硬编码文案。
- 按钮、菜单项、确认框、错误提示、系统消息、简短标题。

## 不翻什么

- `_INTL(...)` / `_ISPRINTF(...)` 里的文本 —— 那是 `SCRIPT_TEXTS.txt` 语言包流程。
- 资源路径：`Graphics/...`、`Audio/...`、`Data/...`、`Fonts/...`、`PBS/...`。
- 资源 / 图片索引（如 `load_bitmap(@dir, _INTL("memo"))` 里的 `"memo"`），
  以及 `@sprites["…"]` 的下标键名。
- 纯控制码 / 纯格式串（如 `"\\w[]\\wm\\c[8]"`、`"%s"`、`"<ac>"`）。
- 含 `#{...}` 插值或拼接 / `%` 格式化后的动态文本（原文与最终显示不一致，
  映射表命中不了；工具会自动跳过）。
- 已有中文的字符串。
- 若工作单里仍混入明显不是玩家可见文本的条目（音频 / 动画键、内部 ID），
  留空即可（`apply` 会跳过），并在台账注明。

## 怎么翻

- 界面短句：按钮 2–4 字，菜单 2–6 字；错误 / 提示一句说清，别写成书面长句。
- **控制码原样保留**：`\n`、`\c[n]`、`\v[n]`、`\pn`、`\w[...]`、`\ts[]`、
  `\me[...]`、`\se[...]`、`\1` 等的数量、顺序、位置与原文一致。
- 占位符 / 标签原样保留：`{1}`、`{2}`、`%s`、`%d`、`<ac>`、`<icon=...>` 等。
- 键是「源码字面量求值后的真实字符串」：换行、控制符、开头/结尾空白都算键的一部分，
  **键一个字符都不能改**；只改右边的译文。
- 术语照 `glossary`；人名 / 地名 / 招式名按术语表与角色卡。
- 专名必须译成中文；插件名、作者名、版本号保留原文。
- 同一原文在多个脚本里出现时工作单只有一条，译文全局一致。

## 流程

```bash
python pkmn.py rawtext extract          # 扫描脚本/插件 → RAW_TEXTS.json 工作单
python pkmn.py batch status             # 看待翻量与建议轮次
python pkmn.py batch split --size 40    # 生成批次（instructions 已含 RAW_TEXTS 规则）
#   agent 逐条填 items[].dst，单轮 800–1000 条
python pkmn.py batch merge
python pkmn.py rawtext apply            # 生成映射脚本并安装（旧文件先备份到 temp/backups/）
python pkmn.py rawtext check            # 待翻 / 新增未入工作单 → reports/qa_rawtext.md
```

也可以直接编辑 `Text_chinese_cache/RAW_TEXTS.json` 的 `items` 右值，再 `rawtext apply`；
`apply` 会自动并入尚未 `batch merge` 的 RAW_TEXTS 批次译文。

## 回写与生效注意

- `rawtext apply` **不会**回填任何插件 `.rb`，也不会重编译 `PluginScripts.rxdata`；
  它只写映射脚本（新脚本 / 覆盖旧脚本前先 `TS.backup_copy` 到 `<temp>/backups/`）。
- 映射脚本只在当前语言是中文时启用（`$PokemonSystem.language` 对应
  `Settings::LANGUAGES` 里的中文条目）；切回其他语言自动失效。
- 兼容外部覆盖文件：`Text_chinese_game/RawTextTranslator_Extra.txt`（`原文=译文` 每行一条）。
- 排查：若某条译文没显示，先确认 `rawtext check` 已 0 待翻、`rawtext apply` 已安装到正确
  脚本位置；动态拼接 / 格式化 / 插值字符串本来就不在映射表里。

## 交付前自检

- [ ] 所有 `items` 非空（或注明故意留空的非可见条目）。
- [ ] 键未改，控制码与占位符数量 / 顺序一致。
- [ ] 译文是界面口吻，不是翻译腔；专名已中文。
- [ ] `rawtext apply` 成功且 `rawtext check` 无待翻、无新增漏项。
- [ ] 未回填插件源码、未重编译 `PluginScripts.rxdata`；索引图片 `_INTL` 保持原文。
