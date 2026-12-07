# 角色卡填写指南

模板：`assets/characters/character_card_template.json`
生成：`pkmn.py chars init` → `.pkmn_localize/chars/characters.json`
校验：`pkmn.py chars validate`

## 最低可用的卡（minor）

```json
{
  "name": "Villager",
  "importance": "minor",
  "oneLiner": "镇上卖水果的普通大叔。",
  "persona": {"speech_style": "短句，口语，用「你」不用「您」。"},
  "translation_rules": {
    "name_policy": "Villager 译「村民」；原文有名字才音译。",
    "tone": "日常口语"
  }
}
```

## 主要角色（major / supporting）必须有的字段

| 字段 | 要求 | 反例 |
| --- | --- | --- |
| `oneLiner` | 一句话抓住这个人 | 「一个角色」 |
| `persona.personality` | 3–5 个能从台词里找到证据的词 | 「善良」「勇敢」 |
| `persona.speech_style` | 句长、口癖、称呼、敬语、句尾 | 「说话温柔」 |
| `persona.background` | 只写影响翻译的设定 | 三千字人物小传 |
| `persona.evidence` | 2–8 条**原文逐字引用** | 中文译文 |
| `translation_rules.name_policy` | 官方译名 / 音译 / 意译，说明理由 | 「音译」 |
| `translation_rules.honorific` | 对谁用您/你/称呼 | 空对象 |
| `translation_rules.tone` | 整体语气 | 「正常」 |
| `translation_rules.forbidden` | 这个角色绝不能出现的词 | 空数组 |

## speech_style 写法

不要写抽象形容词，写可执行的规则：

```
「句尾常带『啦』『呗』，对长辈用『您』，对同龄用『你』；
 生气时会重复对方的名字；一次说话不超过两句。」
```

```
「书面语，爱用成语，但经常用错；对谁都称『阁下』；
 紧张时会结巴，重复第一个字。」
```

```
「短句，命令式，不说『请』；叫主角『小鬼』；
 从不说完整的道歉句。」
```

## evidence 怎么选

- 选**最能体现口吻**的 2–8 句，不是剧情关键句。
- 原文逐字复制，不要翻译、不要改写、不要加引号。
- 同一角色在不同情绪下的台词各选一条（平常 / 生气 / 难过）。

## name_policy 怎么写

```
「Carlson 官方简中译『卡尔森』；昵称 Carl 保留原文，不译『卡尔』。」
```

```
「本作原创角色，按德语发音音译：Fiona→菲奥娜，
  Bürgermeister 是职称，译『镇长』，不作人名。」
```

## 常见错误

- 把 `\tg[Owen]` 里的 `Owen` 当人名译掉 —— 那是资源名。
- 所有角色都写成「温柔、礼貌、句尾带呢」—— 这是 AI 味的主要来源。
- evidence 放中文 —— 校验会报错。
- `aliases` 里放译名 —— aliases 放原文里的其他称谓（昵称、称号、缩写）。
- 给 minor 角色写长卡 —— 浪费时间，先保证 major / supporting。
