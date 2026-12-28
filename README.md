# Forts Replay Parser

Read Forts `.fwr` replays and export a searchable timeline in Markdown and structured JSON. The parser runs locally and supports Simplified Chinese and English. [简体中文说明](README.zh-CN.md)

Download `FortsReplayParser-Windows-x64.zip` from [Releases](../../releases/latest), extract it, and run `FortsReplayParser.exe`. Choose **English** in the toolbar to switch languages, then open one or more replays. You can select multiple forts and event categories. Reports include every decoded event by default.

- **Match timeline:** Build, repair, fire, commander abilities, cursor and selection samples, and recorded script events.
- **Shot review:** Inspect the angle, facing, weapon ID, and later snapshots around a firing command. Import the projectile catalog from the same replay to resolve projectile names when available.
- **Structured JSON:** Raw firing parameters, replay message names, projectile observations, format 1390 message digests, format 1400 source labels and synchronization fields. JSON keys and numeric values are shared across languages.

The parser reads replay files without running the game or executing recorded Lua. It supports Forts v1.38.2 (format 1383), v1.39.0 (format 1390) and v1.40.0 (format 1400). Live cursor data is available only if the replay contains it. A firing command may spawn multiple projectiles, and snapshots can miss short-lived projectiles. A script sender or checksum alone cannot establish whether a player cheated. Reports can include player display names.

**1.2.1** fixes the `bad player entry` error in Forts 1.39 and 1.40 replays. When a header gives a side and a separate fort ID, the parser checks the first snapshot for the player’s slot. If the slot is empty, the initial fort remains unconfirmed.

## Log translator

Version 1.2.0 adds a **Log translator** tab beside the replay parser. Open a text log, paste clipboard text, or reload a file after the game writes more lines. The offline rules translate common English messages into Chinese in either UI language.

- Search either language, filter by level or topic, and select a row to read the full text. The preview shows 500 lines per page. Export includes every matching page in TXT and JSON. Reset the filters to export all lines.
- Use **Find current replay** to clear filters and jump to the last save line matching the filename selected on the replay tab. This locates a log line, not a simulation frame.
- Unknown messages retain the original text. Severity and topics are inferred. Warnings about possible desyncs and errors opening old desync files do not establish a current desync.
- Common long IDs and IPv4 addresses are masked by default. Names, chat, paths and other personal details may still be visible. Review reports before sharing.
- Run `FortsReplayParser.exe --log "D:\Forts\log.txt" --log-level error --log-search "connection" -o ".\reports"`. Repeat `--log` for multiple logs. Omit filters to export every line. Use `--log-unmasked` for original values.

## Script sources and timing in Forts 1.40

Parser 1.1.0 reads format 1400. Open a 1.40 replay containing script events and choose a **Script source**. The event list switches to scripts. Fort filters still apply. **All sources** keeps the script category selected. Use **Select all** in the event list to return to all categories.

- Script events include the sender, function, arguments and recorded `script_source`. The label may be a callback name, a Lua path or a number. The summary groups events by sender, function and source label.
- `script_source_in_options` records an exact match with an option in the replay header. This can help cross-check mod IDs. A label alone cannot establish who made the call, DLL injection or cheating.
- The timeline keeps the match clock, including for recordings that begin mid-match. Snapshots use their own frame numbers. In JSON, `start_frame` and `frames` are the start and end frames in the header. The time between them is `recorded_seconds`.
- The 1.40 message body starts at offset 16. JSON stores the 8-byte tag in `message_tag_hex`. Its algorithm is unconfirmed. MD5 verification applies only to 1390. The 17 sync fields use the 1390 naming order. The report lists the last sync frame, final tick boundary and counts of undecoded record types.

## Command line

```powershell
.\FortsReplayParser.exe --lang en 'D:\Replays\match.fwr' -o '.\reports'
.\FortsReplayParser.exe --lang en 'D:\Replays\match.fwr' --fort 101 --fort 102 --event fire --event repair
.\FortsReplayParser.exe --lang en 'D:\Replays\match.fwr' --shot 17 --shot-window 12
.\FortsReplayParser.exe --lang en 'D:\Replays\match.fwr' --script-source 'ai/ai.lua'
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
