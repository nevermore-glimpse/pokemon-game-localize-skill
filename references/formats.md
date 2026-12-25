# 文件格式速查

## 1. 提取出来的文本（`Text_*/**.txt`）

```
# To localize this text for a particular language, please
# translate every second line of this file.
[Map000]
原文第一句
原文第一句
原文第二句
原文第二句
```

- `[段名]` / `[Map000]` 是分段标志；
- 每条两行：第一行原文，第二行待替换；
- **只改第二行**；
- `\n` `\r` `\t` `[]` 在文本里会转义成 `<<n>>` 之类，原样保留。

编译时只挑 `*_translated.txt`；没有译文才回退源文件。

## 2. 翻译缓存（`翻译中间文件/*_cache.json`）

扁平字典：

```json
{
  "Stench": "恶臭",
  "The stench may cause the target to flinch.": "散发恶臭，有时会让对手畏缩。"
}
```

键 = 原文（`stringToKey` 归一化后），值 = 译文。空值 / 等于原文 = 没翻。

## 3. 手工翻译工作单（`Text_chinese_cache/*.json`）

### 句子 / 纯名字

```json
{
  "type": "sentence",
  "file": "E:/game/Text_chinese_game/PHONE_MESSAGES.txt",
  "cache": "E:/game/Text_chinese_game/翻译中间文件/PHONE_MESSAGES_cache.json",
  "translated": "E:/game/Text_chinese_game/PHONE_MESSAGES_translated.txt",
  "section": "PHONE_MESSAGES",
  "note": "只改 items 右边的译文……",
  "prompt": {"system": "...", "user_template": "...",
             "output_format": "...", "terms": {}},
  "items": {"Hello. This is \\TN.": ""}
}
```

### 术语（名字 + 描述配对）

```json
{
  "type": "term",
  "section": "ABILITY_NAMES",
  "pair": {
    "desc_file": ".../ABILITY_DESCRIPTIONS.txt",
    "desc_section": "ABILITY_DESCRIPTIONS",
    "name_section": "ABILITY_NAMES",
    "name_label": "特性名",
    "desc_label": "特性说明",
    "format": "Name:Description"
  },
  "known": {"Stench:The stench...": [null, null]},
  "items": {"Stench:The stench may cause the target to flinch.": ""}
}
```

回写时按第一个冒号拆：左 → 名字缓存/译文/术语表，右 → 描述缓存/译文。

### 硬编码可见文本（`type: rawtext`，`RAW_TEXTS.json`）

```json
{
  "type": "rawtext",
  "file": "",
  "section": "RAW_TEXTS",
  "note": "只改 items 右边的译文……",
  "items": {"Hello there!": "", "Good bye": ""},
  "meta": {"Hello there!": {"files": ["Data/Scripts/016_UI/001_Demo.rb"],
                            "lines": [12], "count": 1}}
}
```

- 键 = 源码字符串字面量求值后的**真实字符串**（未转义；换行 / 控制码算键的一部分）；
- `rawtext` 工作单不进 `manual_cache.writeback`，由 `rawtext apply` 生成映射脚本；
- 只有 `rawtext extract` 扫描到的 `pbMessage` / `.text =` / 命令列表等可见文案会进来。

## 4. 批次（`.pkmn_localize/batches/*.json`）

```json
{
  "batch_id": "EVENT_TEXTS_0001",
  "source_file": ".../Text_chinese_cache/EVENT_TEXTS.json",
  "context_file": ".../Text_chinese_game/EVENT_TEXTS.txt",
  "section": "EVENT_TEXTS",
  "instructions": "逐条翻译 items 的 src……",
  "glossary": {"Pokémon": "宝可梦"},
  "characters": [{"name": "Carlson", "speech_style": "...", "...": "..."}],
  "context": [{"src": "前一句原文", "dst": "前一句译文", "line": 5, "speaker": "Carlson"}],
  "items": [{"key": "原文", "src": "原文", "speaker": "Carlson", "line": 7, "dst": ""}]
}
```

- 只填 `items[].dst`；
- `key` 是回写定位键，一个字符都不能改；
- `line` 是它在源文本 `Text_*.txt` 里的行号（1 起）；
- `context` 直接从 `context_file` 指向的源文本读取（不是只看缓存工作单里剩下的条目），
  `dst` 取自已翻工作单 / 缓存 / 已合并批次；
- `RAW_TEXTS` / 插件批次的 `context_file` 为空、`context` 为空，`line` 来自工作单 `meta`。

## 5. 插件文本与硬编码文本

### 插件 `_INTL`（`Text_chinese_cache/SCRIPT_TEXTS.json`）

`.pkmn_localize/plugin/work/` 工作单已停用。插件不回填 `.rb`、不重编译
`PluginScripts.rxdata`：`plugin extract` 把插件里有、`SCRIPT_TEXTS.txt` 里缺的
`_INTL` 原文追加进 `SCRIPT_TEXTS.txt`，再生成 / 刷新
`Text_chinese_cache/SCRIPT_TEXTS.json`（`type: sentence`、`section: SCRIPT_TEXTS`），
走正常句子翻译 + `compile` 语言包。资源 / 图片索引 `_INTL`（如 `load_bitmap(..., _INTL("memo"))`）
不提取、不翻译，保持原文。

### 硬编码可见文本（`Text_chinese_cache/RAW_TEXTS.json`）

识别不写死函数名：语义名字（text/message/label/command/hud…）+ 变量传播
（传给显示调用或 `.text =` 的变量 `var.push([...])` / `var << [...]` / `var = [...]`）+
可配置规则 `<游戏>/.pkmn_localize/rawtext/rules.json`（`extra_calls` / `extra_vars` /
`extra_assign` / `ignore` / `include_candidates`，支持 `*`）。`rawtext discover` 产出
`reports/rawtext_discover.md` 与 `.pkmn_localize/rawtext/discover.json`（候选串、上下文排行、
规则模板）；`rawtext extract --include-candidates` 可把候选全部纳入工作单。

结构见 §3 的 `type: rawtext`。`rawtext apply` 读取已填译文生成
`RawTextTranslator`（`Data/Scripts/022_custom/997_RawTextTranslator.rb` 或
`Scripts.rxdata` 的 `RawTextTranslator` 条目）：只在 `pbDrawTextPositions`、
窗口 `text=`、命令列表、`drawTextEx`、伙伴名等显示路径上按 `TABLE[原文]` 替换，
不改内部索引。旧脚本写入前备份在 `<游戏>/temp*/backups/`。

## 6. 报告

| 文件 | 内容 |
| --- | --- |
| `term_pairs.md` | 术语工作单 ↔ PBS 对应关系 |
| `qa_text.md` | 行数错位、漏翻、控制码、标点 |
| `qa_terms.md` | 空译名、回显原文、残留英文、同词不同译 |
| `qa_consistency.md` | 术语前后不一致 |
| `qa_shift.md` | 文本错位嗅探 |
| `qa_plugin.md` | 插件未进 SCRIPT_TEXTS / 未翻与控制码 |
| `qa_rawtext.md` | 硬编码可见文本待翻 / 新增未入工作单 |
| `rawtext_discover.md` | 硬编码候选串、上下文排行与规则模板（`rawtext discover`） |
| `qa_full.md` | 总表 |

`checker` 原生报告在 `翻译中间文件/*_translated_report.txt`，是逐行给人看的版本。
