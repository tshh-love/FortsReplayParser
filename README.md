# Forts Replay Parser

Read Forts `.fwr` replays and export a searchable timeline in Markdown and structured JSON. The parser runs locally and supports Simplified Chinese and English. [简体中文说明](README.zh-CN.md)

Download `FortsReplayParser-Windows-x64.zip` from [Releases](../../releases/latest), extract it, and run `FortsReplayParser.exe`. Choose **English** in the toolbar to switch languages, then open one or more replays. You can select multiple forts and event categories. Reports include every decoded event by default.

- **Match timeline:** Build, repair, fire, commander abilities, cursor and selection samples, and recorded script events.
- **Shot review:** Inspect the angle, facing, weapon ID, and later snapshots around a firing command. Import the projectile catalog from the same replay to resolve projectile names when available.
- **Structured JSON:** Raw firing parameters, replay message names, projectile observations, and format 1390 digest and synchronization fields. JSON keys and numeric values are shared across languages.

The parser reads replay files without running the game or executing recorded Lua. It supports Forts v1.38.2 (format 1383) and v1.39.0 (format 1390). Live cursor data is available only if the replay contains it. A firing command may spawn multiple projectiles, and snapshots can miss short-lived projectiles. A script sender or checksum alone cannot establish whether a player cheated. Reports can include player display names.

## Command line

```powershell
.\FortsReplayParser.exe --lang en 'D:\Replays\match.fwr' -o '.\reports'
.\FortsReplayParser.exe --lang en 'D:\Replays\match.fwr' --fort 101 --fort 102 --event fire --event repair
.\FortsReplayParser.exe --lang en 'D:\Replays\match.fwr' --shot 17 --shot-window 12
```

Use `--help` for all flags. Fort and event filters can be repeated. Shot numbers are global within each replay and appear in the Shot review window. To resolve projectile names, open the same replay in Forts and use the `\data_dump` console command, then import the resulting `replay-data-checksum.txt` with **Import matching catalog** or `--projectile-catalog`. Mod combinations can change the projectile IDs.

## Run or build from source

Use Python 3.10 or newer. Tkinter is required for the graphical interface. Source and command-line parsing use the standard library.

```powershell
python forts_ai_parser.py --lang en
python -m pip install pyinstaller
python -m PyInstaller --onefile --noupx --name FortsReplayParser forts_ai_parser.py
```

The build writes `dist/FortsReplayParser.exe`. Format reference: [an0nfunc/forts-replay](https://github.com/an0nfunc/forts-replay/blob/c39c2293715be4328420535ae7b8e0362ff30582/docs/format.md). Source is licensed under [AGPL-3.0-or-later](LICENSE). This project is independent of EarthWork Games.
