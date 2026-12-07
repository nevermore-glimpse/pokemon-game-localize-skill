# 可选工具目录

仓库**不附带** RPGMakerDecrypter（修改版约 161MB）。默认直接使用：

```
E:\RPGMakerDecrypter-master\RPGMakerDecrypter-GUI.exe
```

也可以把 `RPGMakerDecrypter-GUI.exe` 放到本目录，启动器会自动找到它；
或者用环境变量 `PKMN_RPGDECRYPT_EXE` / 命令参数 `--tool` 指定路径。

只有 `.rgss2a` / `.rgss3a`（VX / VX Ace）必须用 GUI 工具；
XP 的 `.rgssad` 在没有工具时会退回内置纯 Python 解包器。
