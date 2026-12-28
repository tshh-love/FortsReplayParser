# Forts 录像解析器

读取《进击要塞》的 `.fwr` 录像，在本地导出 Markdown 时间线和结构化 JSON。支持简体中文和英文。[English](README.md)

从 [Releases](../../releases/latest) 下载 `FortsReplayParser-Windows-x64.zip`，解压后运行 `FortsReplayParser.exe`。工具栏的 **English / 简体中文** 按钮可切换语言。打开一份或多份录像后，可以同时选择多个要塞和事件类别。默认导出所有已解码事件。

- **时间线**涵盖建造、维修、开火、指挥官技能、光标、悬停和脚本事件。
- **单次开火复核**显示指令角度、武器朝向、设备编号及后续快照。导入同一场录像的弹种表后，可按名称查看已匹配的弹体。
- **JSON**保留开火参数、游戏消息名称、弹体观察、格式 1390 的消息摘要、格式 1400 的来源标签及同步校验值。中英文共享字段名和数值。

支持 Forts v1.38.2（录像格式 1383）、v1.39.0（1390）及 v1.40.0（1400）。解析器读取录像，无需启动游戏，也不会执行录像里的 Lua。光标需要原录像有记录。一次开火指令可能生成多颗弹体，短命弹体也可能没有进入快照。脚本发送方或校验值单独不足以判定作弊。报告可能包含玩家显示名。

**1.2.1** 修复了部分 Forts 1.39 和 1.40 录像的 `bad player entry` 报错。当文件头分开记录阵营和要塞时，程序按首份快照的玩家槽位核对起始要塞。槽位为空时，起始要塞标为未确认。

## 日志翻译

1.2.0 在同一窗口提供「录像解析」和「日志翻译」两个标签页。日志页可打开 Forts 的 `log.txt`、文本格式的 `log2.dat` 或粘贴的文本，也可点击「粘贴日志」直接读取剪贴板。游戏还在运行时，点「重新读取」获取当前文件内容。

- 选择级别和分类，再输入中文或原文关键词，按回车搜索。点击一行可在下方查看完整中英对照。页面每次显示 500 行，导出包含筛选结果的所有页。点「重置」后导出整份日志。
- 「定位保存记录」按日志里的录像文件名跳转。在录像页选好一份录像后，可点「定位当前录像」跳到最后一条同名的保存记录。定位时会清空筛选。保存位置只对应日志中的行号，不能推算对局内的精确时间。
- 离线规则翻译常见英文消息，保留原始行号、参数、玩家名、脚本标识和聊天。陌生消息可在「未识别」中查找。级别和分类根据文字推断。无法打开不同步记录文件或提示可能导致不同步，都无法单独证明当局发生了不同步。
- 导出的 `.zh.txt` 和 `.zh.json` 默认遮盖常见长编号和 IPv4。仍可能有昵称、路径、聊天及其他隐私信息，分享前请检查。关闭遮盖可在本地查看原始值。原日志不变。
- 命令行示例为 `FortsReplayParser.exe --log "D:\Forts\log.txt" --log-level error --log-search "连接" -o ".\报告"`。可重复使用 `--log`，也可直接传入日志和录像路径。省略筛选参数导出所有行。用 `--log-unmasked` 保留日志原始编号。

## 1.40 的脚本来源与时间线

解析器 1.1.0 支持录像格式 1400。打开含脚本事件的 1.40 录像后，用「脚本来源」下拉框选择一个标签，界面自动切到脚本事件。可以同时选择多个要塞。选回「全部来源」会保留脚本事件筛选，点击事件列表的「全选」可恢复全部事件。

- 每条脚本事件保留发送方、函数、参数和来源标签 `script_source`。标签可能是回调名、Lua 路径或数字。汇总按发送方、函数和标签分组。同一函数来自不同标签时会分行展示。
- `script_source_in_options` 表示标签与本场选项列表中的一个值完全相同。可用它核对模组编号。录像中的标签无法独立证明实际调用者、DLL 注入或作弊。
- 时间线使用对局时钟。中途开始的录像会显示起止范围，快照使用自身帧号。JSON 中 `start_frame` 是起始帧，`frames` 是文件头结束帧，`recorded_seconds` 是二者相差的秒数。
- 1.40 消息体从偏移 16 开始。JSON 的 `message_tag_hex` 保留原始 8 字节标记，算法未核实。1.39 的 MD5 校验只用于 1390。17 个同步字段沿用 1390 的命名顺序，最后一次校验和最后记录的帧边界分别展示。未解释的记录类型仍单独计数。

## 命令行

```powershell
.\FortsReplayParser.exe 'D:\录像\match.fwr' -o '.\报告'
.\FortsReplayParser.exe 'D:\录像\match.fwr' --fort 101 --fort 102 --event fire --event repair
.\FortsReplayParser.exe 'D:\录像\match.fwr' --shot 17 --shot-window 12
.\FortsReplayParser.exe 'D:\录像\match.fwr' --script-source 'ai/ai.lua'
```

加上 `--lang en` 可导出英文报告。`--help` 列出所有选项。开火条目按整场录像编号，可在复核窗口查看。要显示弹种名称，请在游戏中播放**同一份**录像，执行 `\data_dump`，然后通过「导入同场弹种表」或 `--projectile-catalog` 导入 `replay-data-checksum.txt`。模组组合不同时，编号可能不同。

## 从源码运行或打包

使用 Python 3.10 或更新版本。界面需要 Tkinter，命令行解析使用 Python 标准库。

```powershell
python forts_ai_parser.py
python -m pip install pyinstaller
python -m PyInstaller --onefile --noupx --name FortsReplayParser forts_ai_parser.py
```

程序打包到 `dist/FortsReplayParser.exe`。格式参考 [an0nfunc/forts-replay](https://github.com/an0nfunc/forts-replay/blob/c39c2293715be4328420535ae7b8e0362ff30582/docs/format.md)，源码采用 [AGPL-3.0-or-later](LICENSE)。本项目独立于 EarthWork Games。
