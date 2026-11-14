# Forts 录像解析器

Windows 版无需安装 Python。双击 `FortsReplayParser-Multi.exe`，点「选择录像」，选一个或多个 `.fwr`。要塞和事件列表可以直接点选多项，无需按 Ctrl。两边都全选就是整局；例如要查两座要塞的技能，先勾选对应编号，再在事件列表「清空」后勾选「开技能（指挥官）」。预览会更新，随后可复制或导出当前筛选。每次导出生成一对文件：

- `.ai.md`：适合直接发给 AI 的中文时间线，涵盖地图、玩家、胜负、建造、开火、设备出现或消失，以及部分资源和战况快照。
- `.ai.json`：适合程序或 AI 精读，包含时间、单位编号、命令参数、快照、光标世界坐标、实际解析范围和未解码的记录类型。缺失光标标为 `not_recorded`；残缺文件读不到光标时标为 `unknown`。

按要塞筛选时，建造、维修、开火、光标和快照都会按要塞编号分开。同一阵营的 101 和 201 是不同的要塞。筛选依据优先使用指令的队伍字段，其次用快照中的设备或节点，再用玩家当时所属的队伍。无法归属的事件不会混进单要塞报告；胜负和解析完整性仍按整局显示。

Markdown 和 JSON 默认不截掉中间的已解析事件。选中「开技能（指挥官）」可以查看录像实际保存的技能指令，包含时间、玩家、要塞以及可解析的指挥官名称。没有记录的技能效果、未识别的记录类型或不完整的文件仍有可能无法解析。可用下面的提问开头：

> 请对照这两份 Forts 录像，总结前 60 秒的建造顺序、第一次开火和战局转折。用时间戳支撑判断，区分玩家的操作请求和快照里的结果。没有记录的数据不要猜。

解析全程在本机进行，只读录像。输出默认不含 SteamID 或聊天内容；玩家显示名仍可能出现。重复导出会给新文件加编号，保留旧报告。

## 命令行

在程序所在目录打开 PowerShell：

```powershell
.\FortsReplayParser-Multi.exe "D:\你的录像.fwr" -o ".\报告"
```

只导出 101 和 102 号要塞的技能与维修：在同一条命令中加入 `--fort 101 --fort 102 --event skill --event repair`。文件名会带上筛选条件。

追加更多文件路径可批量解析。用 `--help` 查看输出上限。也可以用 Python 3.10 或更新版本运行 `forts_ai_parser.py`；图形界面需要该 Python 安装带有 Tkinter。

## 适用范围

支持 Forts v1.38.2（录像格式 1383）和 v1.39.0（1390）。其他版本会提示不支持。这个工具解析已知回放记录，不运行游戏、不执行录像里的脚本，也不重建完整画面。没有记录的鼠标移动和镜头轨迹无法补回。电脑玩家的行为主要通过快照观察。设备出现或消失也可能来自升降级、拆除等情况。

录像格式参考：[an0nfunc/forts-replay](https://github.com/an0nfunc/forts-replay/blob/c39c2293715be4328420535ae7b8e0362ff30582/docs/format.md)。源代码随附，采用 AGPL-3.0-or-later，见 LICENSE.txt。

## 从源码运行和打包

使用 Python 3.10 或更新版本。运行 python forts_ai_parser.py 可打开界面（需要 Tkinter），也可用 python forts_ai_parser.py --help 查看命令行选项。生成 Windows 单文件程序时，可安装 PyInstaller 后运行 python -m PyInstaller --onefile --name FortsReplayParser-Multi forts_ai_parser.py。
