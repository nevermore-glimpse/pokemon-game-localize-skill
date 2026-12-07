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

## 4. 批次（`.pkmn_localize/batches/*.json`）

```json
{
  "batch_id": "EVENT_TEXTS_0001",
  "source_file": ".../Text_chinese_cache/EVENT_TEXTS.json",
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
- `line` 是它在 `Text_*.txt` 里的行号（1 起），用来核对位置、查上下文；
- 插件工作单的 `section` 是 `PLUGIN`，没有 `speaker` / `context`。

## 5. 插件工作单（`.pkmn_localize/plugin/work/*.json`）

```json
{
  "type": "plugin",
  "file": "E:/game/Plugins-p/xxx/001_UI.rb",
  "section": "PLUGIN",
  "items": {"Save": "", "Would you like to save?": ""},
  "meta": {"Save": {"lines": [12], "raw": ["Save"]}}
}
```

键 = Ruby `_INTL` 字符串原文（未转义）。回写只替换完全匹配的 `_INTL`。

## 6. 报告

| 文件 | 内容 |
| --- | --- |
| `term_pairs.md` | 术语工作单 ↔ PBS 对应关系 |
| `qa_text.md` | 行数错位、漏翻、控制码、标点 |
| `qa_terms.md` | 空译名、回显原文、残留英文、同词不同译 |
| `qa_consistency.md` | 术语前后不一致 |
| `qa_shift.md` | 文本错位嗅探 |
| `qa_plugin.md` | 插件未翻与控制码 |
| `qa_full.md` | 总表 |

`checker` 原生报告在 `翻译中间文件/*_translated_report.txt`，是逐行给人看的版本。
