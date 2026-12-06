# Forts 录像解析器

读取《进击要塞》的 `.fwr` 录像，在本地导出 Markdown 时间线和结构化 JSON。支持简体中文和英文。[English](README.md)

从 [Releases](../../releases/latest) 下载 `FortsReplayParser-Windows-x64.zip`，解压后运行 `FortsReplayParser.exe`。工具栏的 **English / 简体中文** 按钮可切换语言。打开一份或多份录像后，可以同时选择多个要塞和事件类别。默认导出所有已解码事件。

- **时间线**涵盖建造、维修、开火、指挥官技能、光标、悬停和脚本事件。
- **单次开火复核**显示指令角度、武器朝向、设备编号及后续快照。导入同一场录像的弹种表后，可按名称查看已匹配的弹体。
- **JSON**保留开火参数、游戏消息名称、弹体观察和格式 1390 中的消息摘要及同步校验值。中英文共享字段名和数值。

支持 Forts v1.38.2（录像格式 1383）和 v1.39.0（1390）。解析器读取录像，无需启动游戏，也不会执行录像里的 Lua。光标需要原录像有记录。一次开火指令可能生成多颗弹体，短命弹体也可能没有进入快照。脚本发送方或校验值单独不足以判定作弊。报告可能包含玩家显示名。

## 命令行

```powershell
.\FortsReplayParser.exe 'D:\录像\match.fwr' -o '.\报告'
.\FortsReplayParser.exe 'D:\录像\match.fwr' --fort 101 --fort 102 --event fire --event repair
.\FortsReplayParser.exe 'D:\录像\match.fwr' --shot 17 --shot-window 12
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
