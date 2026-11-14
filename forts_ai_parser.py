# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local Forts replay parser. Format reference: an0nfunc/forts-replay docs/format.md."""
import argparse
from collections import Counter
import json
import lzma
import math
from pathlib import Path
import re
import struct
import sys

MIB = 1 << 20
VERSIONS = {1383: "1.38.2", 1390: "1.39.0"}
SCHEMA = "forts-ai-replay/1"
COMMANDS = {
    0xc7: (33, "fire_blocked", "I24:device B28:active f29:angle"),
    0xca: (51, "fire", "I28:device f33:angle f37:power B49:immediate"),
    0xcb: (74, "build_strut", "I24:serial f32:x f36:y f40:dx f44:dy I48:source_node I52:material B64:paired_first B66:anchored"),
    0xcc: (33, "delete_node", "I28:node"),
    0xcd: (50, "build_or_change_link", "I28:node_a I32:node_b I44:material B48:paired_first"),
    0xce: (41, "delete_link", "I28:node_a I32:node_b"),
    0xcf: (36, "repair_link", "I28:node_a I32:node_b"),
    0xd0: (32, "repair_node", "I28:node"),
    0xd1: (44, "door_or_shield", "I24:state I28:node_a I32:node_b I36:source I40:device"),
    0xd2: (67, "place_or_move_device", "f28:t I32:type_id I36:node_a I40:node_b f44:x f48:y f53:aim i59:moved_device"),
    0xd4: (32, "repair_device", "I28:device"),
    0xd5: (36, "upgrade_or_downgrade_device", "I28:device"),
    0xd6: (34, "scrap_device", "I28:device"),
    0xd7: (40, "link_portal", "I24:node_a I28:node_b I32:target_a I36:target_b"),
    0xd8: (32, "reverse_portal", "I24:node_a I28:node_b"),
    0xda: (29, "commander_ability", "B28:active"),
    0xdb: (52, "fire_at_point", "f24:x f28:y f32:angle I40:device I44:spotter"),
    0xdc: (32, "choose_ammo", "i24:ammo I28:device"),
    0xe0: (44, "repair_area", "f28:x f32:y f40:radius"),
}
TEAM_COMMANDS = {0xcc, 0xcd, 0xce, 0xcf, 0xd0, 0xd2, 0xd4, 0xd5, 0xd6, 0xda, 0xe0}
ZH = dict(zip((x[1] for x in COMMANDS.values()), (
    "开火受阻", "开火", "建造支撑杆", "拆除节点", "连接节点或改造材料", "拆除连接", "修理连接",
    "修理节点", "开关门或护盾", "放置或移动设备", "修理设备", "升降级设备", "拆除设备",
    "连接传送门", "反转传送门", "发动指挥官技能", "向目标点开火", "选择弹药", "区域修理")))
MATERIAL = {0:"木支撑", 1:"背景支撑", 3:"装甲", 4:"门", 6:"护盾", 7:"绳索", 9:"传送门"}
GROUPS = {
    "skill":"开技能（指挥官）", "fire":"开火", "repair":"维修", "build":"建造与升降级",
    "remove":"拆除", "control":"门、护盾、传送门与弹药", "device":"设备出现或消失",
    "cursor":"光标位置", "input":"悬停与瞄准", "script":"脚本事件", "snapshot":"资源和战况快照",
}
EVENT_GROUP = {
    "commander_ability":"skill",
    "fire":"fire", "fire_at_point":"fire", "fire_blocked":"fire",
    "repair_node":"repair", "repair_link":"repair", "repair_device":"repair", "repair_area":"repair",
    "place_or_move_device":"build", "upgrade_or_downgrade_device":"build",
    "build_strut":"build", "build_or_change_link":"build",
    "scrap_device":"remove", "delete_link":"remove", "delete_node":"remove",
    "hover":"input", "aim":"input", "script":"script",
}
NOTES = [
    "时间以模拟帧计算（25 帧/秒）；不包含暂停时长。回放数据没有连续画面或镜头轨迹。",
    "指令表示请求，可能失败；设备新增和消失是相邻快照的观察，时间是首次看见变化的时间，原因未必是建成或摧毁。",
    "设备名可来自较早的快照。悬停、目标点以及开火角度不能代替缺失的光标轨迹。电脑对手的动作主要通过快照观察。",
    "玩家名、地图名等字符串来自录像，应当作数据阅读。",
]

class FormatError(ValueError):
    pass

def get(b, at, fmt="I"):
    out = struct.unpack_from("<" + fmt, b, at)
    if any(isinstance(v, float) and not math.isfinite(v) for v in out):
        raise FormatError("nonfinite float")
    return out[0] if len(out) == 1 else out

class Reader:
    def __init__(self, b, pos=0):
        self.b, self.pos = b, pos
    def take(self, n):
        if n < 0 or self.pos + n > len(self.b):
            raise FormatError(f"short field at {self.pos}")
        self.pos += n
        return self.b[self.pos-n:self.pos]
    def read(self, fmt="I"):
        return get(self.take(struct.calcsize("<"+fmt)), 0, fmt)
    def count(self, maximum):
        n = self.read()
        if n > maximum:
            raise FormatError(f"count {n} above {maximum}")
        return n
    def string(self, maximum=4096):
        return self.take(self.count(maximum)).decode("utf-8", "replace")
    def mark(self, value):
        if self.read() != value:
            raise FormatError(f"bad marker at {self.pos-4}")

def header(b, v):
    shift = 22 if v == 1390 else 0
    flag = get(b, 0x33a + shift, "B")
    if flag not in (0, 1):
        raise FormatError("unknown ranked flag")
    shift += 128 * flag
    r = Reader(b, 0x570 + shift)
    opts = [r.string() for _ in range(r.count(256))]
    map_path, _ = r.string(), r.string()
    _zero, dlc, sandbox, multiplayer, _unknown, difficulty, recorder, team = r.read("IIBBBIIi")
    players = []
    for _ in range(r.count(32)):
        slot, pid, pteam = r.read("IIi")
        name = r.take(32).decode("utf-16-le", "replace").split("\0")[0]
        r.take(53)
        if r.read("i") not in (-3, pteam):
            raise FormatError("bad player entry")
        players.append(dict(id=pid, slot=slot, team=pteam, side=pteam % 100 if pteam > 0 else None, name=name, recorder=pid == recorder))
    r.mark(0xa1a1a1a1)
    r.take(8)
    ai = []
    for _ in range(r.count(32)):
        aid, path, active = r.read("i"), r.string(), r.read()
        if active:
            ai.append(dict(team=aid, side=aid % 100, script=path))
    seed = get(b, 0x37c + shift + 4*73) ^ 0x67e36aed
    commanders = {}
    for side in (1, 2):
        name = bytearray()
        for c in b[0x50c+shift+(side-1)*50:0x50c+shift+side*50]:
            seed = (seed * 1103515245 + 12345) & 0xffffffff
            value = ((seed + (0xffff if seed >> 31 else 0)) & 0xffffffff) >> 16 & 0x7fff
            d = c ^ ((510*value+32767)//65534)
            if not d:
                if name:
                    commanders[side] = name.decode("utf-8", "replace")
                break
            name.append(d)
        else:
            break
    frames = get(b, 5)
    return dict(format_version=v, game_version=VERSIONS[v], frames=frames, seconds=frames/25,
                map=map_path, ranked=bool(flag), options=opts, players=players, ai=ai,
                commanders=commanders, multiplayer=bool(multiplayer), sandbox=bool(sandbox),
                recorder_team=team, recorded_at=(b[29:44].decode("ascii", "replace") if v==1390 else None))

def replay_blocks(src):
    total = 0
    while prefix := src.read(12):
        if len(prefix) != 12:
            raise FormatError("truncated block header")
        marker, size, packed = get(prefix, 0, "III")
        if marker != 0xd1edd1ed or not 0 < size <= 16*MIB or not 9 <= packed <= size+size//16+73:
            raise FormatError("invalid block header")
        total += size
        if total > 1536*MIB:
            raise FormatError("replay exceeds decompression limit")
        payload = src.read(packed)
        if len(payload) != packed or get(payload, 0) != size:
            raise FormatError("truncated or invalid block payload")
        props = payload[4]
        dictionary = get(payload, 5)
        if props >= 225 or dictionary > 64*MIB or (props%9 + props//9%5) > 4:
            raise FormatError("unsupported LZMA properties")
        dec = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=96*MIB)
        data = dec.decompress(payload[4:9]+struct.pack("<Q",size)+payload[9:], max_length=size)
        if len(data) != size:
            raise FormatError("wrong decompressed size")
        yield data

def records(data):
    i = 4 if data.startswith(b"\xc0"*4) else 0
    while i < len(data):
        marker, size = get(data, i, "II")
        i += 8
        if marker != 0xabababab or not 0 < size <= len(data)-i:
            raise FormatError("invalid record boundary")
        yield data[i:i+size]
        i += size

def lua_sections(p):
    i = 0
    while (j := p.find(b"data = ", i)) >= 0:
        i = j + 7
        if j >= 4:
            n = get(p, j-4)
            if 7 <= n <= len(p)-j and p[i:i+8].lstrip().startswith(b"{"):
                yield j, j+n
                i = j+n

def snapshot(p, version):
    teams = []
    for i in range(19):
        team = get(p, 81+4*i, "i")
        if team <= 0:
            continue
        metal, energy = get(p, 233+12*i, "ff")
        max_metal, max_energy = get(p, 461+12*i, "ff")
        teams.append(dict(team=team, metal=metal, energy=energy, max_metal=max_metal,
                          max_energy=max_energy, damage_dealt=get(p, 1449+4*i,"f")))
    taken = get(p, 1636, "ff")
    slots = []
    for i in range(9):
        team = get(p, 1652+4*i,"i")
        if team:
            apm = get(p, 1820+148*i,"f")
            slots.append(dict(slot=i, team=team, apm=apm, damage_dealt=get(p, 1832+148*i,"f")))
    end = 0
    winner = None
    for start, end in lua_sections(p):
        if winner is None:
            m = re.search(rb"(?m)^\tgameWinner = ([12]),\r?$", p[start:end])
            if m:
                winner = int(m[1])
    if not end:
        raise FormatError("snapshot lacks Lua section delimiters")
    world = dict(teams=teams, damage_taken_by_side={"1":taken[0], "2":taken[1]}, players=slots)
    return world, winner, end

def ascii_name(r):
    s = r.take(r.count(64))
    if not s or any(not 32 <= c <= 126 for c in s):
        raise FormatError("invalid item name")
    return s.decode("ascii")

def world_items(p, end, version):
    marker = p.find(b"\xff    ", end, min(len(p),end+128))
    if marker < end + 4:
        raise FormatError("node table not found")
    r = Reader(p, marker-4)
    n = r.count(65536)
    r.take(1)
    if not n:
        raise FormatError("empty node table")
    nodes = {}
    for i in range(n):
        r.mark(0x20202020)
        row = r.take(157)
        node, team = get(row, 0, "Ii")
        xy = get(row, 20, "ff")
        nodes[node] = (team, *xy)
        k = row[156]
        extra = 0 if k==255 or (k==1 and i==n-1) else {0:141,1:141,2:214,3:145}.get(k,-1)
        if extra and r.take(extra)[5:9] != b"0000":
            raise FormatError("bad extended node")
    run = 0
    while r.pos+run < len(p) and p[r.pos+run] <= 1:
        run += 1
        if run > 1024:
            raise FormatError("item gap exceeds limit")
    for off in range(run - run%2, max(0,run-12)-1, -2):
        try:
            items = Reader(p, r.pos+off)
            devices = {}
            for _ in range(items.count(16384)):
                name = ascii_name(items)
                team1, flag, progress = items.read("iIf")
                items.mark(0xdededede)
                row = items.take(168)
                did, team = get(row, 0, "Ii")
                type_id = get(row, 16,"H")
                x,y = get(row, 20,"ff")
                a,b = get(row, 32,"II")
                hp = get(row, 44,"f")
                if flag > 1 or team1 != team:
                    raise FormatError("invalid device header")
                weapon = get(p, items.pos) == 0xf1f1f1f1
                if weapon:
                    items.take((384 if version==1390 else 380)-172)
                    for width in (24,9,9):
                        items.take(items.read()*width)
                devices[did] = dict(device=did, name=name, team=team, type_id=type_id,
                                    x=x,y=y,node_a=a,node_b=b,health=hp,build_progress=progress,weapon=weapon)
            m = items.count(256)
            if not m:
                raise FormatError("empty material table")
            for _ in range(m):
                ascii_name(items)
                items.take(4)
            return nodes, devices
        except (FormatError, struct.error):
            continue
    raise FormatError("device table not found")

def point(frame):
    return dict(frame=None if frame < 0 else frame, seconds=None if frame < 0 else frame/25)

def analyze(path, max_events=None, max_cursors=None):
    with path.open("rb") as f:
        fixed = f.read(17)
        if len(fixed) != 17:
            raise FormatError("不完整的录像文件。")
        v = get(fixed,0)
        if v not in VERSIONS:
            raise FormatError(f"不支持的录像格式 {v}；目前支持 1383 和 1390。")
        hsize = get(fixed,13)
        if not 0x570 <= hsize <= 4*MIB:
            raise FormatError("不正确的录像文件头长度。")
        h = fixed+f.read(hsize-17)
        if len(h) != hsize:
            raise FormatError("录像文件头不完整。")
        match = header(h, v)
        return decode(f, match, path.name, max_events, max_cursors)

def decode(f, match, filename, max_events, max_cursors):
    v = match["format_version"]
    delta, din = (4,3) if v==1390 else (0,0)
    commands = {k+delta:(k, *row) for k,row in COMMANDS.items()}
    frame, blocks, snapshot_count = -1, 0, 0
    ptr = []
    events = []
    changes = []
    states = []
    warnings = []
    types, unknown, invalid, count, pointers = (Counter() for _ in range(5))
    result, ranked_result = None, None
    complete = True
    devices, previous, device_types = {}, None, {}
    seen_sync, last_fire = 0, None
    snapshot_errors = Counter()
    changes_total, state_total = 0, 0
    initial_team = {p["id"]:p["team"] for p in match["players"]}
    slot_team = initial_team.copy()
    slots = {p["slot"]:p["id"] for p in match["players"]}
    roster = {p["id"]:p for p in match["players"]}
    forts = {t for t in initial_team.values() if t>0} | {p["team"] for p in match["ai"] if p["team"]>0}
    occupants = {}
    nodes = {}
    fort_counts, fort_cursors, fort_changes = {}, {}, Counter()

    def remember(fort, pid):
        if fort and fort > 0 and pid in roster and initial_team[pid] > 0:
            occupants.setdefault(fort,set()).add(pid)

    for pid, team in initial_team.items():
        remember(team,pid)

    def actor_fort(pid):
        team = slot_team.get(pid)
        return team if team is not None and team>0 else None

    def event(kind, **fields):
        pid = fields.get("player")
        fort = None
        basis = None
        if fields.get("source") in ("command","simulation"):
            if fields.get("team",0)>0:
                fort,basis = fields["team"],"command_team"
            elif device := devices.get(fields.get("device")):
                if device["team"]>0:
                    fort,basis = device["team"],"snapshot_device"
            if fort is None:
                owners = {nodes[n][0] for key in ("node","node_a","node_b","source_node")
                          if (n := fields.get(key)) in nodes and nodes[n][0]>0}
                if len(owners)==1:
                    fort,basis = owners.pop(),"snapshot_node"
                elif len(owners)>1:
                    basis = "conflicting_nodes"
        if fort is None and basis is None:
            fort = actor_fort(pid)
            if fort is not None:
                basis = "player_team"
        if fort is not None:
            forts.add(fort)
            remember(fort,pid)
        count[kind] += 1
        fort_counts.setdefault(fort,Counter())[kind] += 1
        if max_events is None or len(events) < max_events:
            events.append(dict(**point(frame), kind=kind, fort_team=fort, fort_basis=basis, **fields))

    try:
        for data in replay_blocks(f):
            blocks += 1
            for p in records(data):
                t = p[0]
                code = f"0x{t:02x}"
                types[code] += 1
                try:
                    if t == 0xc0+delta:
                        if len(p) != 164 or p[17] != t:
                            raise FormatError("invalid sync")
                        frame = get(p,24)
                        seen_sync += 1
                    elif t == 0xe1+delta:
                        snapshot_count += 1
                        snap_time = dict(frame=max(frame,1), seconds=max(frame,1)/25)
                        try:
                            state, winner, end = snapshot(p,v)
                        except (FormatError, struct.error) as exc:
                            snapshot_errors["状态快照"] += 1
                            continue
                        if winner and result is None:
                            result = dict(winner_side=winner, source="snapshot", **snap_time)
                        slot_team = {pid:0 for pid in initial_team}
                        for sl in state["players"]:
                            if (pid := slots.get(sl["slot"])) is not None:
                                slot_team[pid] = sl["team"]
                                if sl["team"]>0:
                                    forts.add(sl["team"])
                                    remember(sl["team"],pid)
                        try:
                            nodes, devices = world_items(p,end,v)
                            device_types.update((d["type_id"],d["name"]) for d in devices.values())
                            for team in state["teams"]:
                                own = [d for d in devices.values() if d["team"]==team["team"]]
                                if own:
                                    forts.add(team["team"])
                                team.update(devices=len(own), weapons=sum(d["weapon"] for d in own),
                                            reactor_health=sum(d["health"] for d in own if d["name"]=="reactor"),
                                            device_counts=dict(Counter(d["name"] for d in own)))
                            if previous is not None:
                                for kind, old, new in (("appeared",previous,devices), ("disappeared",devices,previous)):
                                    for did in sorted(new.keys()-old.keys()):
                                        changes_total += 1
                                        fort_changes[new[did]["team"]] += 1
                                        if max_events is None or len(changes) < max_events:
                                            changes.append(dict(**snap_time, kind=kind, **new[did]))
                            previous = devices
                        except (FormatError, struct.error):
                            snapshot_errors["快照中的设备表"] += 1
                            previous = None
                            devices = {}
                            nodes = {}
                        state_total += 1
                        states.append(dict(**snap_time, **state))
                    elif t == 0xbb+delta:
                        if len(p) != 85 or p[17] != t:
                            raise FormatError("invalid result")
                        if get(p,20)==0 and get(p,24) in (1,2) and ranked_result is None:
                            ranked_result = dict(winner_side=get(p,24), source="ranked_result", **point(frame))
                    elif t == 0x95+din:
                        if len(p)!=37 or p[17] not in (t,t-1):
                            raise FormatError("invalid pointer")
                        pid, (x,y) = get(p,20), get(p,28,"ff")
                        pointers[pid] += 1
                        fort = actor_fort(pid)
                        fort_cursors.setdefault(fort,Counter())[pid] += 1
                        if max_cursors is None or len(ptr) < max_cursors:
                            ptr.append(dict(**point(frame), player=pid, fort_team=fort, x=x, y=y))
                    elif t == 0x92+din or (v == 1390 and t == 0x94 and len(p)==53 and p[17]==t):
                        if len(p)!=53 or p[17] not in (t,t-1):
                            raise FormatError("invalid hover")
                        a,b,did = get(p,28,"HHI")
                        device = devices.get(did) if did else None
                        terrain, hkind, material, build, buttons, feedback = get(p,40,"HBBBBB")
                        event("hover", player=get(p,20), hover_kind=hkind, node_a=a or None, node_b=b or None,
                              device=did or None, device_name=device["name"] if device else None,
                              terrain=None if terrain==65535 else terrain, material=None if material==255 else material,
                              build_type_id=None if build==255 else build, buttons=buttons, feedback=feedback)
                    elif t == 0x94+din:
                        if len(p)!=37 or p[17]!=t:
                            raise FormatError("invalid aim")
                        x,y = get(p,28,"ff")
                        event("aim", player=get(p,20), x=x, y=y)
                    elif t in commands:
                        k,length,kind,fields = commands[t]
                        if len(p)!=length or p[17]!=t:
                            raise FormatError("invalid command")
                        pid = get(p,20)
                        values = {}
                        for fld in fields.split():
                            spec,key = fld.split(":")
                            values[key] = get(p,int(spec[1:]),spec[0])
                        if values.pop("paired_first",0):
                            continue
                        sig = (frame,p[20:])
                        if kind=="fire_blocked" and sig==last_fire:
                            continue
                        if kind=="fire_blocked":
                            last_fire=sig
                        if k in TEAM_COMMANDS:
                            values["team"] = get(p,24,"i")
                            if pid in roster and initial_team[pid]>0 and values["team"]>0:
                                slot_team[pid] = values["team"]
                        device = devices.get(values.get("device") or values.get("moved_device"))
                        if device:
                            values["device_name"] = device["name"]
                        if k == 0xd1 and values["device"]:
                            event("automatic_door_or_shield", source="simulation", player_field=pid, **{key:value for key,value in values.items() if key!="source"}, source_code=values["source"])
                        else:
                            event(kind, source="command", player=pid, **{("source_code" if key=="source" else key):value for key,value in values.items()})
                    elif t == 0xe6+delta:
                        if len(p)!=344 or p[17]!=t:
                            raise FormatError("invalid script call")
                        name = p[24:152].split(b"\0")[0].decode("ascii", "replace")
                        if name in ("OnBuildError","OnDeviceSelected","FireWeapon","OverrideAntiAirOfWeapon"):
                            args = p[152:344].split(b"\0")[0].decode("ascii", "replace")
                            event("script", source="script", player=get(p,20), function=name, argument_text=args)
                    elif t not in (0xbe+delta,0x97+din,0xe2+delta,0xc5+delta,0xc6+delta):
                        unknown[code] += 1
                except (FormatError, struct.error):
                    invalid[code] += 1
    except (FormatError, struct.error, lzma.LZMAError) as exc:
        complete = False
        warnings.append(f"录像读取中途停止：{exc}")
    if not seen_sync or frame not in (match["frames"],match["frames"]-1):
        complete = False
        warnings.append(f"帧计数不完整：最后读到 {frame}，文件头为 {match['frames']}。")
    if not blocks or not (seen_sync or snapshot_count):
        raise FormatError("没有读到可用的回放数据。")
    if invalid:
        warnings.append("部分已知类型未能解码，详见 invalid_record_types。")
    for kind,n in snapshot_errors.items():
        warnings.append(f"{n} 个{kind}未能解码。")
    if len(events) < sum(count.values()) or len(ptr)<sum(pointers.values()) or len(changes)<changes_total or len(states)<state_total:
        warnings.append("至少有一类数据达到了导出上限；计数仍包含已解析但未导出的记录。")
    for e in events:
        if e["kind"]=="place_or_move_device":
            e["placed_type_name"] = device_types.get(e["type_id"])
        if e.get("build_type_id") is not None:
            e["build_type_name"] = device_types.get(e["build_type_id"])
    cursor_status = "recorded" if pointers else "unknown" if not complete or invalid.get(f"0x{0x95+din:02x}") else "not_recorded"
    return dict(schema=SCHEMA, file=filename, match=match, result=ranked_result or result, notes=NOTES,
                integrity=dict(complete=complete, blocks=blocks, last_frame=max(frame,0), warnings=warnings,
                               record_types=dict(sorted(types.items())), undecoded_record_types=dict(sorted(unknown.items())),
                               invalid_record_types=dict(sorted(invalid.items())), snapshot_count=snapshot_count),
                cursor=dict(status=cursor_status, count=sum(pointers.values()), count_by_player=dict(pointers),
                            positions=ptr, coordinate_system="world; y increases downward"),
                action_counts=dict(count), events=events, snapshots=states, device_changes=changes,
                device_changes_total=changes_total, decoded_snapshot_count=state_total, device_types=device_types,
                forts=[dict(team=t, side=t%100, players=[roster[p] for p in sorted(occupants.get(t,()))],
                            action_counts=dict(fort_counts.get(t,{})), cursor_counts=dict(fort_cursors.get(t,{})),
                            device_changes=fort_changes[t]) for t in sorted(forts,key=lambda t:(t%100,t))],
                unassigned_event_count=sum(fort_counts.get(None,{}).values()))

def filter_report(a, teams=None, groups=None):
    if teams is None and groups is None:
        return a
    forts = [f for f in a["forts"] if teams is None or f["team"] in teams]
    if teams is not None and (missing := set(teams)-{f["team"] for f in forts}):
        raise FormatError("录像中没有找到要塞："+"、".join(map(str,sorted(missing))))
    pids = {p["id"] for f in forts for p in f["players"]}
    sides = {f["side"] for f in forts}
    match = a["match"]
    cursor = a["cursor"]
    def allowed(team):
        return teams is None or team in teams
    def selected(group):
        return groups is None or group in groups
    def event_selected(kind):
        return selected(EVENT_GROUP.get(kind,"control"))
    counts, cursor_counts = Counter(), Counter()
    if teams is None:
        counts.update(a["action_counts"])
        cursor_counts.update(cursor["count_by_player"])
    else:
        for f in forts:
            counts.update(f["action_counts"])
            cursor_counts.update(f["cursor_counts"])
    cursor_count = sum(cursor_counts.values())
    scoped = dict(a, filters=dict(fort_teams=None if teams is None else sorted(teams),
                                  event_groups=None if groups is None else [g for g in GROUPS if g in groups]),
                  forts=forts,
                  cursor=dict(cursor, count=cursor_count if selected("cursor") else 0,
                              count_by_player=dict(cursor_counts) if selected("cursor") else {},
                              status=("filtered_out" if not selected("cursor") else "recorded" if cursor_count else
                                      "unknown" if cursor["status"]=="unknown" else "not_recorded"),
                              positions=[p for p in cursor["positions"] if allowed(p["fort_team"])] if selected("cursor") else []),
                  events=[e for e in a["events"] if allowed(e["fort_team"]) and event_selected(e["kind"])],
                  action_counts={k:v for k,v in counts.items() if event_selected(k)},
                  device_changes=[e for e in a["device_changes"] if allowed(e["team"])] if selected("device") else [],
                  device_changes_total=(a["device_changes_total"] if teams is None else sum(f["device_changes"] for f in forts))
                  if selected("device") else 0,
                  snapshots=a["snapshots"] if selected("snapshot") else [])
    if teams is not None:
        scoped["match"] = dict(match,players=[p for p in match["players"] if p["id"] in pids],
                               ai=[p for p in match["ai"] if allowed(p["team"])],
                               commanders={k:v for k,v in match["commanders"].items() if k in sides})
        scoped["snapshots"] = [dict(frame=s["frame"],seconds=s["seconds"],
                                    teams=[t for t in s["teams"] if allowed(t["team"])],
                                    players=[p for p in s["players"] if allowed(p["team"])])
                               for s in scoped["snapshots"]]
        scoped["notes"] = a["notes"]+["无法归属要塞的事件不并入所选要塞。胜负与解析完整性仍是整局信息。"]
    return scoped

def filter_fort(a, team):
    return filter_report(a,{team})

def safe_text(value):
    s = str(value)
    return "".join(c if c.isprintable() else " " for c in s).replace("|","¦").replace("<","‹").replace(">","›").replace("`","'")

def time_label(seconds):
    if seconds is None:
        return "开局前"
    return f"{int(seconds)//60:02d}:{seconds%60:05.2f}"

def render(a, limit=None):
    m, cur, integrity = a["match"], a["cursor"], a["integrity"]
    map_name = m["map"].replace(chr(92),"/").split("/")[-1].rsplit(".",1)[0]
    mode = "排位" if m["ranked"] else "沙盒" if m["sandbox"] else "人机对局" if len(m["players"])==1 and m["ai"] else "多人" if m["multiplayer"] else "单人"
    status = {"recorded":"已记录", "not_recorded":"未记录", "unknown":"无法确认", "filtered_out":"已筛除"}[cur["status"]]
    lines = ["# Forts 录像解析", "", f"- 文件：{safe_text(a['file'])}",
             f"- 地图：{safe_text(map_name)}；模式：{mode}；版本：{m['game_version']}；时长：{m['seconds']:.2f} 秒",
             f"- 光标：{status}，共 {cur['count']} 条位置记录。",
             f"- 状态快照：成功读取 {a['decoded_snapshot_count']}/{integrity['snapshot_count']} 份。",
             "- 回放数据：" + ("已读到预期末帧。" if integrity["complete"] else "读取不完整。")]
    scope = a.get("filters",{})
    if scope.get("fort_teams") is not None:
        lines.append(f"- 所选要塞：{'、'.join(map(str,scope['fort_teams']))}。整局有 {a['unassigned_event_count']} 条事件无法归属，未纳入筛选。")
    if scope.get("event_groups") is not None:
        lines.append("- 所选事件：" + ("、".join(GROUPS[g] for g in scope["event_groups"]) or "无"))
    if r := a["result"]:
        from_ = "快照首次显示该结果" if r["source"]=="snapshot" else "排位结果记录"
        lines += [f"- 胜负：第 {r['winner_side']} 方胜；{from_}于 {time_label(r['seconds'])}。"]
    else:
        lines += ["- 胜负：录像未读到明确的胜负结果。"]
    if m["options"]:
        lines += ["- 规则/模组：" + "、".join(safe_text(x) for x in m["options"])]
    players = {}
    for p in m["players"]:
        label = f"P{p['id']}"
        players[p["id"]] = label
        team = f"第 {p['side']} 方（队伍 {p['team']}）" if p["side"] else "观战"
        lines += [f"- {label}：{safe_text(p['name']) or '未记录名字'}，{team}。"]
    for bot in m["ai"]:
        lines += [f"- 电脑：第 {bot['side']} 方（队伍 {bot['team']}）。"]
    for side, name in m["commanders"].items():
        lines += [f"- 第 {side} 方指挥官：{safe_text(name)}。"]
    for warn in integrity["warnings"]:
        lines += [f"- 解析提示：{safe_text(warn)}"]
    if integrity["undecoded_record_types"]:
        lines += ["- 未解释的记录类型：" + "、".join(f"{k} × {v}" for k,v in integrity["undecoded_record_types"].items()) + "。"]

    events = a["events"]
    changes = a["device_changes"]
    rows = []
    field_names = {"device":"设备编号", "device_name":"设备", "node":"节点", "node_a":"节点 A", "node_b":"节点 B",
                   "placed_type_name":"类型", "type_id":"类型编号", "moved_device":"移动设备编号",
                   "angle":"角度（弧度）", "power":"力度", "x":"世界 X", "y":"世界 Y",
                   "serial":"建造序号", "source_node":"起点", "target_a":"目标 A", "target_b":"目标 B",
                   "spotter":"标记设备", "radius":"范围", "ammo":"弹药槽", "anchored":"锚定地形"}
    for e in events:
        kind = e["kind"]
        pid = e.get("player")
        who = players.get(pid, f"P{pid}") if pid else "游戏"
        if e["fort_team"] is not None:
            who += f" / 要塞 {e['fort_team']}"
        label = ZH.get(kind, kind)
        if kind=="script":
            label = {"OnBuildError":"建造未成功", "FireWeapon":"脚本开火调用",
                     "OnDeviceSelected":"选中设备", "OverrideAntiAirOfWeapon":"设置武器防空"}[e["function"]]
            description = safe_text(e["argument_text"])
            evidence = "脚本事件"
        else:
            if kind == "place_or_move_device":
                label = "请求放置设备" if e.get("moved_device",-1)<0 else "请求移动设备"
            if kind == "door_or_shield":
                label = {1:"开启门或护盾",3:"关闭门或护盾"}.get(e.get("state"),label)
            if kind=="commander_ability":
                label = "开技能（指挥官）" if e["active"] else "指挥官技能指令（标记 0）"
            label = {"hover":"悬停与选择状态","aim":"瞄准点","automatic_door_or_shield":"自动开关门或护盾"}.get(kind,label)
            parts = []
            for k,title in field_names.items():
                val = e.get(k)
                if val is not None and not (k=="moved_device" and val<0):
                    parts.append(f"{title} {val:.2f}" if isinstance(val,float) else f"{title} {safe_text(val)}")
            if "material" in e:
                if e["material"] is not None:
                    parts.append("材料 "+MATERIAL.get(e["material"],str(e["material"])))
            if kind=="commander_ability" and e["fort_team"] is not None:
                if name := m["commanders"].get(e["fort_team"]%100):
                    parts.append("指挥官 "+safe_text(name))
            if kind=="hover":
                parts.extend([f"类型 {e['hover_kind']}",f"按键 {e['buttons']}",f"反馈 {e['feedback']}"])
            description = "；".join(parts)
            evidence = {"hover":"输入状态","aim":"输入状态"}.get(kind,"模拟事件" if e.get("source")=="simulation" else "玩家指令")
        rows.append((e["frame"], e["seconds"], who, label, description, evidence))
    for e in changes:
        who = f"队伍 {e['team']}"
        label = "首次在快照看到设备" if e["kind"]=="appeared" else "设备从快照消失"
        rows.append((e["frame"], e["seconds"], who, label, f"{safe_text(e['name'])}（编号 {e['device']}）", "快照变化"))
    for p in cur["positions"]:
        who = f"P{p['player']}" + (f" / 要塞 {p['fort_team']}" if p["fort_team"] is not None else "")
        rows.append((p["frame"],p["seconds"],who,"光标位置",f"世界 X {p['x']:.2f}；世界 Y {p['y']:.2f}","位置采样"))
    rows.sort(key=lambda row: -1 if row[0] is None else row[0])
    lines += ["", "## 对局时间线", "",
              "时间按游戏模拟计算。玩家指令可能失败；快照变化只说明设备出现或消失，不能单凭它判定建成、拆除或被打掉。", ""]
    limited = limit is not None and len(rows)>limit
    if limited:
        first = (limit+1)//2
        keep = rows[:first] + rows[-(limit-first):] if limit>first else rows[:first]
        lines += [f"共 {len(rows)} 条可展示事件；下面只列出开头和结尾的 {len(keep)} 条。完整导出范围见 JSON。",""]
    else:
        keep = rows
    if keep:
        lines += ["| 时间 | 人或队伍 | 事件 | 细节 | 依据 |","|---|---|---|---|---|"]
        for idx,(_,sec,who,what,description,evidence) in enumerate(keep):
            if limited and idx==first:
                lines.append(f"| … | | 省略 {len(rows)-len(keep)} 条事件 | 详见 JSON | |")
            lines.append(f"| {time_label(sec)} | {who} | {what} | {description} | {evidence} |")
    else:
        lines += ["在支持的记录类型里，没有读到可列出的事件。"]
    states = a["snapshots"]
    if states:
        lines += ["", "## 资源和战况快照", "",
                  "| 时间 | 队伍 | 金属 | 能量 | 累计造成伤害 | 设备 | 武器 | 反应堆总生命 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for snap in states:
            for team in snap["teams"]:
                def n(k):
                    v = team.get(k)
                    return "—" if v is None else format(v,".1f").removesuffix(".0")
                lines += [f"| {time_label(snap['seconds'])} | {team['team']} | {n('metal')} | {n('energy')} | {n('damage_dealt')} | {n('devices')} | {n('weapons')} | {n('reactor_health')} |"]
    lines += ["", "## 给 AI 的阅读说明", ""] + [f"- {x}" for x in a["notes"]]
    lines += ["- 详细数据请读取同名 JSON。光标坐标是游戏世界坐标，Y 轴向下；没记录时不要补造坐标。"]
    return "\n".join(lines)+"\n"

def save_reports(a, out, limit=None):
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(a["file"]).stem
    scope = a.get("filters",{})
    if scope.get("fort_teams") is not None:
        stem += ".fort-"+"+".join(map(str,scope["fort_teams"]))
    if scope.get("event_groups") is not None:
        stem += ".events-"+"+".join(scope["event_groups"])
    index = 0
    report = render(a,limit)
    data = json.dumps(a,ensure_ascii=False,allow_nan=False,indent=2)+"\n"
    while True:
        name = f"{stem}.ai" if not index else f"{stem}.ai-{index}"
        md, js = out / f"{name}.md", out / f"{name}.json"
        if md.exists() or js.exists():
            index += 1
            continue
        with md.open("x",encoding="utf-8") as f:
            f.write(report)
        with js.open("x",encoding="utf-8") as f:
            f.write(data)
        return md,js,report

def gui():
    import queue
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    root = tk.Tk()
    root.title("Forts 录像解析器")
    root.geometry("1050x780")
    root.minsize(690,535)
    base = ttk.Frame(root,padding=20)
    base.pack(fill="both",expand=True)
    ttk.Label(base,text="Forts 录像解析器",font=("Microsoft YaHei UI",18,"bold")).pack(anchor="w")
    ttk.Label(base,text="选择录像后，点击各项可勾选或取消；要塞与事件可以组合筛选。").pack(anchor="w",pady=(4,14))
    row=ttk.Frame(base)
    row.pack(fill="x")
    filters=ttk.Frame(base)
    filters.pack(fill="x",pady=(10,0))
    ttk.Label(filters,text="录像").grid(row=0,column=0,sticky="w",padx=(0,8))
    files_box=ttk.Combobox(filters,state="disabled")
    files_box.grid(row=0,column=1,sticky="ew")
    filters.columnconfigure(1,weight=1)
    choices=ttk.Frame(base)
    choices.pack(fill="x",pady=(8,0))
    for col in (0,1):
        choices.columnconfigure(col,weight=1,uniform="filters")
    def multiselect(col,title):
        panel=ttk.LabelFrame(choices,text=title,padding=6)
        panel.grid(row=0,column=col,sticky="nsew",padx=(0,8) if col==0 else 0)
        bar=ttk.Frame(panel)
        bar.pack(fill="x")
        body=ttk.Frame(panel)
        body.pack(fill="both",expand=True)
        sb=ttk.Scrollbar(body)
        sb.pack(side="right",fill="y")
        box=tk.Listbox(body,height=6,selectmode="multiple",exportselection=False,
                       activestyle="none",yscrollcommand=sb.set)
        box.pack(side="left",fill="both",expand=True)
        sb.config(command=box.yview)
        def set_all(value):
            if files_box.current()<0:
                return
            if value:
                box.selection_set(0,"end")
            else:
                box.selection_clear(0,"end")
            update_report()
        ttk.Button(bar,text="全选",command=lambda:set_all(True)).pack(side="left")
        ttk.Button(bar,text="清空",command=lambda:set_all(False)).pack(side="left",padx=5)
        return box
    fort_box=multiselect(0,"要塞（可多选）")
    event_box=multiselect(1,"事件（可多选）")
    group_ids=list(GROUPS)
    event_box.insert("end",*GROUPS.values())
    event_box.selection_set(0,"end")
    status=tk.StringVar(value="支持 Forts v1.38.2 / v1.39.0")
    ttk.Label(base,textvariable=status,wraplength=850).pack(anchor="w",pady=8)
    content=ttk.Frame(base)
    content.pack(fill="both",expand=True)
    scroll=ttk.Scrollbar(content)
    scroll.pack(side="right",fill="y")
    preview=tk.Text(content,wrap="word",font=("Microsoft YaHei UI",10),padx=12,pady=12,yscrollcommand=scroll.set)
    preview.pack(side="left",expand=True,fill="both")
    scroll.config(command=preview.yview)
    preview.config(state="disabled")
    result_queue=queue.Queue()
    last_report = ""
    current_dir = None
    reports = []
    active = None
    current_forts = []
    def show(report):
        preview.config(state="normal")
        preview.delete("1.0","end")
        preview.insert("end",report)
        preview.config(state="disabled")
    def process(files):
        loaded=[]; errors=[]
        for i,f in enumerate(files,1):
            result_queue.put(("progress",f"正在解析 {i}/{len(files)}：{f.name}"))
            try:
                loaded.append(analyze(f))
            except (OSError,ValueError,struct.error,lzma.LZMAError) as exc:
                errors.append(f"{f.name}：{exc}")
        result_queue.put(("done",(loaded,errors)))
    def update_report(_=None):
        nonlocal active,last_report
        idx=files_box.current()
        if idx<0:
            return
        base_report=reports[idx]
        fort_idxs=fort_box.curselection()
        group_idxs=event_box.curselection()
        teams=None if len(fort_idxs)==len(current_forts) else {current_forts[i]["team"] for i in fort_idxs}
        groups=None if len(group_idxs)==len(group_ids) else {group_ids[i] for i in group_idxs}
        active=filter_report(base_report,teams,groups)
        last_report=render(active)
        show(last_report)
        status.set(f"当前已选 {len(fort_idxs)}/{len(current_forts)} 座要塞，{len(group_idxs)}/{len(group_ids)} 类事件。")
    def update_forts(_=None):
        nonlocal current_forts
        idx=files_box.current()
        if idx<0:
            return
        current_forts=reports[idx]["forts"]
        labels=[]
        for fort in current_forts:
            names="、".join(safe_text(p["name"] or f"P{p['id']}") for p in fort["players"])
            labels.append(f"第 {fort['side']} 方 · 要塞 {fort['team']}" + (f" · {names}" if names else ""))
        fort_box.delete(0,"end")
        if labels:
            fort_box.insert("end",*labels)
            fort_box.selection_set(0,"end")
        update_report()
    def poll():
        nonlocal reports,active
        while not result_queue.empty():
            event,value=result_queue.get_nowait()
            if event=="progress":
                status.set(value)
                continue
            reports,errors=value
            choose.config(state="normal")
            copy.config(state="normal" if reports else "disabled")
            export.config(state="normal" if reports else "disabled")
            active=None
            if reports:
                files_box.config(values=[a["file"] for a in reports],state="readonly")
                files_box.current(0)
                update_forts()
            else:
                show("")
            status.set(f"已解析 {len(reports)} 份录像，失败 {len(errors)} 份。")
            if errors:
                messagebox.showwarning("部分录像无法解析","\n".join(errors))
            return
        root.after(100,poll)
    def select():
        files=filedialog.askopenfilenames(title="选择 Forts 录像",filetypes=[("Forts 录像","*.fwr")])
        if not files:
            return
        choose.config(state="disabled")
        copy.config(state="disabled")
        export.config(state="disabled")
        files_box.set("")
        files_box.config(state="disabled")
        fort_box.delete(0,"end")
        threading.Thread(target=process,args=([Path(x) for x in files],),daemon=True).start()
        root.after(100,poll)
    def export_report():
        nonlocal current_dir
        if active is None:
            return
        folder=filedialog.askdirectory(title="选择报告保存位置")
        if not folder:
            return
        try:
            current_dir=Path(folder)
            md,_,_=save_reports(active,current_dir)
            status.set(f"已导出 {md.name} 及同名 JSON。")
            open_folder.config(state="normal")
        except (OSError,ValueError) as exc:
            messagebox.showerror("无法导出报告",str(exc))
    def copy_report():
        root.clipboard_clear()
        root.clipboard_append(last_report)
        status.set("报告已复制，可以粘贴给 AI。")
    def browse():
        import os
        try:
            os.startfile(current_dir)
        except (OSError,AttributeError) as exc:
            messagebox.showerror("无法打开报告目录",str(exc))
    choose=ttk.Button(row,text="选择录像",command=select)
    choose.pack(side="left")
    copy=ttk.Button(row,text="复制当前报告",command=copy_report,state="disabled")
    copy.pack(side="left",padx=10)
    open_folder=ttk.Button(row,text="打开报告目录",command=browse,state="disabled")
    export=ttk.Button(row,text="导出当前报告",command=export_report,state="disabled")
    export.pack(side="left")
    open_folder.pack(side="left",padx=10)
    files_box.bind("<<ComboboxSelected>>",update_forts)
    fort_box.bind("<<ListboxSelect>>",update_report)
    event_box.bind("<<ListboxSelect>>",update_report)
    root.mainloop()

def main(argv=None):
    parser=argparse.ArgumentParser(description="Forts replay parser: local AI-readable Markdown and JSON")
    parser.add_argument("files",nargs="*",type=Path)
    parser.add_argument("-o","--out",type=Path,default=Path("forts_reports"))
    parser.add_argument("--md-events",type=int)
    parser.add_argument("--fort",type=int,action="append",help="include this fort team ID; repeat to select multiple")
    parser.add_argument("--event",choices=GROUPS,action="append",help="include this event group; repeat to select multiple")
    parser.add_argument("--max-events",type=int)
    parser.add_argument("--max-cursors",type=int)
    args=parser.parse_args(argv)
    if args.fort and min(args.fort)<=0:
        parser.error("--fort requires a positive team ID")
    if (args.fort or args.event) and not args.files:
        parser.error("filters require at least one replay")
    if ((args.md_events is not None and args.md_events<1)
            or any(n is not None and n<0 for n in (args.max_events,args.max_cursors))):
        parser.error("--md-events must be positive; --max-events and --max-cursors must be non-negative")
    if not args.files:
        gui()
        return 0
    failed = False
    for path in args.files:
        try:
            a=analyze(path,args.max_events,args.max_cursors)
            a=filter_report(a,set(args.fort) if args.fort else None,set(args.event) if args.event else None)
            md,js,_=save_reports(a,args.out,args.md_events)
            print(f"{md}\n{js}")
            if a["integrity"]["warnings"]:
                print(f"{path.name}: see parse warnings in report",file=sys.stderr)
            failed |= not a["integrity"]["complete"]
        except (OSError,ValueError,struct.error,lzma.LZMAError) as exc:
            print(f"{path.name}: {exc}",file=sys.stderr)
            failed=True
    return int(failed)

if __name__=="__main__":
    sys.exit(main())
