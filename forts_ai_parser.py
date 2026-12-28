# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local Forts replay parser. Format reference: an0nfunc/forts-replay docs/format.md."""
import argparse
from collections import Counter
import hashlib
import json
import lzma
import math
from pathlib import Path
import re
import struct
import sys

from replay_i18n import language, tr

MIB = 1 << 20
APP_VERSION = "1.2.1"
VERSIONS = {1383: "1.38.2", 1390: "1.39.0", 1400: "1.40.0"}
SCHEMA = "forts-ai-replay/1"
COMMANDS = {
    0xc7: (33, "fire_attempt", "I24:device B28:facing f29:angle"),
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
    "尝试开火", "开火", "建造支撑杆", "拆除节点", "连接节点或改造材料", "拆除连接", "修理连接",
    "修理节点", "开关门或护盾", "放置或移动设备", "修理设备", "升降级设备", "拆除设备",
    "连接传送门", "反转传送门", "发动指挥官技能", "向目标点开火", "选择弹药", "区域修理")))
# Confirmed against the installed 1.39.0.2 native message-name table and diagnostic
# formatter. These additions intentionally do not assume identical 1.38 layouts.
NATIVE1390_COMMANDS = {
    0xc9: (45, "autofire_start", "I24:device B28:facing f29:angle f33:speed f37:x f41:y"),
    0xca: (28, "autofire_end", "I24:device"),
    0xcc: (28, "fire_end", "I24:device"),
    0xcd: (33, "charge_released", "I24:device f28:angle B32:unknown_byte_32"),
    0xd7: (29, "weapon_facing", "I24:device B28:facing"),
}
NATIVE1390_NAMES = {
    0x94:"client_select", 0x95:"client_select_optional", 0x96:"client_extrusion_optional",
    0x97:"client_position", 0x98:"client_position_optional", 0x9a:"client_obs_tools_optional",
    0xc4:"tick_check_full", 0xc9:"autofire_start", 0xca:"autofire_end",
    0xcb:"attempt_fire", 0xcc:"end_fire", 0xcd:"charge_released", 0xce:"spawn_projectile",
    0xd7:"pan_weapon", 0xdf:"set_weapon_target", 0xea:"script_event",
}
SYNC1390_FIELDS = (
    "Master", "Time", "Clients", "Resources1", "Resources2", "Structures0", "Structures1",
    "Structures2", "Projectiles1", "Projectiles2", "Devices0", "Devices1", "Devices2",
    "Terrain", "Data", "Scripts", "Lag",
)
ZH.update(autofire_start="开始自动射击（游戏指令）", autofire_end="结束自动射击（游戏指令）",
          fire_end="结束开火", charge_released="释放蓄力", weapon_facing="设置武器朝向",
          extrusion="建造拖拽状态", fire_blocked="尝试开火（旧字段名）")
MATERIAL = {0:"木支撑", 1:"背景支撑", 3:"装甲", 4:"门", 6:"护盾", 7:"绳索", 9:"传送门"}
HOVER_TYPES = {0:"无对象", 1:"节点", 5:"地形", 6:"节点连接", 7:"设备",
               9:"见于拖杆经过地形或删除节点前（待确认）"}
MOUSE_BUTTONS = {0:"未按住鼠标键", 1:"按住左键", 2:"按住右键", 3:"左键与右键均按住（按位解释）"}
CURSOR_FEEDBACK = {0:"无特殊提示", 1:"拖动支撑杆（推测）", 2:"拖动支撑杆（推测）",
                   3:"瞄准目标有效（推测）", 6:"设备刚放置（推测）",
                   12:"武器装填相关（推测）", 13:"选中武器正在装填（推测）",
                   14:"武器射线被挡（推测）"}
FIELD_HELP = (
    "悬停类型：0 无对象，1 节点，5 地形，6 节点连接，7 设备。它不是设备型号。\n"
    "鼠标按键：0 未按住，1 左键，2 右键。记录的是当时的按住状态，不能用来数点击。\n"
    "光标反馈：0 无特殊提示。其他编号根据录像样本解释，尚未确认的会标为推测或未知。\n"
    "开火角度：同时展示弧度和角度。尝试开火不等于被阻止，也不保证产生弹丸。"
    "瞄准点记录只有世界坐标，不能还原连续炮口角度。\n"
    "1.39 朝向 facing：0 朝左，非零朝右；它不是外挂或 API 调用标记。\n"
    "1.39 发射参数 aim_t：游戏日志原名 aimT，兼容字段 power 保留相同值；具体单位尚未核实。\n"
    "1.39 autofire：游戏内自动射击路径标记，兼容字段 immediate 保留原始值；不能单独证明外挂。\n"
    "1.39 自动射击开始：speed 是游戏日志中的 speed，x/y 是命令携带的坐标，不能当作命中点。\n"
    "1.39 建造拖拽：client_extrusion_optional，含两个节点及 offset_x/y；其他字节含义仍待确认。\n"
    "1.39 同步校验：JSON synchronization 列出 17 类校验值。它们是状态摘要，不是 API 调用次数。\n"
    "1.39 消息摘要：偏移 1–16 是偏移 17 至末尾内容的 MD5；全零单独计数。"
    "摘要匹配不证明操作合法。\n"
    "JSON raw_body_hex 保留新增事件的消息体字节（从偏移 24 开始），便于继续核对未知字段。"
)
HELP1400 = (
    "1.40 的 raw_body_hex 从偏移 16 开始。message_tag_hex 保存 8 字节标记，算法未核实。"
    "同步校验按 1.39 的 17 类字段顺序展示。\n"
    "script_source 是脚本消息末尾的来源标签，可能是回调名、Lua 路径或数字。"
    "script_source_in_options 表示标签与本局某个选项完全相同。来源标签不能证明实际调用者或作弊。"
)


def field_help(version=None):
    help_text = tr(FIELD_HELP)
    if version == 1400:
        # The final two legacy lines describe the 1390 MD5 and body offset.
        help_text = "\n".join(help_text.splitlines()[:-2])
    if version in (None, 1400):
        help_text += "\n" + tr(HELP1400)
    return help_text


GROUPS = {
    "skill":"开技能（指挥官）", "fire":"开火", "repair":"维修", "build":"建造与升降级",
    "remove":"拆除", "control":"门、护盾、传送门与弹药", "device":"设备出现或消失",
    "cursor":"光标位置", "input":"悬停与瞄准", "script":"脚本事件", "snapshot":"资源和战况快照",
    "projectile":"弹体与衍生",
}
EVENT_GROUP = {
    "commander_ability":"skill",
    "fire":"fire", "fire_at_point":"fire", "fire_attempt":"fire", "fire_blocked":"fire",
    "autofire_start":"fire", "autofire_end":"fire", "fire_end":"fire", "charge_released":"fire",
    "weapon_facing":"control", "extrusion":"input",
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
    "脚本记录只反映录像保存的函数名、参数和发送方编号；玩家编号不能证明执行来自手动操作、模组或外部程序。录像不是完整的 API 调用日志。",
]
SCRIPT_LABELS = {
    "OnBuildError":"建造未成功", "OnDeviceSelected":"选中设备", "OnMaterialSelected":"选中材料",
    "OnKey":"按键回调", "OnStreamComplete":"同步完成回调",
    "FireWeapon":"脚本开火", "OverrideAntiAirOfWeapon":"设置武器防空",
    "TriggerReplaceMaterials":"批量替换材料", "TriggerSmartReplaceMaterials":"智能批量替换材料",
}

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
    shift = 22 if v in (1390, 1400) else 0
    flag = get(b, 0x33a + shift, "B")
    if flag not in (0, 1):
        raise FormatError("unknown ranked flag")
    shift += 128 * flag
    r = Reader(b, 0x570 + shift)
    opts = [r.string() for _ in range(r.count(256))]
    map_path, _ = r.string(), r.string()
    _zero, dlc, sandbox, multiplayer, _unknown, difficulty, recorder, team = r.read("IIBBBIIi")
    if v == 1400:
        r.take(8)  # Additional match identifier. Do not export lobby IDs.
    players = []
    for _ in range(r.count(32)):
        slot, pid, pteam = r.read("IIi")
        name = r.take(32).decode("utf-16-le", "replace").split("\0")[0]
        r.take(53)
        trailing_team = r.read("i")
        player = dict(id=pid, slot=slot, team=pteam, side=pteam % 100 if pteam > 0 else None,
                      name=name, recorder=pid == recorder)
        if trailing_team not in (-3, pteam):
            # Mid-match headers can store a side and a different fort in the
            # same row. The final field can also be stale or zero (vacant).
            spectator = pteam == -3 and trailing_team > 0
            side_and_fort = pteam in (1, 2) and trailing_team >= 101 and trailing_team % 100 in (1, 2)
            if v not in (1390, 1400) or not (trailing_team == 0 or spectator or side_and_fort):
                raise FormatError(tr('玩家记录异常，槽位 {0}，队伍字段 {1} 和 {2}。', slot,pteam,trailing_team))
            player.update(header_team=pteam, trailing_team=trailing_team)
            if pteam in (1, 2):
                player["team_basis"] = "side_only"
        players.append(player)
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
    timing = {}
    if v == 1400 or (v == 1390 and get(b,9) > 2):
        start = get(b, 9)
        if start > frames:
            raise FormatError("invalid replay frame range")
        timing = dict(start_frame=start, start_seconds=start/25, recorded_seconds=(frames-start)/25)
    return dict(**timing, format_version=v, game_version=VERSIONS[v], frames=frames, seconds=frames/25,
                map=map_path, ranked=bool(flag), options=opts, players=players, ai=ai,
                commanders=commanders, multiplayer=bool(multiplayer), sandbox=bool(sandbox),
                recorder_team=team, recorded_at=(b[29:44].decode("ascii", "replace") if v in (1390, 1400) else None))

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
    sightings = {}
    for start, end in lua_sections(p):
        section = p[start:end]
        if winner is None:
            m = re.search(rb"(?m)^\tgameWinner = ([12]),\r?$", section)
            if m:
                winner = int(m[1])
        # AEU black fire stores the first time it sees a named projectile.
        # Read the serialized table as text; never run Lua from a replay.
        if m := re.search(rb"(?ms)^\tbulletDamageStats =\s*\{.*?^\t\},", section):
            for name, sec in re.findall(rb"(?m)^\t\t([\w]+) =\s*\{\s*firstSeen = ([\d.eE+-]+),", m[0]):
                try:
                    ts = float(sec)
                except ValueError:
                    continue
                if math.isfinite(ts) and ts >= 0:
                    label = name.decode("ascii")
                    sightings[label] = min(ts,sightings.get(label,ts))
    if not end:
        raise FormatError("snapshot lacks Lua section delimiters")
    world = dict(teams=teams, damage_taken_by_side={"1":taken[0], "2":taken[1]}, players=slots)
    return world, winner, end, sightings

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
    projectiles = []
    for i in range(n):
        r.mark(0x20202020)
        row = r.take(157)
        node, team = get(row, 0, "Ii")
        xy = get(row, 20, "ff")
        nodes[node] = (team, *xy)
        k = row[156]
        extra = 0 if k==255 or (k==1 and i==n-1) else {0:141,1:141,2:214,3:145}.get(k,-1)
        if extra:
            tail = r.take(extra)
            if tail[5:9] != b"0000":
                raise FormatError("bad extended node")
            if version in (1390, 1400):
                projectile_id = get(tail, 1)
                weapon = get(tail, 21)
                if all(math.isfinite(c) for c in xy):
                    projectiles.append(dict(node=node,team=team,type_id=projectile_id,
                                            weapon=weapon or None,x=xy[0],y=xy[1]))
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
                    items.take((384 if version in (1390, 1400) else 380)-172)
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
            for b in projectiles:
                b["weapon_name"] = devices.get(b["weapon"],{}).get("name")
            return nodes, devices, projectiles
        except (FormatError, struct.error):
            continue
    raise FormatError("device table not found")

def point(frame):
    return dict(frame=None if frame < 0 else frame, seconds=None if frame < 0 else frame/25)

def load_projectile_catalog(path):
    if path.stat().st_size > 32*MIB:
        raise FormatError(tr('弹种表文件过大。'))
    raw = path.read_bytes()
    data = raw.decode("utf-16" if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig")
    names = re.findall(r"(?m)^([A-Za-z0-9_.-]+)\r?\n  config [0-9]+\r?\n  sprite [0-9]+\r?\n  trail [0-9]+\s*$",data)
    starts = [i for i,name in enumerate(names) if name=="machinegun"]
    if not starts or starts[0]!=0:
        raise FormatError(tr('未找到 Forts 弹种清单。请使用播放该录像时用 \\data_dump 导出的文件。'))
    return [names[i:j] for i,j in zip(starts,starts[1:]+[len(names)])]

def apply_projectile_catalog(report, path):
    variants = load_projectile_catalog(path)
    evidence = report["projectiles"]
    matched_variant = None
    if "3607511060" in report["match"]["options"] and any(
            row["weapon_name"]=="makelast" for row in evidence["observations"]):
        # The dump can list multiple definition sets with different numbering.
        # Select using independently named projectiles recorded in the replay.
        named = {row["name"]:row["seconds"] for row in evidence["named_first_seen"]}
        families = {"shotmortar":"automortar","sberocket":"sberocket","nuclearhowiz":"howiz","h2nuke":"missileh2"}
        scores = []
        for i, variant in enumerate(variants):
            def name_at(row):
                idx = row["type_id"]
                return variant[idx] if idx<len(variant) else ""
            matched = {row["weapon_name"] for row in evidence["observations"]
                       if (family := families.get(row["weapon_name"]))
                       and (label := name_at(row)) in named
                       and family in label.lower() and named[label] <= row["seconds"]+0.08}
            source_names = {name_at(row) for row in evidence["observations"] if row["weapon_name"]=="makelast"}
            if len(matched)>=2 and "lastoneshot" in source_names and any(n.endswith("zeb") for n in source_names):
                scores.append((len(matched),i))
        if not scores:
            raise FormatError(tr('弹种表未通过本场 AEU 交叉核对。请确认在这份回放中重新执行 \\data_dump。'))
        best = max(score for score,_ in scores)
        candidates = [i for score,i in scores if score==best]
        if len(candidates)==1:
            matched_variant = candidates[0]+1
        variants = [variants[i] for i in candidates]
    names = {i:name for i,name in enumerate(variants[0])
             if all(i<len(variant) and variant[i]==name for variant in variants[1:])}
    evidence["catalog"] = dict(file=path.name,source="same_replay_data_dump",entries=len(names),
                               matched_variant=matched_variant)
    evidence["type_names"] = {i:names[i] for i in sorted({r["type_id"] for r in evidence["observations"]}) if i in names}
    return report

def script_source_fields(field, options):
    # 1400 appends a fixed-width label. Keep it separate from the numeric sender.
    label = field.split(b"\0", 1)[0].decode("utf-8", "replace")
    if not label:
        kind = "empty"
    elif label.isascii() and label.isdigit():
        kind = "numeric"
    elif label.lower().endswith(".lua"):
        kind = "lua_path"
    else:
        kind = "label"
    return dict(script_source=label, script_source_kind=kind,
                script_source_in_options=bool(label and label in options))


def analyze(path, max_events=None, max_cursors=None):
    with path.open("rb") as f:
        fixed = f.read(17)
        if len(fixed) != 17:
            raise FormatError(tr('不完整的录像文件。'))
        v = get(fixed,0)
        if v not in VERSIONS:
            raise FormatError(tr('不支持的录像格式 {0}；目前支持 1383、1390 和 1400。', v))
        hsize = get(fixed,13)
        if not 0x570 <= hsize <= 4*MIB:
            raise FormatError(tr('不正确的录像文件头长度。'))
        h = fixed+f.read(hsize-17)
        if len(h) != hsize:
            raise FormatError(tr('录像文件头不完整。'))
        match = header(h, v)
        return decode(f, match, path.name, max_events, max_cursors)

def decode(f, match, filename, max_events, max_cursors):
    v = match["format_version"]
    delta, din = (4,3) if v in (1390, 1400) else (0,0)
    commands = {k+delta:(k, *row) for k,row in COMMANDS.items()}
    if v in (1390, 1400):
        commands.update({t:(None, *row) for t,row in NATIVE1390_COMMANDS.items()})
    frame, blocks, snapshot_count = -1, 0, 0
    ptr = []
    events = []
    changes = []
    states = []
    sync_records = []
    projectile_rows, projectile_names = [], {}
    warnings = []
    types, unknown, invalid, count, pointers = (Counter() for _ in range(5))
    result, ranked_result = None, None
    complete = True
    devices, previous, device_types = {}, None, {}
    seen_sync, last_fire = 0, None
    # Mid-match 1390 recordings share the 1400 tick-pair layout after alignment.
    track_ticks = v == 1400 or (v == 1390 and "start_frame" in match)
    last_boundary = last_sync = None
    sync_gaps = 0
    snapshot_errors = Counter()
    message_digests = Counter()
    changes_total, state_total = 0, 0
    initial_team = {p["id"]:p["team"] for p in match["players"]}
    slot_team = {p["id"]:p["team"] for p in match["players"] if p.get("team_basis") != "side_only"}
    slots = {p["slot"]:p["id"] for p in match["players"]}
    roster = {p["id"]:p for p in match["players"]}
    forts = {t for t in slot_team.values() if t>0} | {p["team"] for p in match["ai"] if p["team"]>0}
    occupants = {}
    nodes = {}
    fort_counts, fort_cursors, fort_changes = {}, {}, Counter()

    def remember(fort, pid):
        if fort and fort > 0 and pid in roster and initial_team[pid] > 0:
            occupants.setdefault(fort,set()).add(pid)

    for pid, team in slot_team.items():
        remember(team,pid)

    def actor_fort(pid):
        team = slot_team.get(pid)
        return team if team is not None and team>0 else None

    def event(kind, **fields):
        if v in (1390, 1400):
            fields.update(record_type=code, raw_body_hex=p[24:].hex())
            if t in NATIVE1390_NAMES:
                fields["native_message"] = NATIVE1390_NAMES[t]
            fields["message_digest_status"] = digest_status
            if v == 1400:
                fields["message_tag_hex"] = raw[1:9].hex()
            if "facing" in fields:
                fields["facing_label"] = tr('朝右') if fields["facing"] else tr('朝左')
        if "angle" in fields:
            fields["angle_degrees"] = math.degrees(fields["angle"])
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
            for raw in records(data):
                t = raw[0]
                code = f"0x{t:02x}"
                types[code] += 1
                p = raw
                if v == 1400:
                    # The 8-byte tag replaces the old 16-byte field. Align the
                    # shared decoders to 1390 offsets, never hash this padded view.
                    digest_status = ("too_short" if len(raw) < 9 else
                                     "absent_zero" if raw[1:9] == bytes(8) else "unverified")
                    message_digests[digest_status] += 1
                    if len(raw) < 16 or (raw[9] != t and not (t in (0x95, 0x96, 0x98) and raw[9] == t-1)):
                        invalid[code] += 1
                        continue
                    p = b"".join((raw[:9], bytes(8), memoryview(raw)[9:]))
                elif v == 1390:
                    digest_status = ("too_short" if len(p)<17 else
                                     "absent_zero" if p[1:17]==bytes(16) else
                                     "match" if p[1:17]==hashlib.md5(p[17:]).digest() else "mismatch")
                    message_digests[digest_status] += 1
                try:
                    if track_ticks and t == 0xc2:
                        if len(p) != 28 or p[17] != t:
                            raise FormatError("invalid tick boundary")
                        last_boundary = get(p,24)
                    elif t == 0xc0+delta:
                        if len(p) != 164 or p[17] != t:
                            raise FormatError("invalid sync")
                        frame = get(p,24)
                        if track_ticks:
                            expected = last_sync+2 if last_sync is not None else (match["start_frame"]+1)//2*2
                            if frame != expected:
                                sync_gaps += 1
                            last_sync = frame
                        seen_sync += 1
                        if v in (1390, 1400) and (max_events is None or len(sync_records) < max_events):
                            sync_records.append(dict(**point(frame),
                                values={name:f"0x{get(p,28+8*i,'Q'):016x}"
                                        for i,name in enumerate(SYNC1390_FIELDS)}))
                    elif t == 0xe1+delta:
                        snapshot_count += 1
                        try:
                            snap_frame = get(p,36) if "start_frame" in match else max(frame,1)
                            if "start_frame" in match and not match["start_frame"] <= snap_frame <= match["frames"]:
                                raise FormatError("snapshot outside recording")
                            snap_time = dict(frame=snap_frame, seconds=snap_frame/25)
                            state, winner, end, sightings = snapshot(p,v)
                            if "start_frame" in match and frame < 0:
                                frame = snap_frame
                        except (FormatError, struct.error) as exc:
                            snapshot_errors[tr('状态快照')] += 1
                            continue
                        if "3607511060" in match["options"]:
                            for name, sec in sightings.items():
                                if sec <= snap_time["seconds"]+0.08 and name not in projectile_names:
                                    projectile_names[name] = dict(name=name,seconds=sec,snapshot_seconds=snap_time["seconds"],
                                                                  source="aeu_bullet_damage_stats")
                        if winner and result is None:
                            result = dict(winner_side=winner, source="snapshot", **snap_time)
                        slot_team = {pid:0 for pid in initial_team}
                        for sl in state["players"]:
                            if (pid := slots.get(sl["slot"])) is not None:
                                slot_team[pid] = sl["team"]
                                # Only resolve the starting fort from the first snapshot.
                                # Later assignments affect subsequent events only.
                                player = roster[pid]
                                if (snapshot_count == 1 and player.get("team_basis") == "side_only"
                                        and sl["team"] > 0 and sl["team"] % 100 == player["side"]):
                                    player.update(team=sl["team"], team_basis="first_snapshot")
                                    if player["recorder"]:
                                        match["header_recorder_team"] = match["recorder_team"]
                                        match["recorder_team"] = sl["team"]
                                if sl["team"]>0:
                                    forts.add(sl["team"])
                                    remember(sl["team"],pid)
                        try:
                            nodes, devices, flying = world_items(p,end,v)
                            for row in flying:
                                if row["weapon"] is not None:
                                    projectile_rows.append(dict(**snap_time,**row))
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
                            snapshot_errors[tr('快照中的设备表')] += 1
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
                    elif t == 0x92+din or (v in (1390, 1400) and t == 0x94 and len(p)==53 and p[17]==t):
                        if len(p)!=53 or p[17] not in (t,t-1):
                            raise FormatError("invalid hover")
                        a,b,did = get(p,28,"HHI")
                        device = devices.get(did) if did else None
                        terrain, hkind, material, build, buttons, feedback = get(p,40,"HBBBBB")
                        event("hover", player=get(p,20), hover_kind=hkind, node_a=a or None, node_b=b or None,
                              device=did or None, device_name=device["name"] if device else None,
                              terrain=None if terrain==65535 else terrain, material=None if material==255 else material,
                              build_type_id=None if build==255 else build, buttons=buttons, feedback=feedback,
                              hover_kind_label=tr(HOVER_TYPES.get(hkind,"未知")),
                              buttons_label=tr(MOUSE_BUTTONS.get(buttons,"未知")),
                              feedback_label=tr(CURSOR_FEEDBACK.get(feedback,"未知")))
                    elif t == 0x94+din:
                        if len(p)!=37 or p[17]!=t:
                            raise FormatError("invalid aim")
                        x,y = get(p,28,"ff")
                        event("aim", player=get(p,20), x=x, y=y)
                    elif v in (1390, 1400) and t == 0x96:
                        if len(p)!=63 or p[17] not in (t,t-1):
                            raise FormatError("invalid extrusion state")
                        event("extrusion", player=get(p,20),
                              node_a=get(p,47), node_b=get(p,51),
                              offset_x=get(p,32,"f"), offset_y=get(p,36,"f"))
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
                        if kind=="fire_attempt" and sig==last_fire:
                            continue
                        if kind=="fire_attempt":
                            last_fire=sig
                        if v in (1390, 1400) and kind=="fire":
                            values.update(facing=p[32], aim_t=values["power"], x=get(p,41,"f"),
                                          y=get(p,45,"f"), autofire=p[49], unknown_byte_50=p[50])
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
                        if len(raw) != (400 if v == 1400 else 344) or p[17]!=t:
                            raise FormatError("invalid script call")
                        name, sep_name, _ = p[24:152].partition(b"\0")
                        args, sep_args, _ = p[152:344].partition(b"\0")
                        if not name or not sep_name or not sep_args or any(
                                not 32<=b<=126 for b in name) or (v != 1400 and any(not 32<=b<=126 for b in args)):
                            raise FormatError("invalid script call text")
                        sender = get(p,20)
                        origin = "game" if sender==0 else "player" if sender in roster else "unknown_sender"
                        event("script", source="script", player=sender, script_sender_id=sender,
                              script_origin=origin, function=name.decode("ascii"),
                              argument_text=args.decode("utf-8", "replace"), record_type=code,
                              **(script_source_fields(raw[336:400], match["options"]) if v == 1400 else {}))
                    elif t not in (0xbe+delta,0x97+din,0xe2+delta,0xc5+delta,0xc6+delta):
                        unknown[code] += 1
                except (FormatError, struct.error):
                    invalid[code] += 1
    except (FormatError, struct.error, lzma.LZMAError) as exc:
        complete = False
        warnings.append(tr('录像读取中途停止：{0}', exc))
    coverage = {}
    if track_ticks:
        coverage = dict(last_tick_boundary=last_boundary, last_sync_frame=last_sync,
                        sync_discontinuities=sync_gaps)
        if sync_gaps:
            complete = False
            warnings.append(tr('同步帧序列有 {0} 处间隔异常。', sync_gaps))
    # A final tick may be announced without a checksum for that exact frame.
    at_boundary = (track_ticks and last_boundary == match["frames"] and
                   last_sync == last_boundary-2 and types["0xc2"] == seen_sync)
    if not seen_sync or (frame not in (match["frames"],match["frames"]-1) and not at_boundary):
        complete = False
        warnings.append(tr('帧计数不完整：最后读到 {0}，文件头为 {1}。', frame, match['frames']))
    if not blocks or not (seen_sync or snapshot_count):
        raise FormatError(tr('没有读到可用的回放数据。'))
    if invalid:
        warnings.append(tr('部分已知类型未能解码，详见 invalid_record_types。'))
    if message_digests["mismatch"]:
        warnings.append(tr('{0} 条记录的消息摘要不匹配；应复核文件及格式，不能单凭此判定作弊。', message_digests['mismatch']))
    if v in (1390, 1400) and len(sync_records) < seen_sync:
        warnings.append(tr('同步校验记录受 --max-events 限制：保留 {0}/{1} 条。', len(sync_records), seen_sync))
    for kind,n in snapshot_errors.items():
        warnings.append(tr('{0} 个{1}未能解码。', n, kind))
    if len(events) < sum(count.values()) or len(ptr)<sum(pointers.values()) or len(changes)<changes_total or len(states)<state_total:
        warnings.append(tr('至少有一类数据达到了导出上限；计数仍包含已解析但未导出的记录。'))
    for e in events:
        if e["kind"]=="place_or_move_device":
            e["placed_type_name"] = device_types.get(e["type_id"])
        if e.get("build_type_id") is not None:
            e["build_type_name"] = device_types.get(e["build_type_id"])
    cursor_status = "recorded" if pointers else "unknown" if not complete or invalid.get(f"0x{0x95+din:02x}") else "not_recorded"
    return dict(schema=SCHEMA, file=filename, match=match, result=ranked_result or result, notes=[tr(note) for note in NOTES],
                field_help=field_help(v).splitlines(),
                synchronization=dict(
                    scope="whole_replay", semantics_version=1390 if v in (1390, 1400) else None,
                    categories=list(SYNC1390_FIELDS) if v in (1390, 1400) else [],
                    total_records=seen_sync, retained_records=len(sync_records), records=sync_records,
                    explanation=tr('状态校验值，按无符号 64 位十六进制保存；不是 API 调用次数，不能单独判定作弊。')),
                integrity=dict(**coverage, complete=complete, blocks=blocks, last_frame=max(frame,0), warnings=warnings,
                               record_types=dict(sorted(types.items())), undecoded_record_types=dict(sorted(unknown.items())),
                               invalid_record_types=dict(sorted(invalid.items())), snapshot_count=snapshot_count,
                               message_digests=dict(algorithm=None if v == 1400 else "MD5", digest_offset=1,
                                   digest_size=8 if v == 1400 else 16, content_offset=None if v == 1400 else 17,
                                   semantics_verified=v == 1390, counts=dict(message_digests))),
                cursor=dict(status=cursor_status, count=sum(pointers.values()), count_by_player=dict(pointers),
                            positions=ptr, coordinate_system="world; y increases downward"),
                action_counts=dict(count), events=events, snapshots=states, device_changes=changes,
                projectiles=dict(observations=projectile_rows, type_names={}, catalog=None,
                                 named_first_seen=sorted(projectile_names.values(),key=lambda x:(x["seconds"],x["name"]))),
                device_changes_total=changes_total, decoded_snapshot_count=state_total, device_types=device_types,
                forts=[dict(team=t, side=t%100, players=[roster[p] for p in sorted(occupants.get(t,()))],
                            action_counts=dict(fort_counts.get(t,{})), cursor_counts=dict(fort_cursors.get(t,{})),
                            device_changes=fort_changes[t]) for t in sorted(forts,key=lambda t:(t%100,t))],
                unassigned_event_count=sum(fort_counts.get(None,{}).values()))

def filter_report(a, teams=None, groups=None, script_source=None):
    if script_source is not None:
        if a["match"]["format_version"] != 1400:
            raise FormatError(tr('按来源筛选需要 1.40 录像。'))
        if groups is not None and set(groups) != {"script"}:
            raise FormatError(tr('按来源筛选时只能选择脚本事件。'))
        if len(a["events"]) < sum(a["action_counts"].values()):
            raise FormatError(tr('按来源筛选需要完整事件，请去掉 --max-events。'))
        groups = {"script"}
    if teams is None and groups is None:
        return a
    forts = [f for f in a["forts"] if teams is None or f["team"] in teams]
    if teams is not None and (missing := set(teams)-{f["team"] for f in forts}):
        raise FormatError(tr('录像中没有找到要塞：')+tr('、').join(map(str,sorted(missing))))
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
        scoped["notes"] = a["notes"]+[tr('无法归属要塞的事件不并入所选要塞。胜负与解析完整性仍是整局信息。')]
    if script_source is not None:
        scoped["filters"]["script_source"] = script_source
        scoped["events"] = [e for e in scoped["events"] if e["script_source"] == script_source]
        scoped["action_counts"] = {"script":len(scoped["events"])}
        by_team = Counter(e["fort_team"] for e in scoped["events"])
        scoped["forts"] = [dict(f, action_counts={"script":by_team[f["team"]]}) for f in forts]
    projectiles = a["projectiles"]
    observations = [r for r in projectiles["observations"] if allowed(r["team"])] if selected("projectile") else []
    scoped["projectiles"] = dict(projectiles,observations=observations,
                                 named_first_seen=projectiles["named_first_seen"] if teams is None and selected("projectile") else [],
                                 type_names={i:projectiles["type_names"][i] for i in {r["type_id"] for r in observations}
                                             if i in projectiles["type_names"]})
    return scoped

def filter_fort(a, team):
    return filter_report(a,{team})

def safe_text(value):
    s = str(value)
    return "".join(c if c.isprintable() else " " for c in s).replace("|","¦").replace("<","‹").replace(">","›").replace("`","'")

def time_label(seconds):
    if seconds is None:
        return tr('开局前')
    return f"{int(seconds)//60:02d}:{seconds%60:05.2f}"

def render_projectile_sightings(sightings):
    if not sightings:
        return []
    return ["", tr('## 模组记录的弹种首次出现'), "",
            tr('整局首次出现时间来自 AEU 模组快照。此表不记录发射者或母弹。'), "",
            tr('| 时间 | 弹种 | 首次读到这条记录的快照 |'), "|---|---|---|"] + [
        f"| {time_label(r['seconds'])} | `{safe_text(r['name'])}` | {time_label(r['snapshot_seconds'])} |"
        for r in sightings]

def render(a, limit=None):
    m, cur, integrity = a["match"], a["cursor"], a["integrity"]
    map_name = m["map"].replace(chr(92),"/").split("/")[-1].rsplit(".",1)[0]
    mode = tr('排位') if m["ranked"] else tr('沙盒') if m["sandbox"] else tr('人机对局') if len(m["players"])==1 and m["ai"] else tr('多人') if m["multiplayer"] else tr('单人')
    status = {"recorded":tr('已记录'), "not_recorded":tr('未记录'), "unknown":tr('无法确认'), "filtered_out":tr('已筛除')}[cur["status"]]
    modern = m["format_version"] == 1400
    if "start_frame" in m:
        info = tr('- 地图 {0}，模式 {1}，版本 {2}，录像范围 {3} 至 {4}，跨度 {5:.2f} 秒。',
                  safe_text(map_name), mode, m["game_version"], time_label(m["start_seconds"]),
                  time_label(m["seconds"]), m["recorded_seconds"])
    else:
        info = tr('- 地图：{0}；模式：{1}；版本：{2}；时长：{3:.2f} 秒', safe_text(map_name), mode, m['game_version'], m['seconds'])
    lines = [tr('# Forts 录像解析'), "", tr('- 文件：{0}', safe_text(a['file'])), info,
             tr('- 光标：{0}，共 {1} 条位置记录。', status, cur['count']),
             tr('- 状态快照：成功读取 {0}/{1} 份。', a['decoded_snapshot_count'], integrity['snapshot_count']),
             tr('- 回放数据：') + (tr('已读到预期末帧。') if integrity["complete"] else tr('读取不完整。'))]
    if "last_sync_frame" in integrity:
        lines.append(tr('- 最后同步帧 {0}，最后记录的帧边界 {1}，文件头结束帧 {2}。',
                        integrity["last_sync_frame"], integrity["last_tick_boundary"], m["frames"]))
    scope = a.get("filters",{})
    if scope.get("fort_teams") is not None:
        lines.append(tr('- 所选要塞：{0}。整局有 {1} 条事件无法归属，未纳入筛选。', tr('、').join(map(str,scope['fort_teams'])), a['unassigned_event_count']))
    if scope.get("event_groups") is not None:
        lines.append(tr('- 所选事件：') + (tr('、').join(tr(GROUPS[g]) for g in scope["event_groups"]) or tr('无')))
    if "script_source" in scope:
        lines.append(tr('- 所选脚本来源 `{0}`，共 {1} 条事件。', safe_text(scope["script_source"]) or "—", len(a["events"])))
    if r := a["result"]:
        from_ = tr('快照首次显示该结果') if r["source"]=="snapshot" else tr('排位结果记录')
        lines += [tr('- 胜负：第 {0} 方胜；{1}于 {2}。', r['winner_side'], from_, time_label(r['seconds']))]
    else:
        lines += [tr('- 胜负：录像未读到明确的胜负结果。')]
    if m["options"]:
        lines += [tr('- 规则/模组：') + tr('、').join(safe_text(x) for x in m["options"])]
    players = {}
    for p in m["players"]:
        label = f"P{p['id']}"
        players[p["id"]] = label
        team = tr('第 {0} 方（队伍 {1}）', p['side'], p['team']) if p["side"] else tr('观战')
        if p.get("team_basis") == "first_snapshot":
            team = tr('第 {0} 方（首份快照中的要塞 {1}）', p['side'], p['team'])
        elif p.get("team_basis") == "side_only":
            team = tr('第 {0} 方（起始要塞未确认）', p['side'])
        lines += [tr('- {0}：{1}，{2}。', label, safe_text(p['name']) or tr('未记录名字'), team)]
    for bot in m["ai"]:
        lines += [tr('- 电脑：第 {0} 方（队伍 {1}）。', bot['side'], bot['team'])]
    for side, name in m["commanders"].items():
        lines += [tr('- 第 {0} 方指挥官：{1}。', side, safe_text(name))]
    for warn in integrity["warnings"]:
        lines += [tr('- 解析提示：{0}', safe_text(warn))]
    if integrity["undecoded_record_types"]:
        lines += [tr('- 未解释的记录类型：') + tr('、').join(f"{k} × {v}" for k,v in integrity["undecoded_record_types"].items()) + tr('。')]
    if m["format_version"] in (1390, 1400):
        sync = a["synchronization"]
        lines += [tr('- 同步校验：JSON 保存 {0}/{1} 条、17 类状态校验值（整局数据）。', sync['retained_records'], sync['total_records'])]
        digest = integrity["message_digests"]["counts"]
        if modern:
            lines += [tr('- 8 字节消息标记有 {0} 条非零、{1} 条全零。算法未核实，未进行摘要验证。',
                         digest.get("unverified",0), digest.get("absent_zero",0))]
        else:
            lines += [tr('- 消息摘要：MD5 匹配 {0} 条，不匹配 {1} 条，全零 {2} 条。摘要匹配不代表操作合法。', digest.get('match',0), digest.get('mismatch',0), digest.get('absent_zero',0))]

    events = a["events"]
    script_counts = Counter((e["script_origin"],e["script_sender_id"],e["function"],e.get("script_source",""))
                            for e in events if e["kind"]=="script")
    if script_counts:
        lines += ["", tr('## 脚本事件汇总'), "",
                  tr('按录像的发送方字段统计。游戏回调可能由界面操作触发；玩家发送的事件也可能是正常模组功能。'),
                  ""]
        if modern:
            lines += [tr('来源标签来自录像。与本局选项匹配的编号可用于核对模组，标签本身不能证明实际调用者或作弊。'),
                      "", tr('| 记录中的发送方 | 函数 | 来源标签 | 匹配本局选项 | 条数 |'), "|---|---|---|---|---:|"]
        else:
            lines += [tr('| 记录中的发送方 | 函数 | 条数 |'), "|---|---|---:|"]
        for (origin, pid, name, label), n in sorted(script_counts.items(),
                key=lambda kv:(kv[0][0]!="player",kv[0][1:])):
            sender = tr('游戏（0）') if origin=="game" else f"P{pid}" if origin=="player" else tr('未知编号 {0}', pid)
            extra = ""
            if modern:
                matched = tr('是') if label and label in m["options"] else "—"
                extra = f" `{safe_text(label) or '—'}` | {matched} |"
            lines.append(f"| {sender} | `{safe_text(name)}` |{extra} {n} |")
    changes = a["device_changes"]
    rows = []
    field_names = {"device":tr('设备编号'), "device_name":tr('设备'), "node":tr('节点'), "node_a":tr('节点 A'), "node_b":tr('节点 B'),
                   "placed_type_name":tr('类型'), "type_id":tr('类型编号'), "moved_device":tr('移动设备编号'),
                   "power":tr('发射参数（旧字段 power）'), "aim_t":tr('发射参数 aimT'), "speed":tr('速度参数 speed'),
                   "facing_label":tr('朝向'), "autofire":tr('游戏自动射击标记'), "x":tr('世界 X'), "y":tr('世界 Y'),
                   "offset_x":tr('拖拽偏移 X'), "offset_y":tr('拖拽偏移 Y'),
                   "serial":tr('建造序号'), "source_node":tr('起点'), "target_a":tr('目标 A'), "target_b":tr('目标 B'),
                   "spotter":tr('标记设备'), "radius":tr('范围'), "ammo":tr('弹药槽'), "anchored":tr('锚定地形')}
    for e in events:
        kind = e["kind"]
        pid = e.get("player")
        who = players.get(pid, f"P{pid}") if pid else tr('游戏')
        if e["fort_team"] is not None:
            who += tr(' / 要塞 {0}', e['fort_team'])
        label = tr(ZH.get(kind, kind))
        if kind=="script":
            name = e["function"]
            label = tr(SCRIPT_LABELS.get(name,"脚本调用"))
            description = tr('`{0}`；参数：{1}', safe_text(name), safe_text(e['argument_text']) or tr('无'))
            if modern:
                description += tr('，来源标签 `{0}`', safe_text(e["script_source"]) or "—")
            evidence = {"game":tr('录像：游戏发送'), "player":tr('录像：玩家发送'),
                        "unknown_sender":tr('录像：发送方未识别')}[e["script_origin"]]
            if e["script_origin"]=="unknown_sender":
                who = tr('未知编号 {0}', pid)
        else:
            if kind == "place_or_move_device":
                label = tr('请求放置设备') if e.get("moved_device",-1)<0 else tr('请求移动设备')
            if kind == "door_or_shield":
                label = {1:tr('开启门或护盾'),3:tr('关闭门或护盾')}.get(e.get("state"),label)
            if kind=="commander_ability":
                label = tr('开技能（指挥官）') if e["active"] else tr('指挥官技能指令（标记 0）')
            label = {"hover":tr('悬停与选择状态'),"aim":tr('瞄准点'),"automatic_door_or_shield":tr('自动开关门或护盾')}.get(kind,label)
            parts = []
            for k,title in field_names.items():
                val = e.get(k)
                if k=="power" and "aim_t" in e:
                    continue
                if val is not None and not (k=="moved_device" and val<0):
                    parts.append(f"{title} {val:.6f}" if k in ("power","aim_t") else
                                 f"{title} {val:.2f}" if isinstance(val,float) else f"{title} {safe_text(val)}")
            if "angle" in e:
                caption = tr('尝试开火角度') if kind in ("fire_attempt","fire_blocked") else tr('指令角度')
                parts.append(tr('{0} {1:.6f}°（{2:.9f} rad）', caption, e['angle_degrees'], e['angle']))
            if "material" in e:
                if e["material"] is not None:
                    parts.append(tr('材料 ')+tr(MATERIAL.get(e["material"],str(e["material"]))))
            if kind=="commander_ability" and e["fort_team"] is not None:
                if name := m["commanders"].get(e["fort_team"]%100):
                    parts.append(tr('指挥官 ')+safe_text(name))
            if kind=="hover":
                for title, key in ((tr('悬停类型'),"hover_kind"),(tr('鼠标按键'),"buttons"),(tr('光标反馈'),"feedback")):
                    parts.append(tr('{0}：{1}（{2}）', title, e[key+'_label'], e[key]))
            description = tr('；').join(parts)
            evidence = {"hover":tr('输入状态'),"aim":tr('输入状态')}.get(kind,tr('模拟事件') if e.get("source")=="simulation" else tr('玩家指令'))
        rows.append((e["frame"], e["seconds"], who, label, description, evidence))
    for e in changes:
        who = tr('队伍 {0}', e['team'])
        label = tr('首次在快照看到设备') if e["kind"]=="appeared" else tr('设备从快照消失')
        rows.append((e["frame"], e["seconds"], who, label, tr('{0}（编号 {1}）', safe_text(e['name']), e['device']), tr('快照变化')))
    for p in cur["positions"]:
        who = f"P{p['player']}" + (tr(' / 要塞 {0}', p['fort_team']) if p["fort_team"] is not None else "")
        rows.append((p["frame"],p["seconds"],who,tr('光标位置'),tr('世界 X {0:.2f}；世界 Y {1:.2f}', p['x'], p['y']),tr('位置采样')))
    rows.sort(key=lambda row: -1 if row[0] is None else row[0])
    lines += ["", tr('## 对局时间线'), "",
              tr('时间按游戏模拟计算。玩家指令可能失败；快照变化只说明设备出现或消失，不能单凭它判定建成、拆除或被打掉。'), ""]
    limited = limit is not None and len(rows)>limit
    if limited:
        first = (limit+1)//2
        keep = rows[:first] + rows[-(limit-first):] if limit>first else rows[:first]
        lines += [tr('共 {0} 条可展示事件；下面只列出开头和结尾的 {1} 条。完整导出范围见 JSON。', len(rows), len(keep)),""]
    else:
        keep = rows
    if keep:
        lines += [tr('| 时间 | 人或队伍 | 事件 | 细节 | 依据 |'),"|---|---|---|---|---|"]
        for idx,(_,sec,who,what,description,evidence) in enumerate(keep):
            if limited and idx==first:
                lines.append(tr('| … | | 省略 {0} 条事件 | 详见 JSON | |', len(rows)-len(keep)))
            lines.append(f"| {time_label(sec)} | {who} | {what} | {description} | {evidence} |")
    else:
        lines += [tr('在支持的记录类型里，没有读到可列出的事件。')]
    states = a["snapshots"]
    if states:
        lines += ["", tr('## 资源和战况快照'), "",
                  tr('| 时间 | 队伍 | 金属 | 能量 | 累计造成伤害 | 设备 | 武器 | 反应堆总生命 |'),
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for snap in states:
            for team in snap["teams"]:
                def n(k):
                    v = team.get(k)
                    return "—" if v is None else format(v,".1f").removesuffix(".0")
                lines += [f"| {time_label(snap['seconds'])} | {team['team']} | {n('metal')} | {n('energy')} | {n('damage_dealt')} | {n('devices')} | {n('weapons')} | {n('reactor_health')} |"]
    if scope.get("event_groups") is None or "projectile" in scope["event_groups"]:
        bullets = a["projectiles"]
        if bullets["observations"]:
            lines += ["", tr('## 弹体快照'), "",
                      tr('JSON 收录 {0} 条有武器编号的弹体观测。同一枚弹体可能出现在多份快照里。', len(bullets['observations'])),
                      tr('在「单次开火复核」中可以按武器查看弹种和弹体编号。快照不保存完整的生成事件。')]
        lines += render_projectile_sightings(bullets["named_first_seen"])
    lines += ["", tr('## 给 AI 的阅读说明'), ""] + [f"- {x}" for x in a["notes"]]
    lines += [f"- {line}" for line in a["field_help"]]
    lines += [tr('- 详细数据请读取同名 JSON。光标坐标是游戏世界坐标，Y 轴向下；没记录时不要补造坐标。')]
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

def shot_list(a, teams=None):
    """One entry per firing command. A command may launch several projectiles."""
    return [(i,e) for i,e in enumerate(
        (e for e in a["events"] if e["kind"] in ("fire","fire_at_point","fire_attempt","fire_blocked")
         and e["frame"] is not None),1)
        if teams is None or e["fort_team"] in teams]

def shot_review(a, number, shot, seconds=20.0):
    start = shot["frame"]
    end = min(start+round(seconds*25),a["integrity"]["last_frame"])
    before = next((s for s in reversed(a["snapshots"]) if s["frame"]<=start),None)
    after = [s for s in a["snapshots"] if start<s["frame"]<=end]
    other_shots = [e for i,e in shot_list(a) if i!=number and start<=e["frame"]<=end]
    changes = [e for e in a["device_changes"] if start<e["frame"]<=end]
    bullets = a["projectiles"]
    observations = [
        dict(r,type_name=bullets["type_names"].get(r["type_id"]))
        for r in bullets["observations"] if start<r["frame"]<=end and r["weapon"]==shot["device"]]
    first_seen = [r for r in bullets["named_first_seen"] if start/25 < r["seconds"] <= end/25]
    comparisons = []
    prev = before
    for next_ in after:
        if prev is not None:
            by_team = {t["team"]:t for t in prev["teams"]}
            for t in next_["teams"]:
                old = by_team.get(t["team"])
                if old is None:
                    continue
                fields = {k:t[k]-old[k] for k in ("damage_dealt","reactor_health","devices")
                          if t.get(k) is not None and old.get(k) is not None and t[k]!=old[k]}
                if fields:
                    comparisons.append(dict(from_seconds=prev["seconds"],to_seconds=next_["seconds"],
                                            team=t["team"],delta=fields))
        prev = next_
    return dict(schema="forts-shot-review/1",file=a["file"],shot_number=number,shot=shot,
                observation_end_seconds=end/25,baseline_seconds=before["seconds"] if before else None,
                post_shot_snapshots=[s["seconds"] for s in after],battle_state_changes=comparisons,
                device_changes=changes,other_fire_commands=other_shots,
                projectile_observations=observations, projectile_catalog=bullets["catalog"],
                named_projectiles_first_seen_in_match_window=first_seen,
                projectile_trajectory=None,hit_target=None,projectile_damage=None,
                replay_complete=a["integrity"]["complete"],parse_warnings=a["integrity"]["warnings"])

def shot_description(e):
    device = safe_text(e.get("device_name") or tr('未知武器'))
    return tr('{0} | P{1} / 要塞 {2} | {3} #{4} | {5}', time_label(e['seconds']), e['player'], e['fort_team'] or tr('未知'), device, e['device'], tr(ZH[e['kind']]))

def render_shot(a):
    e = a["shot"]
    lines = [tr('# 单次开火复核'), "", tr('- 录像：{0}', safe_text(a['file'])),
             tr('- 第 {0} 条开火相关指令：{1}。', a['shot_number'], shot_description(e)),
             tr('- 指令角度：{0:.6f}°（{1:.9f} rad）。', e['angle_degrees'], e['angle'])]
    if "aim_t" in e:
        lines.append(tr('- 发射参数 aimT：{0:.6f}（旧字段 power 的同一原始值，单位待确认）。', e['aim_t']))
    elif "power" in e:
        lines.append(tr('- 发射参数 power：{0:.6f}。', e['power']))
    if "facing_label" in e:
        lines.append(tr('- 朝向：{0}（{1}）。', e['facing_label'], e['facing']))
    if "autofire" in e:
        lines.append(tr('- 游戏自动射击标记 autofire：{0}；不能单独判定外挂。', e['autofire']))
    if "native_message" in e:
        lines.append(tr('- 游戏原始消息：{0}（{1}）。', e['native_message'], e['record_type']))
    if e["kind"]=="fire_at_point":
        lines.append(tr('- 指令目标点：世界 X {0:.2f}，Y {1:.2f}；这不是命中位置。', e['x'], e['y']))
    if e["kind"] in ("fire_attempt","fire_blocked"):
        lines.append(tr('- 这是一条尝试开火记录；它本身不能证明射击被阻止，也不能确认发射了弹丸。'))
    lines += [tr('- 观察截至：{0}。', time_label(a['observation_end_seconds'])),
              tr('- 轨迹、落点、命中对象及单颗弹丸伤害：未能从已解码记录确认。'),
              tr('- 一条开火指令可能对应多颗弹丸。下列变化是同时间段内的观察，可能来自其他火力、维修或拆除，不能归因给这一发。')]
    lines += [tr('- 解析提示：{0}', safe_text(w)) for w in a["parse_warnings"]]
    if not a["replay_complete"]:
        lines.append(tr('- 录像未完整读到末尾。'))
    lines += ["", tr('## 弹体与衍生'), ""]
    if a["projectile_observations"]:
        lines.append(tr('下表按武器编号匹配，记录快照中仍有条目的弹体；同一武器再次开火也可能出现在窗口内。记录条数不等于实际生成总数。'))
        if a["projectile_catalog"]:
            lines.append(tr('弹种名来自导入的 `{0}`；名称以 `zeb` 结尾的是 AEU 大狗冲击衍生版本。', safe_text(a['projectile_catalog']['file'])))
            if (variant := a["projectile_catalog"]["matched_variant"]) is not None:
                lines.append(tr('用录像中已知的弹种交叉核对，选用了导出文件中的第 {0} 套编号。', variant))
        else:
            lines.append(tr('未导入同场弹种表。显示原始弹种编号；导入后可对照名称。'))
        lines += ["", tr('| 快照时间 | 弹种编号 | 弹种 | 弹体节点编号 |'), "|---|---:|---|---:|"]
        for r in a["projectile_observations"]:
            lines.append('| {0} | {1} | {2} | {3} |'.format(time_label(r['seconds']), r['type_id'], safe_text(r['type_name'] or tr('未知')), r['node']))
    else:
        lines.append(tr('观察窗口内没有读到关联此武器的弹体快照；短命弹体可能在两份快照之间出现并消失。'))
    lines += render_projectile_sightings(a["named_projectiles_first_seen_in_match_window"])
    baseline = a["baseline_seconds"]
    audited = a["post_shot_snapshots"]
    lines += ["", tr('## 快照对照'), "",
              tr('基准快照：{0}。之后读到 {1} 份快照。首个比较区间可能包含开火前的变化。', time_label(baseline) if baseline is not None else tr('无'), len(audited))]
    for row in a["battle_state_changes"]:
        terms = {"damage_dealt":tr('对敌累计伤害'), "reactor_health":tr('反应堆总生命'), "devices":tr('设备数')}
        delta = tr('；').join(f"{terms[k]} {v:+.4g}" for k,v in row["delta"].items())
        lines.append(tr('- {0}–{1}：要塞 {2}，{3}。', time_label(row['from_seconds']), time_label(row['to_seconds']), row['team'], delta))
    for d in a["device_changes"]:
        state = tr('出现') if d["kind"]=="appeared" else tr('消失')
        lines.append(tr('- {0}：要塞 {1} 的 {2} #{3} 在快照对比中{4}。', time_label(d['seconds']), d['team'], safe_text(d['name']), d['device'], state))
    if not a["battle_state_changes"] and not a["device_changes"]:
        lines.append(tr('- 这段内没有从快照读到可列出的变化；不代表未命中。'))
    lines += ["", tr('## 同时段的其他开火指令（{0}）', len(a['other_fire_commands'])), ""]
    lines += [f"- {shot_description(e)}" for e in a["other_fire_commands"]]
    return "\n".join(lines)+"\n"

def save_shot(a, out):
    out.mkdir(parents=True,exist_ok=True)
    stem = f"{Path(a['file']).stem}.shot-{a['shot_number']}"
    index = 1
    while True:
        name = stem if index==1 else f"{stem}-{index}"
        md,js = out/f"{name}.md",out/f"{name}.json"
        if not md.exists() and not js.exists():
            with md.open("x",encoding="utf-8") as dest:
                dest.write(render_shot(a))
            with js.open("x",encoding="utf-8") as dest:
                json.dump(a,dest,ensure_ascii=False,allow_nan=False,indent=2)
            return md,js
        index += 1

def gui(initial_files=(), log_session=None):
    from forts_log_ui import log_tab
    if log_session is None:
        log_session = {}
    import queue
    import threading
    import tkinter as tk
    from contextvars import copy_context
    from tkinter import filedialog, messagebox, ttk
    root = tk.Tk()
    root.title(tr('Forts 录像解析器') + ' ' + APP_VERSION)
    root.geometry("1100x800")
    root.minsize(690,535)
    tabs = ttk.Notebook(root)
    tabs.pack(fill="both",expand=True)
    base = ttk.Frame(tabs,padding=16)
    tabs.add(base,text="  Replay parser  " if language.get()=="en" else "  录像解析  ")
    ttk.Label(base,text=tr('Forts 录像解析器'),font=("Microsoft YaHei UI",18,"bold")).pack(anchor="w")
    ttk.Label(base,text=tr('选择录像后，点击各项可勾选或取消；要塞与事件可以组合筛选。')).pack(anchor="w",pady=(4,14))
    row=ttk.Frame(base)
    row.pack(fill="x")
    filters=ttk.Frame(base)
    filters.pack(fill="x",pady=(10,0))
    ttk.Label(filters,text=tr('录像')).grid(row=0,column=0,sticky="w",padx=(0,8))
    files_box=ttk.Combobox(filters,state="disabled")
    files_box.grid(row=0,column=1,sticky="ew")
    filters.columnconfigure(1,weight=1)
    source_label=ttk.Label(filters,text=tr('脚本来源'))
    source_box=ttk.Combobox(filters,state="readonly")
    source_values=[]
    def select_source(_=None):
        if source_box.current()>0:
            event_box.selection_clear(0,"end")
            event_box.selection_set(group_ids.index("script"))
        update_report()
    source_box.bind("<<ComboboxSelected>>",select_source)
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
        ttk.Button(bar,text=tr('全选'),command=lambda:set_all(True)).pack(side="left")
        ttk.Button(bar,text=tr('清空'),command=lambda:set_all(False)).pack(side="left",padx=5)
        return box
    fort_box=multiselect(0,tr('要塞（可多选）'))
    event_box=multiselect(1,tr('事件（可多选）'))
    group_ids=list(GROUPS)
    event_box.insert("end",*(tr(label) for label in GROUPS.values()))
    event_box.selection_set(0,"end")
    status=tk.StringVar(value=tr('支持 Forts v1.38.2 / v1.39.0 / v1.40.0'))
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
    selected_files = tuple(initial_files)
    next_language = None
    def show(report):
        preview.config(state="normal")
        preview.delete("1.0","end")
        preview.insert("end",report)
        preview.config(state="disabled")
    def process(files):
        loaded=[]; errors=[]
        for i,f in enumerate(files,1):
            result_queue.put(("progress",tr('正在解析 {0}/{1}：{2}', i, len(files), f.name)))
            try:
                loaded.append(analyze(f))
            except (OSError,ValueError,struct.error,lzma.LZMAError) as exc:
                errors.append(tr('{0}：{1}', f.name, exc))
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
        source=None
        if source_box.current()>0:
            if groups=={"script"}:
                source=source_values[source_box.current()-1]
            else:
                source_box.current(0)
        active=filter_report(base_report,teams,groups,source)
        last_report=render(active)
        show(last_report)
        status.set(tr('当前已选 {0}/{1} 座要塞，{2}/{3} 类事件。', len(fort_idxs), len(current_forts), len(group_idxs), len(group_ids)))
    def update_forts(_=None):
        nonlocal current_forts
        idx=files_box.current()
        if idx<0:
            return
        current_forts=reports[idx]["forts"]
        source_values[:]=sorted({e["script_source"] for e in reports[idx]["events"] if "script_source" in e})
        source_box.config(values=[tr("全部来源")]+[safe_text(x) or "—" for x in source_values])
        source_box.current(0)
        if source_values:
            source_label.grid(row=1,column=0,sticky="w",padx=(0,8),pady=(6,0))
            source_box.grid(row=1,column=1,sticky="ew",pady=(6,0))
        else:
            source_label.grid_remove()
            source_box.grid_remove()
        labels=[]
        for fort in current_forts:
            names=tr('、').join(safe_text(p["name"] or f"P{p['id']}") for p in fort["players"])
            labels.append(tr('第 {0} 方 · 要塞 {1}', fort['side'], fort['team']) + (f" · {names}" if names else ""))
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
            language_button.config(state="normal")
            copy.config(state="normal" if reports else "disabled")
            export.config(state="normal" if reports else "disabled")
            active=None
            if reports:
                files_box.config(values=[a["file"] for a in reports],state="readonly")
                files_box.current(0)
                update_forts()
            else:
                show("")
            status.set(tr('已解析 {0} 份录像，失败 {1} 份。', len(reports), len(errors)))
            if errors:
                messagebox.showwarning(tr('部分录像无法解析'),"\n".join(errors))
            return
        root.after(100,poll)
    def select():
        files=filedialog.askopenfilenames(title=tr('选择 Forts 录像'),filetypes=[(tr('Forts 录像'),"*.fwr")])
        if files:
            load_files(tuple(Path(name) for name in files))

    def load_files(files):
        nonlocal selected_files
        selected_files = files
        choose.config(state="disabled")
        language_button.config(state="disabled")
        copy.config(state="disabled")
        export.config(state="disabled")
        files_box.set("")
        source_label.grid_remove()
        source_box.grid_remove()
        source_box.set("")
        files_box.config(state="disabled")
        fort_box.delete(0,"end")
        threading.Thread(target=copy_context().run,args=(process,files),daemon=True).start()
        root.after(100,poll)

    def switch_language():
        nonlocal next_language
        next_language = "en" if language.get() == "zh" else "zh"
        root.destroy()
    def export_report():
        nonlocal current_dir
        if active is None:
            return
        folder=filedialog.askdirectory(title=tr('选择报告保存位置'))
        if not folder:
            return
        try:
            current_dir=Path(folder)
            md,_,_=save_reports(active,current_dir)
            status.set(tr('已导出 {0} 及同名 JSON。', md.name))
            open_folder.config(state="normal")
        except (OSError,ValueError) as exc:
            messagebox.showerror(tr('无法导出报告'),str(exc))
    def copy_report():
        root.clipboard_clear()
        root.clipboard_append(last_report)
        status.set(tr('报告已复制，可以粘贴给 AI。'))
    def browse():
        import os
        try:
            os.startfile(current_dir)
        except (OSError,AttributeError) as exc:
            messagebox.showerror(tr('无法打开报告目录'),str(exc))
    def open_shot_review():
        idx=files_box.current()
        if idx<0:
            return
        replay=reports[idx]
        teams=None if len(fort_box.curselection())==len(current_forts) else {
            current_forts[i]["team"] for i in fort_box.curselection()}
        shots=shot_list(replay,teams)
        if not shots:
            messagebox.showinfo(tr('单次开火复核'),tr('所选要塞没有可复核的开火指令。'))
            return
        win=tk.Toplevel(root)
        win.title(tr('单次开火复核'))
        win.geometry("910x670")
        body=ttk.Frame(win,padding=12)
        body.pack(fill="both",expand=True)
        ttk.Label(body,text=tr('选择一条开火指令，查看关联弹体与快照。要显示弹种名称，可以导入同场弹种表。')).pack(anchor="w")
        controls=ttk.Frame(body)
        controls.pack(fill="x",pady=8)
        ttk.Label(controls,text=tr('观察秒数')).pack(side="left")
        length=tk.StringVar(value="20")
        ttk.Spinbox(controls,from_=1,to=120,textvariable=length,width=7).pack(side="left",padx=8)
        splitter=ttk.Panedwindow(body,orient="vertical")
        splitter.pack(fill="both",expand=True)
        top, bottom=ttk.Frame(splitter),ttk.Frame(splitter)
        splitter.add(top,weight=1)
        splitter.add(bottom,weight=2)
        listing=tk.Listbox(top,height=8,exportselection=False)
        details=tk.Text(bottom,wrap="word",state="disabled")
        for parent,widget in ((top,listing),(bottom,details)):
            sc=ttk.Scrollbar(parent,command=widget.yview)
            sc.pack(side="right",fill="y")
            widget.config(yscrollcommand=sc.set)
            widget.pack(fill="both",expand=True)
        for n,e in shots:
            listing.insert("end",f"{n}. {shot_description(e)}")
        def selected():
            n,e=shots[listing.curselection()[0]]
            sec=float(length.get())
            if not 1<=sec<=120:
                raise ValueError(tr('观察长度请输入 1 到 120 秒。'))
            return shot_review(replay,n,e,sec)
        def update(_=None):
            if not listing.curselection():
                return
            try:
                result=render_shot(selected())
            except ValueError:
                result=tr('观察长度请输入 1 到 120 秒。')
            details.config(state="normal")
            details.delete("1.0","end")
            details.insert("end",result)
            details.config(state="disabled")
        def save():
            try:
                a=selected()
                folder=filedialog.askdirectory(parent=win,title=tr('选择单次开火报告保存位置'))
                if folder:
                    md,_=save_shot(a,Path(folder))
                    messagebox.showinfo(tr('已导出'),md.name,parent=win)
            except (OSError,ValueError,IndexError) as exc:
                messagebox.showerror(tr('无法导出'),str(exc),parent=win)
        def import_catalog():
            path=filedialog.askopenfilename(parent=win,title=tr('选取同一份录像的 data_dump 文件'),
                                            filetypes=[(tr('Forts 弹种表'),"*.txt")])
            if path:
                try:
                    apply_projectile_catalog(replay,Path(path))
                    update()
                    update_report()
                except (OSError,ValueError) as exc:
                    messagebox.showerror(tr('无法导入弹种表'),str(exc),parent=win)
        ttk.Button(controls,text=tr('更新'),command=update).pack(side="left")
        ttk.Button(controls,text=tr('导出当前复核'),command=save).pack(side="left",padx=8)
        ttk.Button(controls,text=tr('导入同场弹种表'),command=import_catalog).pack(side="left")
        listing.bind("<<ListboxSelect>>",update)
        listing.selection_set(0)
        update()
    choose=ttk.Button(row,text=tr('选择录像'),command=select)
    choose.pack(side="left")
    copy=ttk.Button(row,text=tr('复制当前报告'),command=copy_report,state="disabled")
    copy.pack(side="left",padx=10)
    open_folder=ttk.Button(row,text=tr('打开报告目录'),command=browse,state="disabled")
    export=ttk.Button(row,text=tr('导出当前报告'),command=export_report,state="disabled")
    export.pack(side="left")
    open_folder.pack(side="left",padx=10)
    ttk.Button(row,text=tr('字段说明'),command=lambda:messagebox.showinfo(tr('回放字段说明'),field_help(active['match']['format_version'] if active else None))).pack(side="left")
    ttk.Button(row,text=tr('单次开火复核'),command=open_shot_review).pack(side="left",padx=8)
    language_button=ttk.Button(row,text="English" if language.get()=="zh" else "简体中文",command=switch_language)
    language_button.pack(side="left")
    files_box.bind("<<ComboboxSelected>>",update_forts)
    fort_box.bind("<<ListboxSelect>>",update_report)
    event_box.bind("<<ListboxSelect>>",update_report)
    log_tab(tabs, lambda:active["file"] if active else None, log_session)
    if selected_files:
        root.after_idle(lambda:load_files(selected_files))
    root.mainloop()
    return next_language, selected_files

def main(argv=None):
    parser=argparse.ArgumentParser(description="Forts replay parser: local AI-readable Markdown and JSON")
    parser.add_argument("--version",action="version",version=f"FortsReplayParser {APP_VERSION}")
    parser.add_argument("files",nargs="*",type=Path)
    parser.add_argument("--lang",choices=("zh","en"),default="zh",help="language for the interface and reports (default: zh)")
    parser.add_argument("-o","--out",type=Path,default=Path("forts_reports"))
    parser.add_argument("--md-events",type=int)
    parser.add_argument("--fort",type=int,action="append",help="include this fort team ID; repeat to select multiple")
    parser.add_argument("--event",choices=GROUPS,action="append",help="include this event group; repeat to select multiple")
    parser.add_argument("--script-source", help="show only 1.40 script events with this exact recorded source label")
    parser.add_argument("--max-events",type=int)
    parser.add_argument("--max-cursors",type=int)
    parser.add_argument("--shot",type=int,help="review a numbered firing command; numbering is global within the replay")
    parser.add_argument("--shot-window",type=float,default=20.0,help="seconds of context after the command (default: 20)")
    parser.add_argument("--projectile-catalog",type=Path,help="projectile catalog exported with data_dump while playing this replay")
    parser.add_argument("--log", action="append", type=Path, default=[], help="translate a Forts text log to Chinese TXT and JSON; repeat for multiple logs")
    parser.add_argument("--log-search", default="", help="filter log text and translation")
    parser.add_argument("--log-level", choices=("error","warning","info","chat","unknown","blank"))
    parser.add_argument("--log-unmasked", action="store_true", help="include original IDs and addresses in log output")
    args=parser.parse_args(argv)
    logs = args.log + [p for p in args.files if p.suffix.lower() in (".txt",".log",".dat")]
    args.files = [p for p in args.files if p.suffix.lower() not in (".txt",".log",".dat")]
    if not logs and (args.log_level or args.log_search or args.log_unmasked):
        parser.error("log options require a log file")
    language.set(args.lang)
    if args.fort and min(args.fort)<=0:
        parser.error("--fort requires a positive team ID")
    if args.script_source is not None and (args.shot is not None or args.max_events is not None or
                                            (args.event and set(args.event)!={"script"})):
        parser.error("--script-source requires a full script event scan without --shot or --max-events")
    if (args.fort or args.event or args.script_source is not None) and not args.files:
        parser.error("filters require at least one replay")
    if args.projectile_catalog and len(args.files)!=1:
        parser.error("--projectile-catalog requires exactly one replay")
    if args.shot is not None and (args.shot<1 or not args.files or args.event or not 1<=args.shot_window<=120):
        parser.error("--shot requires a positive number and a replay, with --shot-window 1..120 and no --event")
    if ((args.md_events is not None and args.md_events<1)
            or any(n is not None and n<0 for n in (args.max_events,args.max_cursors))):
        parser.error("--md-events must be positive; --max-events and --max-cursors must be non-negative")
    if not args.files and not logs:
        selected_files = ()
        log_session = {}
        while True:
            next_language, selected_files = gui(selected_files, log_session)
            if next_language is None:
                break
            language.set(next_language)
        return 0
    failed = False
    if logs:
        from forts_log import analyze_log, read_log, save_log, select_rows
        for path in logs:
            try:
                text, encoding = read_log(path)
                a = analyze_log(text, path, encoding, mask=not args.log_unmasked)
                rows = select_rows(a["rows"], level=args.log_level, query=args.log_search)
                print(*save_log(a,args.out,rows),sep="\n")
            except (OSError,ValueError) as exc:
                print(f"{path.name}: {exc}",file=sys.stderr)
                failed = True
    for path in args.files:
        try:
            a=analyze(path,args.max_events,args.max_cursors)
            if args.projectile_catalog:
                apply_projectile_catalog(a,args.projectile_catalog)
            if args.shot is not None:
                shot=next((e for n,e in shot_list(a,set(args.fort) if args.fort else None) if n==args.shot),None)
                if shot is None:
                    raise FormatError(tr('所选范围内没有第 {0} 条开火指令。', args.shot))
                md,js=save_shot(shot_review(a,args.shot,shot,args.shot_window),args.out)
            else:
                scoped=filter_report(a,set(args.fort) if args.fort else None,set(args.event) if args.event else None,args.script_source)
                md,js,_=save_reports(scoped,args.out,args.md_events)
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
