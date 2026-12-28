---
name: pokemon-game-localize
display_name: 宝可梦同人游戏汉化｜提取·术语·剧情·插件·校检·语言包
display_name_en: Pokémon Fan Game Localization
description: 把 Pokémon Essentials 同人游戏汉化成简体中文的完整流水线：提取本地化文本与 PBS、建术语缓存并对照 PBS 校验、按角色卡翻译剧情、翻译插件 _INTL 文案（不走插件源码回填，统一进 SCRIPT_TEXTS 语言包）、为脚本/插件硬编码可见文本生成显示期中文映射脚本、全量校检、编译语言包、按引擎版本/函数指纹植入中文文本处理插件与字体。用户给出游戏目录（或把游戏目录作为工作空间）并说汉化、翻译、术语、剧情文本、EVENT_TEXTS、插件汉化、语言包时使用。硬性约束：全部译文由当前 agent 模型自己产出，禁止调用任何机翻接口/翻译 API/翻译库；单轮译 800–1000 条，超出分轮次；专名（人名/书名/公司名/音乐名/地名）必须译，正文尽量零外文，`\tg[]`/`\xn[]` 括号内人名要译。
description_zh: 宝可梦 Essentials 同人游戏汉化九步流水线，自带术语库、插件本体、字体、风格修复规程与提示词；译文必须由 agent 模型自己写（禁止机翻接口），每轮 800–1000 条；专名必译；需要本机 Python 3.9+。
agent_created: true
allowed-tools: Read, Write, Edit, Glob, Grep, Bash
version: 3.2.0
---

# 宝可梦同人游戏汉化

这不是「把 txt 丢给模型翻一遍」。是一条可断点续跑的流水线：

**提取 → PBS → 术语 → 剧情/句子 → 插件 → 校检 → 编译 → 装插件字体**

每一步都落盘，随时可以停、可以重跑；缓存命中就不会重复翻。

## 先看这六条红线

1. **翻译必须由你自己做。** 工作单里每个 `dst` 都由**当前这个 agent 模型**在对话里逐条写出。
   禁止调用任何机翻接口、翻译 API、翻译库，也禁止把翻译丢给别的模型/子 agent 代跑。
   细则见下一节，这是本技能最硬的一条，破例即视为任务失败。
2. **一轮 800–1000 条。** 待翻条目超过 1000 条就必须分多轮（多次对话/多次回复）翻译，
   每轮 800–1000 条；不足 800 条一轮做完。一轮结束先落盘再开下一轮。
3. **键不能改。** 工作单的 `key` / `src` 是回写定位用的，改一个字符就错位。
4. **控制码不能丢，名字标签要翻。** `\n` `\c[n]` `\PN` `\w[...]` `\ml[...]` `{1}` `#{…}`
   的数量、顺序、位置必须与原文一致。
   但 `\tg[Owen]` / `\xn[Owen]` **括号里的人名要译**——`\tg[欧文]` / `\xn[欧文]`，标签本体
   `\tg` `\xn` 与方括号不动。行首 `Owen: 台词` 的人名前缀同样要译，冒号不动。
   `\ml[Lilith]\xn[Lilith]` 里 `\ml[]` 是资源名不翻、`\xn[]` 是显示名要翻。
   例外：游戏/插件按 `\tg[tag]` 查立绘导致头像丢失时，该处名字标签保留原文，并在台账注明。
5. **语言纯度：专名必须译。** 人名、书名、公司名、音乐名、地名、组织名一律译成中文，
   整句译文里不许留成块外文。只有控制码、资源路径、术语表明确保留的条目例外。
6. **术语先定，再翻句子。** 先翻术语并写进术语表，句子翻译才会自动带上正确译名；
   反过来做，后面要全量返工。
7. **临时文件与备份只进 temp。** 所有 `.tmp` 中转与旧文件备份（脚本 / rxdata / `.dat` 留底 /
   覆盖前备份）一律放临时目录的 `temp*/backups/`，不在游戏 `Data/`、`Plugins/`、`Text_*`
   旁边留 `.bak` / `.orig` / `.tmp`。
8. **插件不回填、索引图片不翻、硬编码走显示期映射。** 插件 `_INTL` 不再回填 `.rb`、不重编译
   `PluginScripts.rxdata`，缺失文案补进 `SCRIPT_TEXTS.txt` 后走语言包；资源 / 图片索引类
   `_INTL`（如 `load_bitmap(@directory, _INTL("memo"))`）保持原文；脚本 / 插件硬编码可见文本用
   `rawtext` 发现并生成 `RawTextTranslator` 映射脚本，只在显示时替换，不改内部索引；
   识别按语义 / 变量传播 / 索引赋值数据表（`text[i] = [...]`）/ 规则文件（`extra_vars` 可把
   `tv_data` 这类数据表变量纳入），不写死函数名（先用 `rawtext discover` 看候选与上下文）；
   拼接句（`+` / `<<` / `#{}`）生成「合成句模板→译文」映射（模板里的 `*` 是动态占位，
   译文必须保留相同数量的 `*`），整串 / 模板都不命中时用「片段兜底」逐个替换。

## 翻译执行方式（强制，不得变通）

### 一、唯一的翻译通道：你自己

- 允许：读批次 JSON → 在回复里直接产出译文 → 用 Edit/Write 把译文填回 `dst`（或写合并脚本**只**做 JSON 搬运）。
- 允许：工具自带的术语替换、占位符保护、控制码校验（这些不改写语义）。
- **禁止**任何形式的机翻，包括但不限于：
  - 仓库内 `lib/translator.py`、`lib/providers.py`、`lib/cat_prompts.py` 里的 LLM 翻译链路
    （Ollama / llama.cpp / LM Studio / 任意 OpenAI 兼容端点）——这些是旧 GUI 的遗留实现，
    **agent 侧一次都不许调用**，也不许自己写脚本复用它。
  - 云翻译 / 通用翻译 API：Google、DeepL、百度、腾讯、阿里、有道、彩云、火山、Azure、
    LibreTranslate 之类，不管是 HTTP、SDK 还是命令行。
  - Python 机翻库：`googletrans`、`translators`、`deep-translator`、`translate`、
    `baidu-trans`、`pydeepl` 等。
  - 浏览器/网页翻译、翻译插件、翻译网站复制粘贴。
  - 起一个本地小模型（哪怕装了 Ollama）当翻译工，或把任务丢给子 agent / 别的会话去翻。
  - 用正则/字典把整句批量"生成"译文（术语替换表、固定界面词对照除外）。
- 自检：如果某一步出现"调接口拿译文""等模型返回""请求超时重试"，立刻停下——你已经违规了。
- 唯一例外：用户明确书面要求用某个具体服务，并愿意承担质量后果。此时也要在报告里写明。

### 二、分轮次协议

**轮次 = 一次完整的翻译产出（一段对话回复内落完）**，不是单批。

- 单轮上限 **1000 条**，正常 **800–1000 条**；不足 800 条就一轮做完；超过 1000 条必须拆。
- `--size 40` 是**单批粒度**（决定上下文/术语注入的范围），不是一轮的量：
  一轮 = 约 20–25 个批次文件。
- 开工先看总量：
  ```bash
  python pkmn.py batch status    # 末尾会给出待翻总数与建议轮次
  ```
- 每轮固定动作，顺序不许跳：
  1. `batch split --size 40`（只为 `dst` 为空的条目建批）
  2. 读本轮要翻的那 20–25 个批次 → 逐条写 `dst`
  3. `batch merge` → `terms writeback` / `sentences writeback`
  4. 核对：本轮条目数 == 已填 `dst` 数；差额必须当场列出并补齐
  5. 打印台账：轮次号 / 批次 ID 范围 / 本轮条数 / 累计完成 / 剩余待翻
  6. 还有剩余 → 开下一轮；不要在一轮里硬塞，也不要提前宣布"翻完了"
- **一轮内不许偷工**：不许抽样、不许"同上"、不许留空、不许把多条并成一条。
  宁可多分两轮，也不许压缩质量。
- 单轮输出如果会被截断（回复太长、批次读不全），就按 800 条切，别赌。 

## 工作区规则（硬性）

- **所有临时文件放 `<工作目录>/temp/`**。需要临时目录时先跑：
  ```bash
  python pkmn.py temp
  ```
  它会创建并打印路径。
- 如果 `temp` 已存在（不是本技能建的），本次用 **`temp1`**；`temp1` 也被占用就用 `temp2`，依次往后。
  **不物理改名、不覆盖、不删除已有目录**——避免误伤用户自己的 `temp`。
- 缓存、批次、报告、术语表、`rgssad_backup` 是持久状态，不是临时文件，仍放
  `.pkmn_localize/` / `Text_chinese_cache/`，不要丢进 `temp/`。
- **所有备份文件**（旧脚本、`Scripts.rxdata` / `PluginScripts.rxdata` / `.dat` / `MapInfos`
  等覆盖前备份、PBS 编译前 `.orig` 留底）统一写到 `<临时目录>/backups/` 下；`.tmp` 原子写
  中转在 `<临时目录>/staging/`。游戏目录里不再散落 `.bak` / `.orig` / `.tmp`。
- 解包加密资源时，解包中转目录也走 `temp/rgssad/`，合并完自动删；`--keep` 才保留。

## 环境

需要本机有 **Python 3.9+**，并安装四个依赖：

```bash
cd "<技能目录>"
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

Windows 用户可以直接双击 `install_env.bat`；Linux/macOS 用 `bash install_env.sh`。
两个脚本都是**先清华、失败自动回官方 PyPI**，不用手动换源。

直接运行根目录的 `pkmn.py`；它会先检查 Python 版本与依赖，缺什么会打印安装命令。
如果放了可选的便携环境 `runtime/python/`，启动器会优先用它。

```bash
# 本技能目录 = SKILL.md 所在目录
python "<技能目录>/pkmn.py" doctor
```

`doctor` 会打印：Python、依赖、游戏目录、引擎版本、插件变体、文本方案、PBS 版本族、字体、语言。
**先跑它**，任何一项报红先修环境，不要硬着头皮往下做。

如果当前工作空间不是游戏根目录，所有命令都加 `--game "<游戏目录>"`。
游戏根目录的判据：里面有 `Data/`，通常还有 `Game.exe` / `Game.ini`。

---

# 九步流水线

## 第 0 步：认游戏 + 解开加密资源

```bash
python pkmn.py doctor
python pkmn.py detect
python pkmn.py status
```

`doctor` 会检查游戏根目录有没有 `.rgssad` / `.rgss2a` / `.rgss3a`。
如果检测到、并且 `Graphics` 或 `Data` 缺失，会**自动调用修改版
RPGMakerDecrypter GUI** 解包到临时目录，再只把游戏目录里缺的文件补进去；
已有文件默认不覆盖（避免把改过的 `Data` / `Scripts` 打回旧版本）。

单独跑 / 强制重解：

```bash
python pkmn.py resources
python pkmn.py resources --force                 # 资源已存在也重解
python pkmn.py resources --overwrite             # 覆盖同名文件（会先备份）
python pkmn.py resources --output D:\extracted   # 只解到指定目录，不合并
python pkmn.py resources --python-only           # 不用 GUI，内置解包器
python pkmn.py resources --tool "D:\工具\RPGMakerDecrypter-GUI.exe"
```

工具路径查找顺序：`--tool` → 环境变量 `PKMN_RPGDECRYPT_EXE` →
`E:\RPGMakerDecrypter-master\RPGMakerDecrypter-GUI.exe` →
`<技能>/tools/RPGMakerDecrypter-GUI.exe`。

没有 Windows / 没有 GUI 时，对 XP 的 `.rgssad` 自动退回**内置纯 Python
解包器**（v1），Linux / Android Termux 也能跑；`.rgss2a` / `.rgss3a`
仍需要 GUI 工具。

确认：

- `essentials.version` / `variant`：v16 / 17.2 / 18.1 / 19.1 / 20.1 / 21.1 / 22 / legacy。
  读不出版本号时看 `detected_by: fingerprint` 与 `matched`——这是函数指纹认出来的世代。
- `text_scheme`：`legacy`（单份 `messages.dat`）或 `split`（v21 起 core/game 两份）。
- `pbs.family`：PBS 提取用哪套解析器。
- `rgssad` / `missing_resources`：加密归档与还缺哪些资源目录。
- `source_lang`：自动识别的源语言。识别错了就加 `--src-lang 德文`（或英文/法文/西班牙文/意大利文/葡萄牙文/日文）。

## 第 1 步：提取本地化文本

```bash
python pkmn.py extract
```

- 旧版 → `Text_chinese/`（每个分段一个 txt）
- 新版 → `Text_chinese_core/` + `Text_chinese_game/`
- 另出 `MapInfos.txt`（地图名，编译时写回 `MapInfos.rxdata`）

格式：`[段名]` + 每条两行（原文 / 译文）。**只改第二条**。

## 第 2 步：提取 PBS 到游戏目录

```bash
python pkmn.py pbs
```

把 `Data/*.dat` 里的宝可梦 / 形态 / 道具 / 招式 / 特性 / 训练家 / 遭遇 / 地图等
还原成 `PBS/*.txt`。第 3 步校验术语与描述的对应关系，就靠这份 PBS。

> 游戏本来就有 `PBS/` 的，也会重新导出覆盖；原文件由工具备份。
> v16–v18 走 legacy 解析器，v19+ 走新版解析器。

## 第 3 步：提取术语缓存 + 句子缓存

### 3.1 术语缓存

```bash
python pkmn.py terms extract
python pkmn.py terms verify
```

输出到 `<游戏>/Text_chinese_cache/*.json`，每个名字文件一份。键的格式：

- 配对类（特性/道具/招式/宝可梦/形态）：`名字:描述`（宝可梦是 `名字:图鉴`）
- 纯名字类（训练家/地图/地区/缎带…）：`名字`

**`terms extract` 会自动做一次 PBS 校验**：逐个键比对 PBS 里的 `Name ↔ Description`。
`terms verify` 可随时复跑，报告在 `.pkmn_localize/reports/term_pairs.md`。

出现「描述与 PBS 不一致」说明 PBS 重新导出过或文件不是同一版：

```bash
python pkmn.py terms fix --dry-run   # 先看要改哪些
python pkmn.py terms fix             # 按 PBS 纠正右侧，保留已填译文
```

### 3.2 句子缓存（可先只建，翻完术语后再刷新）

```bash
python pkmn.py sentences extract
# 或只处理某些分段
python pkmn.py sentences extract --only EVENT_TEXTS SCRIPT_TEXTS
```

名字类与四类描述文件由术语流程管，这里会自动跳过，避免同一批词翻两遍。

## 第 4 步：翻译术语 → 回写 → 检查 → 记入术语表

### 4.1 切批

```bash
python pkmn.py batch status            # 先看总量，定轮次
python pkmn.py batch split --size 40
```

批次在 `.pkmn_localize/batches/`。`--size 40` 只决定单批大小，
**一轮翻 20–25 批（约 800–1000 条）**，超出就分轮次，见「翻译执行方式」。

每批自带：

- `glossary`：本批命中的术语（原文 → 译名）
- `characters`：剧情批次的角色卡摘要
- `context`：前文原文 ⇒ 译文
- `items`：`key` / `src` / `speaker` / 空 `dst`

### 4.2 翻

读批次 JSON，只填 `dst`。术语格式必须是 `名字译文:描述译文`，保留冒号。
规则见 `assets/prompts/terms.md`。**译文由你自己写，不许走机翻接口**；
一轮 800–1000 条，超出分轮。要点：

- 官方已有简中译名一律照用（`glossary` 里通常已经有）。
- 改版内容按官方命名习惯造词：招式 2–5 字、特性 2–4 字、道具具体名词、宝可梦音意结合。
- 同词不同类按 `section` 区分：招式 `Psychic`=精神强念，属性 `Psychic`=超能力。
- 描述用官方说明文风格，不补充设定，不漏条件与数值。

### 4.3 合并 → 回写

```bash
python pkmn.py batch merge
python pkmn.py terms writeback
```

回写会同时写三处：

1. 该文件的翻译缓存 `*_cache.json`
2. 译文文件 `*_translated.txt`
3. 术语表 `.pkmn_localize/term_dict.py` 的 AUTO 块（只收名字侧，描述不进术语表）

### 4.4 检查并修正

```bash
python pkmn.py terms report
```

报告在 `.pkmn_localize/reports/qa_terms.md`，四类问题：

- `译名为空`：模型/你没填
- `未翻（回显原文）`：值等于键
- `译文残留英文`：中文里还有整词英文
- `同词不同译`：同一原文在一个类别里出现两种译名

修正方式：直接改工作单 JSON 的值 → `terms writeback` → 再 `terms report`，
直到只剩「已编辑」或 0 问题。**术语表干净了再进第 5 步。**

> 术语表是每个游戏独立的：`<游戏>/.pkmn_localize/term_dict.py`。
> A 游戏的术语不会污染 B 游戏；内置 `pokemon_terms/` 的八语言官方词库仍然全局可用。

## 第 5 步：翻译句子缓存（剧情文本重点）

### 5.1 先建角色卡（只对 `EVENT_TEXTS`）

```bash
python pkmn.py chars scan
python pkmn.py chars init
```

`chars scan` 从 `EVENT_TEXTS.txt` 里抽说话人（`Name: 台词`、`【Name】`、`\xn[Name]` 等），
统计台词数并留原文样例。`chars init` 按
`assets/characters/character_card_template.json` 生成
`.pkmn_localize/chars/characters.json` 骨架。

**然后由 agent 按模板补全角色卡**（这一步不能省）：

- `importance`：`major`（主角/劲敌/博士/反派）、`supporting`（常驻 NPC）、`minor`（路人）。
  `chars scan` 已按台词数排好，先补 major 与 supporting；minor 可以只写 name_policy 与 tone。
- `persona.personality`：3–5 个性格词，必须能从原文台词里找到依据。
- `persona.speech_style`：句长、口癖、称呼、敬语层级、句尾习惯。写具体，不要「温柔善良」。
- `persona.evidence`：**原文台词逐字引用**，不要放中文。至少 2 条。
- `translation_rules.name_policy`：人名怎么译（官方译名优先；没有就音译/意译并说明）。
- `translation_rules.honorific`：德 `Sie/du`、法 `vous/tu`、日 `さん/ちゃん` 等 → 您/你/称呼。
- `translation_rules.forbidden`：这个角色绝不能出现的词（网络梗、书面腔、OOC 用词）。
- `translation_rules.tone`：整体语气（口语/古风/粗鲁/客服腔…）。

填完校验：

```bash
python pkmn.py chars validate
```

报告里每个「为空」都要补；`evidence` 里出现中文会被判错——证据必须是原文。

### 5.2 提句子 + 切批

```bash
python pkmn.py sentences extract --only EVENT_TEXTS
python pkmn.py batch split --size 40
```

剧情批次的 `characters` 会自动带上本批说话人的角色卡摘要；
`context` **直接读源文本文件**（批次里的 `context_file`，如 `EVENT_TEXTS.txt`）当前批次
之前的前 6 条（原文 ⇒ 已有译文），不是只看句子缓存工作单里剩下的条目；已翻过的上下文
译文取自已填工作单 / 缓存 / 未合并批次。填缓存前先打开 `file` / `context_file` 对上下文。

### 5.3 翻剧情

规则见 `assets/prompts/event_texts.md`。译文自己写，**不许调机翻接口**；
按 800–1000 条一轮推进，每轮落盘后再接下一轮。核心：

1. 看 `speaker` → 调角色卡 → 确定口吻、称呼、句长。
2. 看 `context` → 接指代、话轮、情绪。
3. 先理解这场戏在干什么，再用中文口语重写，不保留原文语序。
4. 每句都对应 `EVENT_TEXTS.txt` 里的固定位置；`key` 就是位置，`line` 是行号，
   不要合并/拆分条目。
5. 不要翻译腔，不要 AI 味：不堆四字成语、不每句都礼貌、不给所有角色同一种腔调。
6. 控制码与说话人标签原样保留——但 `\tg[...]` / `\xn[...]` 括号里的名字要译。

风格规则不让 agent 自由发挥，全部在 `assets/prompts/style.md`：裁决顺序、六条改写原则、
永不改清单（误改重灾区）、翻译腔可扫标记、六条检查点、以及「看着像病灶其实不许改」的对照。
翻完一条读着不顺，先查那张表，再决定动不动。

非剧情句子（道具说明、图鉴、界面、电话）按 `assets/prompts/sentences.md`：
说明文用官方书面语，界面文案要短，数字与条件不能错。

### 5.4 合并 → 回写 → 检查

```bash
python pkmn.py batch merge
python pkmn.py sentences writeback
python pkmn.py qa text
```

`qa text` 会逐文件查：行数错位、疑似未翻、控制码/标签/占位符不匹配、标点结构。
报告在 `.pkmn_localize/reports/qa_text.md`。

- **行数错位**最优先修：说明译文混入真实换行，整份文件的行号都错位了。
  删掉该 `*_translated.txt` 重新 `sentences writeback`。
- 控制码问题逐条对照原文补回，不要删原文的控制码。
- 疑似未翻译：重译该条；专有名词可保留，但整句必须是中文。

## 第 6 步：插件 `_INTL`（不回填）→ 硬编码可见文本映射脚本

### 6.1 插件 `_INTL`：只补 `SCRIPT_TEXTS.txt`，不改插件源码

```bash
python pkmn.py plugin extract     # 有容器会先解包到 Plugins-p/
```

扫 `Plugins-p/` 与游戏自带 `Plugins/` 下所有 `.rb` 的可译 `_INTL("…")` /
`_ISPRINTF("…")` 文案（注释、资源路径、纯占位符、`#{…}` 插值自动跳过）。
**资源 / 图片索引类 `_INTL` 保持原文不翻译**，例如
`@sprites["memo"].bitmap = RPG::Cache.load_bitmap(@directory, _INTL("memo"))`
里的 `"memo"` 不是界面文案。

插件源码缺少的原文会**自动补进 `Text_chinese_game/SCRIPT_TEXTS.txt`**（或对应文本目录），
并刷新 `Text_chinese_cache/SCRIPT_TEXTS.json` 缓存工作单；**不回填插件 `.rb`，也不重编译
`PluginScripts.rxdata`**。

```bash
python pkmn.py batch status
python pkmn.py batch split --size 40      # RAW/插件工作单都会生成批次
#   agent 逐条填 items[].dst；插件文案同样自己翻（禁止机翻接口），800–1000 条一轮
python pkmn.py batch merge
python pkmn.py plugin apply               # 刷新 SCRIPT_TEXTS 缓存 + sentences writeback
python pkmn.py compile                    # 编译语言包，插件文案随语言包生效
python pkmn.py plugin check               # 缺失 / 未翻 / 控制码校检 → qa_plugin.md
```

- `plugin compile` 只打印说明（不再编译 `PluginScripts.rxdata`）；请看 `python pkmn.py compile`。
- 翻译规则见 `assets/prompts/plugin.md`。

### 6.2 脚本 / 插件硬编码可见文本：发现 → 显示期映射脚本

没被 `_INTL` 包起来、却会显示给玩家的硬编码文本（`pbMessage("…")`、
`pbConfirmMessageSerious("…")`、`.text = "…"`、`commands = ["…"]`、
`Window_CommandPokemon.new(["…"])`，以及各游戏自定义的
`textpos.push(["Easy Mode", x, y, :center, ...])` 等）用 `rawtext` 流程。
**识别不写死函数名**，按语义 + 数据流 + 可配置规则找：

- **语义识别**：方法名 / 变量名 / 赋值目标含 `text`、`message`、`label`、`caption`、
  `title`、`hint`、`prompt`、`notice`、`hud`、`banner`、`command`、`menu`、
  `option`、`choice`、`button` 等 UI 词（如 `showHudBanner("…")`、`label = "…"`）；
- **变量传播**：传给显示调用或 `.text =` 的变量（如 `textpos`、`commands`），
  它的 `var = [...]`、`var << [...]`、`var.push([...])`、`var.concat(...)` 都算文案；
- **索引赋值数据表**：`text = {}` 后的 `text[i] = ["第一行", "第二行"]`，以及
  `tv_data[i] = [["文本行1", "文本行2"], bitmap, true]` 这类按表存放的整屏台词；
  变量名不一定是 UI 词时，用 `rules.json` 的 `extra_vars` 点名（如 `["tv_data"]`）；
- **数组元素**：`textpos.push(["Easy Mode", x, y, :center, ...])` 这类文本位置元组；
- **拼接句**：文本上下文里的 `+` / `<<` / `#{}` 插值链会合成「模板/合成句」：
  字面量保留、变量与插值（含 `_INTL("{1}")` 这类占位）替换成 `*`，写进工作单
  （如 `That Trainer’s name is *.`、`* hides and waits...`）；同时链里的字面量
  片段也各自入工作单。模板译文必须保留**相同数量、相同顺序**的 `*`；
  纯静态字面量拼接则直接合成完整句（无 `*`）；
- **规则文件** `<游戏>/.pkmn_localize/rawtext/rules.json`：
  `extra_calls`（额外显示调用）、`extra_vars`（额外文案容器变量）、
  `extra_assign`（额外赋值目标）、`ignore`（永不提取）、`include_candidates`；
  值支持 `*` 通配，改完重跑 `rawtext extract`（已有译文保留）。

```bash
python pkmn.py rawtext discover           # 先看：已识别 + 未命中上下文的候选项/上下文排行/规则模板
#   按报告把该游戏真正的显示入口 / 变量写进 rules.json，或直接确认全部候选
python pkmn.py rawtext extract            # → Text_chinese_cache/RAW_TEXTS.json
python pkmn.py rawtext extract --include-candidates   # 把未命中上下文的候选也全部纳入
python pkmn.py batch status
python pkmn.py batch split --size 40      # RAW_TEXTS 批次
#   agent 逐条填 items[].dst（键 = 原文，值 = 中文；800–1000 条一轮）
python pkmn.py batch merge
python pkmn.py rawtext apply              # 生成并安装 RawTextTranslator 映射脚本
python pkmn.py rawtext check              # 待翻 / 新增未入工作单 → qa_rawtext.md
```

- `rawtext discover` 写 `reports/rawtext_discover.md` 与
  `.pkmn_localize/rawtext/discover.json`：列出候选原文、位置、语句、按上下文
  （`call:xxx` / `push:var` / `assign:var` 等）排序并给出规则 JSON 模板。
- 译文规则见 `assets/prompts/rawtext.md`：控制码 / 占位符原样保留，界面短句，键不动。
- `rawtext apply` 生成 `Data/Scripts/022_custom/997_RawTextTranslator.rb`（或
  `Scripts.rxdata` 的 `RawTextTranslator` 条目），只在 `pbDrawTextPositions`、窗口 `text=`、
  命令列表、`drawTextEx`、伙伴名等**显示路径**上替换成中文；
  **不改变任何内部索引 / 变量 / 存档**，只有当前语言是中文时启用。
  替换优先级：`TABLE`（整串精确）→ `TEMPLATES`（合成句正则，`*` 对应捕获组，
  开头 `*` 的捕获限短标签）→ `FRAGMENTS`（片段兜底，按片段长度降序做带词边界的
  替换；长句由多个片段拼成时靠它部分/整体汉化）。
- 旧脚本 / rxdata 写入前备份到 `<temp>/backups/`；支持外部覆盖
  `Text_chinese_game/RawTextTranslator_Extra.txt`（`原文=译文` 每行一条）。
- 改译文后重新 `rawtext apply` 即可；新增硬编码文本重跑 `rawtext extract`（已有译文保留）。

## 第 7 步：全量校检

```bash
python pkmn.py qa all
```

五项一起跑：

| 项目 | 查什么 | 报告 |
| --- | --- | --- |
| 文本 | 行数错位、漏翻、控制码、标点 | `qa_text.md` |
| 术语 | 空译名、回显原文、残留英文、同词不同译 | `qa_terms.md` |
| 一致性 | 原文命中术语但译文没用既定译名 | `qa_consistency.md` |
| 错位嗅探 | 多条原文共用同一译文、译文等于别的原文 | `qa_shift.md` |
| 插件 | 未翻 `_INTL`、控制码不一致 | `qa_plugin.md` |

总表：`.pkmn_localize/reports/qa_full.md`。修复顺序与手法见
`assets/prompts/qa_fix.md`：**行数错位 → 控制码 → 漏翻 → 术语不一致 → 风格**。

修完必须复跑，直到总表只剩可接受的误报（专有名词、原文本来保留的英文）。

## 第 8 步：编译语言包 + 加入中文语言

```bash
python pkmn.py compile
```

- 只编译 `*_translated.txt`；没有译文的源文件才回退编译源文件。
- **v3.2 保护**：`terms extract` / `terms writeback` / `sentences extract` / `sentences writeback` 结束时会从缓存补齐缺失的 `*_translated.txt`（老游戏 PBS/`*.dat` 配对失败时尤其重要，见下方常见坑）；`compile` 遇到仍缺译文文件的段，会先从已有语言包按段号/键复用译文并打印警告，不会静默把已汉化内容覆盖回原文。
- 新版（v21+）：`messages_chinese_core.dat` + `messages_chinese_game.dat`。
- 旧版：`Data/Chinese.dat`（按 `Settings::LANGUAGES` 里中文那条定名）。
- 默认把中文写进 `Settings` 的 `LANGUAGES`（已有中文条目不重复加）。
- 地图名单独写回 `Data/MapInfos.rxdata`。

不想动语言表就加 `--no-language`。

## 第 9 步：按引擎版本 / 函数指纹装中文字体与文本处理插件

```bash
python pkmn.py install
# 想换字体：
python pkmn.py install --font "D:/fonts/思源黑体.ttf"
```

- 先读 `Essentials::VERSION`；读不出来按**函数指纹**对内置基准（v16–v22）认世代。
- 按世代选对应插件本体：16 / 17.2 / 18.1 / 19.1 / 20.1 / 21.1 / 22。
- 有插件系统 + `Plugins/` → 复制到 `Plugins/chinese text manager/` 并编译
  `Data/PluginScripts.rxdata`。
- 没有插件系统 / 没有 `Plugins/` → 把插件拼成脚本插到 `Main` 之前
  （解包游戏写 `Data/Scripts/`，否则改 `Scripts.rxdata`）。
- 字体复制到 `Fonts/`，写进插件设置，并同步改引擎脚本里的字体定义。
- 默认字体：`lib/萝莉体.ttf`（族名 `Lolita`）。

完成后进游戏确认：中文能显示、不炸字、对话框自动换行正常。

---

# 断点续跑

所有状态都在 `<游戏>/.pkmn_localize/`：

```
.pkmn_localize/
├── state.json            源语言 / 文本目录 / PBS 版本族
├── term_dict.py          本游戏术语表（AUTO 块累积）
├── chars/
│   ├── speakers.json     说话人统计
│   └── characters.json   角色卡
├── rawtext/              硬编码文本提取 / apply 报告
├── batches/              当前批次（每次 split 会清空重建）
└── reports/              所有校检报告（含 qa_rawtext.md）
```

翻译缓存与译文文件仍在游戏目录（与工具原生布局一致）：

```
Text_chinese_game/
├── EVENT_TEXTS.txt
├── EVENT_TEXTS_translated.txt
└── 翻译中间文件/
    ├── EVENT_TEXTS_cache.json
    └── EVENT_TEXTS_translated_report.txt
Text_chinese_cache/        ← 手工翻译工作单（含 RAW_TEXTS.json / SCRIPT_TEXTS.json）
temp*/                     ← 本技能临时目录（staging / backups / rgssad 中转）
```

换机器 / 中断后继续：

```bash
python pkmn.py status
python pkmn.py terms extract      # 缓存命中，不会重翻
python pkmn.py sentences extract
python pkmn.py batch split
```

`batch split` 只为「`dst` 还是空」的条目建批，已翻的不会重复出现。

# 文件地图

| 路径 | 用途 |
| --- | --- |
| `pkmn.py` | 启动器（检查 Python 3.9+ 与依赖） |
| `runtime/` | 可选便携环境（默认不附带，用户自行放置） |
| `lib/` | 工具本体、术语库、插件本体、字体、提示词 |
| `lib/pokemon_terms/` | 八语言官方术语（含 de/en/fr/es/it/ja/ko） |
| `lib/scripts/chinese text manager*/` | 七个世代的中文文本处理插件 |
| `lib/scripts/essentials_base/` | v16–v22 函数指纹基准 |
| `lib/萝莉体.ttf` | 默认中文字体 |
| `scripts/` | 本技能的命令行实现（含 `rgssad.py` 资源解包、`rawtext.py` 硬编码映射） |
| `tools/` | 可选：放修改版 `RPGMakerDecrypter-GUI.exe` |
| `assets/prompts/` | 分类翻译规程（`style.md` 为风格修复总则，`rawtext.md` 为硬编码映射） |
| `assets/characters/character_card_template.json` | 角色卡模板 |

# 常见坑

- **偷用机翻接口"提速"**：`lib/translator.py` / `lib/providers.py` / 任何翻译 API 都不许碰。
  机翻出来的稿子风格断裂、术语打架、控制码必崩，而且整份译稿要作废重来。
- **一轮塞过 1000 条**：输出被截断，后半批静默留空，等到 `qa text` 才发现，返工更贵。
- **先翻句子后翻术语**：句子会用到旧的/空的术语表，后面全量返工。顺序不能反。
- **术语工作单用全角冒号**：工具已兼容 `:` 与 `：`，但仍建议半角；描述里的冒号只认第一个。
- **剧情文本按条目合并/拆分**：`key` 与文件行号绑定，合并就错位。
- **把 `\tg[]` `\xn[]` 整个标签删掉或改标签名**：标签本体是引擎语法，删了显示就崩。
  但**括号里的名字必须译**——`\tg[Owen]` → `\tg[欧文]` 是正确做法，工具也会按术语表自动替换
  （`lib/prefix_dict.py`）。真正会出问题的是改了名字后立绘/头像空白：那是插件按 tag 查资源，
  该处保留原文并注明。
- **整句留外文专名图省事**：人名、书名、公司名、音乐名、地名的中文一个都不译，校检里
  「疑似未翻译」会堆一片，实机读起来像半成品。专名先查术语表，没有再定译。
- **插件源码改了一大圈却没进语言包**：现在流程不写插件 `.rb`；`plugin extract` 补 `SCRIPT_TEXTS.txt` → 翻 → `plugin apply` → `compile`，否则游戏看不到变化。
- **`plugin check` 剩很多英文**：先确认这些是不是资源路径 / 作者名 / 版本号 / 索引图片名（`load_bitmap(..., _INTL("memo"))` 刻意保留原文），不是就补翻并 `compile`。
- **硬编码文本没翻 / 翻了不改内部值**：走 `rawtext extract → 翻译 → rawtext apply`，只在显示时映射，别去改 `pbMessage("…")` / 命令键名 / 资源索引。
- **备份和临时文件又散在 `Data/`**：所有备份在 `<temp>/backups/`、原子写中转在 `<temp>/staging/`；看到游戏目录有 `.bak`/`.orig`/`.tmp` 说明绕过了 `temp_store`。
- **v16 读不出版本号**：正常。看 `detect` 的 `detected_by=fingerprint`，不要手动改成 v22。
- **加密游戏（`.rgssad`）先看 `doctor`**：它会自动解包并只补缺失文件。
  不要手工把旧资源覆盖进 `Data` / `Scripts`；默认不覆盖是有意为之。
- **解包后仍缺资源**：说明归档里本来就没有（常见于 Audio / Fonts 走 RTP 或外置），
  不是解包失败；`resources --force` 可以重解，但不会凭空多出文件。
- **`.rgss2a` / `.rgss3a`**：内置解包器只支持 XP 的 `.rgssad` v1；VX / VX Ace
  必须用修改版 GUI 工具。
- **语言包编译后游戏没变化**：检查 `Settings::LANGUAGES` 里中文那条的文件名是否与实际 `.dat` 一致；
  旧版必须写 `Chinese.dat`（带后缀），新版写片段 `chinese`。
- **已有语言包被原文覆盖 / `Text_chinese` 里描述文件是未翻译的**：老游戏（v16 以前或西语版）的
  `PBS/*.txt` 与 `Data/*.dat` 常不是标准 Ruby Marshal / 新 PBS 格式，`term_pairs.name_desc_map`
  建不出名字↔描述配对，`ABILITY_DESCRIPTIONS` / `ITEM_DESCRIPTIONS` / `MOVE_DESCRIPTIONS`
  就不会生成 `*_translated.txt`，`compile` 会回退编译原文。v3.2 起 `extract`/`writeback` 会
  直接从缓存补齐译文文件，`compile` 也会从已有语言包复用译文并打警告；若仍看到警告，
  先检查对应 `*_cache.json` 是否有译文，再跑一次 `terms writeback`。

# 质量底线

- 所有译文都出自本会话模型，**全程零机翻调用**；出现一次就算返工。
- 每轮 800–1000 条，轮次台账完整（本轮条数 / 累计 / 剩余）。
- 术语表 0 问题，才进剧情。
- 剧情每条都有译文，控制码 0 缺失，`\tg[]` / `\xn[]` / `人名：` 里的名字已译。
- 译文无成块外文残留；专名（人名、书名、公司名、音乐名、地名）全部有中文译名。
- 角色卡里 major / supporting 全部有 `speech_style`、`name_policy`、`evidence`。
- 全量校检只剩「术语表规定保留的条目」这类可接受项；风格层按 `style.md` 复查过，
  且没有为凑改动量拆句、加语气词。
- 插件 `_INTL` 全部进 `SCRIPT_TEXTS.txt` 且已翻；硬编码可见文本 `rawtext check` 0 待翻，
  `*` 模板占位数量与原文一致，映射脚本已安装（含模板与片段兜底）；索引图片 `_INTL` 保持原文。
- 编译后进游戏实机看一段剧情：像中文、像这个角色说的话，不像翻译。
