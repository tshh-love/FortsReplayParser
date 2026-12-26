# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline Forts log translator. All input is untrusted plain text."""
from collections import Counter
from pathlib import Path
import codecs
import json
import re

LEVELS = {"error":"错误", "warning":"警告", "info":"信息", "chat":"聊天", "blank":"空行"}
TOPICS = {"network":"联机与大厅", "status":"玩家状态", "fort":"要塞分配",
          "mods":"模组与创意工坊", "sync":"同步与校验", "replay":"录像",
          "load":"资源与加载", "game":"对局", "system":"系统与启动", "chat":"聊天", "other":"其他"}
STATES = dict(PlayerLoading="正在加载", PlayerLoaded="加载完成", PlayerPlaying="对局中",
              PlayerChatting="在大厅", PlayerDisconnected="已断开", New="新建",
              Chatroom="房间", MapSelect="选择地图", ModsSelect="选择模组", FortSelect="选择要塞",
              CommanderSelect="选择指挥官", Playing="对局中", WaitingForOthers="等待其他玩家",
              Connecting="连接中", Loading="加载中", update="更新", update_ready="更新准备状态",
              connect="连接", disconnect="断开", invalid="无效", existing="已有", unknown="未知",
              host="房主", client="客户端", ready="已准备", unready="未准备", **{"not found":"未找到"})
TERMS = dict(WeaponDamageBonus="武器伤害加成", DeviceDamageBonus="设备伤害加成",
             ProjectileDamage="弹体伤害", ProjectileSplashDamage="弹体范围伤害", Impact="冲击",
             MaxLinkLength="最大连接长度", Priority="优先级")
EXACT = {}
for line in """
SteamAPI_Init succeeded|Steam 接口初始化成功
Loading default settings|正在加载默认设置
Running shell|启动游戏外壳
Set new handler|设置新的处理程序
Initialise|初始化
The low-fragmentation heap has been enabled|已启用低碎片堆
processed|已处理
SetProcessDPIAware|设置进程 DPI 感知
SetThreadAffinityMask|设置线程处理器关联
Creating user folders|创建用户文件夹
InitNoise|初始化噪声生成器
Init Managers|初始化管理器
Display Object Created|已创建显示对象
Particle System Initialised|粒子系统已初始化
LoadConfig|加载配置
AutoResolution enabled|已启用自动分辨率
RegisterClassEx|注册窗口类
CreateWindowEx|创建窗口
EnumPixelFormats|枚举像素格式
done|已完成
Setting view|设置视图
Setting up viewport|设置视口
Loading packs|加载资源包
Loading constants and strings|加载常量和文本
Loading dik codes and strings|加载按键代码和文本
Loading commander strings, styles and layout|加载指挥官文本、样式和布局
Reloading key profiles|重新加载按键配置
Updating console language|更新控制台语言
Setting console text style|设置控制台文字样式
ReloadResources done|资源重新加载完成
Loading dynamic packs|加载动态资源包
FMODStudio initialize success|FMOD Studio 音频系统初始化成功
Profanity Filter Disabled|敏感词过滤已关闭
Loading Player Bans|加载玩家封禁列表
LoadEffectResources|加载特效资源
LoadEffectResourcesOfMods|加载模组特效资源
Loading custom observer settings|加载自定义观战设置
DeleteObsoleteLoadingScripts|清除过期的加载脚本
Global stats received|已收到全局统计
Did not detect Wine|未检测到 Wine
LoadCache|加载缓存
registering commands|注册命令
loading ui config|加载界面配置
Leaving last lobby|离开上一个大厅
FortsShell::Initialise complete|游戏外壳初始化完成
Root start|开始初始化根对象
Root constructed|根对象已创建
Discord: Connecting...|正在连接 Discord
Discord: Token found|已找到 Discord 令牌
Started intro movie|开始播放开场动画
Received stats and achievements from Steam|已从 Steam 收到统计和成就
StoreStats - success|统计数据保存成功
MainMenu: Multiplayer|主菜单进入多人游戏
MainMenu: Quit|主菜单退出
LIBCURL success: File Downloaded successfully|文件下载成功
LIBCURL error: Timeout was reached|下载请求超时
gethostname succeeded|已获取主机名
Connection startup succeeded|网络连接初始化成功
Calling SteamGameServer_Init|正在初始化 Steam 游戏服务器
GotoChatroom|进入房间聊天界面
Forts connected to Steam successfully|Forts 已成功连接 Steam
World construction started|开始创建游戏世界
LoadLights|加载光照
Loading commander scripts|加载指挥官脚本
Activating faction mods|启用阵营模组
LoadStrings map strings|加载地图文本
Threads started|工作线程已启动
Discovering materials|扫描材料
Resource Post Process|资源后处理
Applying commanders|应用指挥官效果
World constructed|游戏世界已创建
Beginning fort allocation for fort select pass|开始按要塞选择分配位置
Beginning AI fort allocation|开始为电脑分配要塞
Replay screenshots disabled|录像截图功能已关闭
World object installed|游戏世界对象已就绪
World object start delete|开始清理游戏世界对象
World::Execute mDone detected|检测到对局结束标记
Compress thread exit|压缩线程退出
Multiplayer::~Multiplayer|释放多人游戏对象
Closing connections|正在关闭连接
Fort Select: Unloaded|要塞选择界面已卸载
LobbyDataUpdate failed|大厅数据更新失败
Valid Steam lobby ID, connecting|Steam 大厅编号有效，开始连接
Connecting to lobby|正在连接大厅
ConnectToHost end|连接房主的流程已结束
LoginToServer|登录服务器
Handled in Multiplayer|多人游戏模块已处理
Handled in World|游戏世界模块已处理
HostDisconnected|与房主的连接已断开
HostQuit|房主已退出
QuitOnUpdate|将在更新时退出
start_game received|收到开始游戏指令
all_clients_loaded|全部客户端已加载完成
Clock sync enabled|已启用时钟同步
Processing client status message|处理客户端状态消息
Queued for later processing|已排队，稍后处理
Workshop currently offline|创意工坊当前离线
Connection failed: Host is full|连接失败，房间已满
MAIN_QUIT|收到退出指令
StatsAndAchievements::OnSessionEnded|统计与成就模块收到会话结束通知
Cleanup singletons|清理单例对象
End capture audio|结束录音
Cleanup done|清理完成
Steam shutdown|关闭 Steam 接口
-- Loading Fort Select Structures --|正在加载可选要塞结构
-- Fort Select: Logging Current Assignments --|记录当前要塞分配情况
-- logging client status --|记录客户端状态
--Logging Structures--|记录要塞结构
-- Beginning Fort Allocation --|开始分配要塞
-- Fort allocation complete --|要塞分配完成
""".strip().splitlines():
    key, value = line.split("|", 1)
    EXACT[key] = value

# Templates are matched against entire messages. Only explicitly marked
# protocol tokens are translated. Player names, IDs and paths stay verbatim.
RULES = []
def rule(pattern, text, tokens=()):
    RULES.append((re.compile(pattern, re.I), text, tokens))

rule(r"Multiplayer\((\w+), (\w+)\): (\w+)\((\d+)\) (.*?), (.*?) -> (\w+), \(index (\d+) \((\w+)\), id (\d+), (\w+), t(-?\d+), frame (\d+)\)",
     "多人游戏〔{0}，{1}〕{2}({3})，{4} 从「{5}」变为「{6}」，槽位 {7}（{8}），编号 {9}，{10}，队伍 {11}，帧 {12}", (0,1,2,5,6,8,10))
rule(r"Multiplayer received client status from (.*), id (\d+), index (\d+), side (-?\d+), fortId (-?\d+), new state (\w+), nameVisibility (\d+), enableChat (\d+)",
     "收到 {0} 的状态，编号 {1}，槽位 {2}，阵营 {3}，要塞 {4}，新状态「{5}」，名字可见性 {6}，聊天开关 {7}", (5,))
rule(r"ClientStatus\((\d+)\): (.*), team (-?\d+), state (.+?) -> (\w+), frame (\d+)",
     "客户端状态({0})，{1}，队伍 {2}，从「{3}」变为「{4}」，帧 {5}", (3,4))
rule(r"SendClientStatus\((\d+)\) (\d+), id (\d+), status (\w+), state (\w+), team (-?\d+), broadcast (\d+), destOrExclude (-?\d+), at frame (\d+)",
     "发送客户端状态({0})，槽位 {1}，编号 {2}，{3}，状态「{4}」，队伍 {5}，广播 {6}，目标或排除编号 {7}，帧 {8}", (3,4))
rule(r"(\d+): (.*) progress ([\d.]+%) state (\w+) \(blocking\)", "槽位 {0}，{1} 加载进度 {2}，{3}，正在等待该玩家", (3,))
rule(r"(\d+): (.*) progress ([\d.]+%) state (\w+)", "槽位 {0}，{1} 加载进度 {2}，{3}", (3,))
rule(r"(\d+): (.*), Id (\d+), Team (-?\d+), (\w+), join at (\d+), \((.*?)\), SteamID (\S+), (.*), Local (\d+), ping ([\d.]+)",
     "槽位 {0}，{1}，编号 {2}，队伍 {3}，{4}，加入位置 {5}，{6}，SteamID {7}，{8} 本地标记 {9}，延迟 {10}", (4,))
rule(r"(\d+): CommandInterpreter received client status \((\w+)\) from (.*) \(Id (\d+)\), state (.+?) -> (\w+), team (-?\d+), frame (\d+), anomaly (\d+)",
     "{0}，指令解释器收到 {2}（编号 {3}）的状态（{1}），从「{4}」变为「{5}」，队伍 {6}，帧 {7}，异常标记 {8}", (1,4,5))
rule(r"CommandInterpreter testing client status, user (.*), state (\w+), frame (\d+), current (\d+), sim running (\d+)", "检查 {0} 的客户端状态「{1}」，帧 {2}，当前帧 {3}，模拟运行标记 {4}", (1,))
rule(r"(\d+): CommandInterpreter: client_team (.*) -> (-?\d+)", "{0}，指令解释器将 {1} 的队伍设为 {2}")
rule(r"Queuing client status change for frame (\d+) \(current (\d+)\)", "客户端状态变化已排入第 {0} 帧，当前帧 {1}")
rule(r"Test client status change for frame (\d+), current (\d+)", "检查第 {0} 帧的客户端状态变化，当前帧 {1}")
rule(r"Host (.*) has timed out at ([\d.]+), last update ([\d.]+), previous ([\d.]+), timeout ([\d.]+)", "与房主 {0} 的连接在 {1} 超时，上次更新 {2}，前次 {3}，超时阈值 {4}")
rule(r"Multiplayer: (.*) has disconnected with port (\S+)", "玩家 {0} 已断开，端口 {1}")
rule(r"(\S.*) invited you to join a game", "{0} 邀请你加入游戏")
rule(r"(.+) is hosting a game", "{0} 正在主持游戏")
rule(r"LoginResult: (.*?), id (.*?), index (.*?), ranked (.*?), nameVisibility: (.*?), enableChat: (.*)", "登录结果 {0}，编号 {1}，槽位 {2}，排位标记 {3}，名字可见性 {4}，聊天开关 {5}")
rule(r"-- loading (progress|test) at (.+) --", "加载{0}（{1}）", (0,))
STATES.update(progress="进度", test="检查")
rule(r"LaunchGame, show cursors (\d+), lock teams (\d+), force start (\d+), joining (\d+)", "启动对局，显示光标 {0}，锁定队伍 {1}，强制开始 {2}，加入标记 {3}")
rule(r"side:? (-?\d+), id:? (-?\d+), idPos:? (-?\d+)", "阵营 {0}，编号 {1}，位置编号 {2}")
rule(r"client (\d+), name (.*), id (\d+), side (-?\d+), fortId (-?\d+)", "客户端 {0}，玩家 {1}，编号 {2}，阵营 {3}，要塞 {4}")
rule(r"Client (.*), id (\d+), side (-?\d+), fortId (-?\d+)", "玩家 {0}，编号 {1}，阵营 {2}，要塞 {3}")
rule(r"Fort Select: Client (.*) added - fort (-?\d+) on side (-?\d+) \(Allowed: (.*), Type: (.*), IsHost: (.*)\)", "加入要塞选择的玩家 {0}，要塞 {1}，阵营 {2}，允许 {3}，类型 {4}，房主标记 {5}")
rule(r"Allocating fort for client (.*), side (-?\d+)", "为玩家 {0} 分配要塞，阵营 {1}")
rule(r"Attempting to get fort on side (-?\d+) at idPos (-?\d+)", "尝试获取阵营 {0} 的要塞，位置编号 {1}")
rule(r"Considering fort (-?\d+) at random index (\d+/\d+) for client (.*), occupied (\d+), side (-?\d+)", "为玩家 {2} 检查候选要塞 {0}，随机索引 {1}，占用标记 {3}，阵营 {4}")
rule(r"Assigning client (.*) to new team (-?\d+) on side (-?\d+)", "将玩家 {0} 分配到阵营 {2} 的队伍 {1}")
rule(r"Converting structure at idPos (-?\d+) for exclusive use", "将位置编号 {0} 的结构改为独占使用")
rule(r"Fort (\d+) preassigned to client (.*), occupied (\d+), side (-?\d+)", "要塞 {0} 预分配给玩家 {1}，占用标记 {2}，阵营 {3}")
rule(r"Client (.*) preallocated to join existing team (-?\d+)", "预分配玩家 {0} 加入已有队伍 {1}")
rule(r"Team(\d+) commander: (.+)", "队伍 {0} 的指挥官为 {1}")
rule(r"ConfigureAI Team (-?\d+): Fort (.*), Difficulty (.+)", "配置电脑队伍 {0}，要塞 {1}，难度 {2}")
rule(r"added (\d+) workshop items out of a possible (\d+)", "已添加 {0} 个创意工坊项目，共有 {1} 个候选项目")
rule(r"FinaliseUpdateWorkshopItems: (\d+) items installed", "创意工坊更新完成，已安装 {0} 个项目")
rule(r"Could not open file (.*[\\\\/]desyncs[\\\\/].+), error (.+)", "无法打开不同步记录文件 {0}，错误码 {1}。此行仅表示文件打开失败")
rule(r"Could not open file (.+), error (.+)", "无法打开文件 {0}，错误码 {1}")
rule(r"Error: invalid style (.+) used on control (.+)", "控件 {1} 使用了无效样式 {0}")
rule(r"Warning:\s*(.+) is out of bounds: (.+), must be (.+)", "警告，{0} 的值 {1} 超出允许范围 {2}")
rule(r"Warning: UpdateNetwork interval is high \((.+)\)", "警告，网络更新间隔过长（{0}）")
rule(r"Warning: Colour in range 0-1 - encountered higher colour value for (.+)", "警告，{0} 的颜色分量超过 0 至 1 的取值范围")
rule(r"Warning: projectile (.+) needs to exist in base version as it can cause desyncs", "警告，基础版本中需要存在弹体属性 {0}，否则可能导致不同步")
rule(r'Warning: ammo projectile "(.*)" of weapon (.+) not found, removing', "警告，未找到武器 {1} 的弹药弹体 {0}，正在移除该项")
rule(r"Warning: duplicate mod (.+) detected, ignoring", "警告，检测到重复模组 {0}，已忽略")
rule(r"Warning: duplicate sprite name (.+) found in file (.+)", "警告，文件 {1} 中有重复的精灵名称 {0}")
rule(r'Error loading (?:memory )?file (.+): unfinished string near (.*)', "文件加载失败，{0}，在 {1} 附近有未闭合的字符串")
rule(r"Error loading (?:memory )?file (.+): attempt to perform arithmetic on global '(.+)' \(a nil value\)", "文件加载失败，{0}，对空值全局变量 {1} 进行了算术运算")
rule(r"(?:\S+ )?Error: Item Download Failure for (\S+): Result = (.*)", "项目 {0} 下载失败，结果码 {1}")
rule(r"LoadResourcesPostProcess team (\d+) active (\d+) took (.*) ms for (\d+) device types", "队伍 {0} 资源后处理，启用标记 {1}，共 {3} 种设备，耗时 {2} 毫秒")
rule(r"(\S+): (.+) ms on average, over (\d+) calculations", "{0} 平均耗时 {1} 毫秒，计算 {2} 次", (0,))
STATES.update(checksum="校验和", Physics="物理模拟", Tick="模拟步进")
rule(r"Average update time = (.+) ms over (\d+) updates", "平均更新耗时 {0} 毫秒，共 {1} 次更新")
rule(r"Starting (\d+) physics worker threads.*", "启动 {0} 个物理工作线程")
rule(r"Background resources took (.+)s to load", "后台资源加载耗时 {0} 秒")
rule(r"(.+) has finished loading", "{0} 已完成加载")
rule(r"Setting lobby (\S+) game server (\S+)", "为大厅 {0} 设置游戏服务器 {1}")
rule(r"(.+) complete \(([\d.]+)s\)", "{0} 已完成，耗时 {1} 秒")
rule(r"([\d.]+)s", "耗时 {0} 秒")
rule(r"(\d+) EnableHumanAssist team (-?\d+)", "{0}，启用队伍 {1} 的玩家辅助")
rule(r"Remote pause at frame (\d+), from frame (\d+)", "远端在第 {0} 帧暂停，来源帧 {1}")



rule(r"AddMapControls dir (.+), filter (.+)", "添加地图控件，目录 {0}，筛选条件 {1}")
rule(r"AddWorkshopMapControls listName = (.+), itemType = (.+)", "添加创意工坊控件，列表 {0}，项目类型 {1}", (1,))
rule(r"(\d+) EnableHumanAssist side (-?\d+)", "{0}，启用阵营 {1} 的玩家辅助")
rule(r"Starting physics clock at frame (\d+), time (.+)", "启动物理时钟，帧 {0}，时间 {1}")
rule(r"(\S+): (.+) ms on average, over (\d+) (updates|frames)", "{0} 平均耗时 {1} 毫秒，共 {2} {3}", (0,3))
rule(r"([\d.]+) fps average over (\d+) display frames (.*)", "共显示 {1} 帧，平均帧率 {0} FPS，范围 {2}")
rule(r"(Environment mod|Effect resources) took (.+)s to load", "{0}加载耗时 {1} 秒", (0,))
rule(r"(dlc\d+): found", "已找到 {0}")
rule(r"(\d+): mPrimaryStructureState", "{0}，主结构状态")
rule(r"Available forts: (\d+)", "可用要塞数 {0}")
rule(r"OnMultiStart host (\d+), players (\d+)", "多人对局启动，房主标记 {0}，玩家数 {1}")
rule(r"ReactorsAreCritical EnablePauseMenu\((true|false)\)", "反应堆关键模式，暂停菜单{0}", (0,))
rule(r"Read Time = (.+)", "读取耗时 {0}")
rule(r"client slot (\d+) id (\d+): (.*), team (-?\d+), (\w+)(.*)", "客户端槽位 {0}，编号 {1}，玩家 {2}，队伍 {3}，{4}{5}", (4,5))
rule(r"Team(\d+) commander:", "队伍 {0} 的指挥官字段为空")
rule(r"Message (\d+) received from unknown steamID (.*) in state (\d+)", "在状态 {2} 收到未知 SteamID {1} 的消息 {0}")
rule(r"Fort Select: Load (complete|canceled) (.+)", "要塞选择加载{0}，{1}", (0,))
rule(r"Fort Select: Client (.*) removed - fort (-?\d+) on side (-?\d+)", "已从要塞选择移除玩家 {0}，要塞 {1}，阵营 {2}")
rule(r"Found (\d+) pixel formats", "找到 {0} 种像素格式")
rule(r"(Cache Line Size|Cache Size|BytesPerPhysicalSector|BytesPerLogicalSector) = (.+)", "{0}为 {1}", (0,))
rule(r"L(\d+) Associativity = (.+)", "L{0} 缓存相联度为 {1}")
rule(r"Physical Memory \(free\): (.+)", "可用物理内存 {0}")
rule(r"GPU: (.+)", "显卡 {0}")
rule(r"Depth bits: (.+)", "深度缓冲位数 {0}")
rule(r"Static packs loaded in (.+)s", "静态资源包加载耗时 {0} 秒")
rule(r"Current time is (.+): in special theme", "当前时间 {0}，特殊主题已启用")
rule(r"(\d+): (.*), rate (.*), speakerMode (.*), channels (.*)", "音频设备 {0}，{1}，采样率 {2}，扬声器模式 {3}，声道 {4}")
rule(r"new (.+)", "创建 {0}")
rule(r"Relative local Workshop path success (.*)", "已找到创意工坊相对路径 {0}")
rule(r"Initialise (.+)", "初始化 {0}")
rule(r"-+ (Start|End) Main Loop -+", "主循环{0}", (0,))
rule(r"Language from Steam (.*), settings (.*), set manually: (.+)", "Steam 语言 {0}，设置语言 {1}，手动指定 {2}", (2,))
rule(r"Keys table found with (\d+) modifications", "找到按键配置表，含 {0} 项改动")
rule(r"Downloaded startup pack at (.+)", "启动包下载完成，时间 {0}")
rule(r"Error: loading bank file: (.*)", "音频库文件加载失败，{0}")
rule(r"renaming (.*) to (.*)", "将 {0} 重命名为 {1}")
rule(r"Creating Host: nameVisibility: (\d+), enableChat: (\d+)", "创建主机，名字可见性 {0}，聊天开关 {1}")
rule(r"HandleLoadComplete TestFinishedLoading Host in state (\d+)", "检查加载是否完成，房主状态 {0}")
rule(r"Host forcing (.*) to chatting", "房主将 {0} 强制切换到聊天状态")
rule(r"Host broadcasting status of index (\d+) to all clients", "房主向全部客户端广播槽位 {0} 的状态")
rule(r"Discord (.*): Posting analytics failed with error: (.+)", "Discord 发送统计数据失败，{1}（{0}）")
rule(r"(.*) will be enabled after (\d+) minutes!", "{0} 将在 {1} 分钟后启用")
rule(r"(.+)\.lua:(\d+): (.*)", "Lua 脚本 {0}.lua 第 {1} 行，{2}")


rule(r"Since I had many requests for a quick fix update of the mod, this update fixes multiple broken things listed above since the last game updates\. The big update that I'm working on since some time now will be moved to the next patch, (\d+)\.",
     "应多位玩家要求，本次快速修复处理了近期游戏更新后出现的上述问题。筹备中的大更新将移至下一个补丁 {0}。")
rule(r"If you want to see the progress of the next update, you can check the (.+)'s mod on my workshop page\. Be patient and have fun!",
     "想了解下一次更新的进度，可以在作者的创意工坊页面查看 {0} 模组。请耐心等待，祝游戏愉快！")
rule(r"Quick Fix Update: (.+), Patch (.+)", "快速修复更新 {0}，补丁 {1}")
rule(r"Author:\s*(.+)", "作者 {0}")
rule(r"Welcome to (.+)!", "欢迎使用 {0}！")
rule(r"Forts QQ Group:\s*(.+)", "Forts QQ 群 {0}")
rule(r"Warning:\s*(.+)", "警告，{0}")
STATES.update({"Map":"地图","Mod":"模组","AI":"电脑玩家","updates":"次更新","frames":"帧",
    "Environment mod":"环境模组","Effect resources":"特效资源","true":"开启","false":"关闭",
    " (local)":"（本机）"," (host)":"（房主）"," (local) (host)":"（本机房主）",
    "complete":"完成","canceled":"已取消","Start":"开始","End":"结束",
    "Cache Line Size":"缓存行大小","Cache Size":"缓存大小","BytesPerPhysicalSector":"每个物理扇区的字节数",
    "BytesPerLogicalSector":"每个逻辑扇区的字节数"})
EXACT.update({"Have a good time!":"祝你玩得开心！",
    "Don't forget to give this mod a like at Steam workshop":"别忘了在创意工坊给这个模组点赞。",
    "Fixed: Errors when Moonshot dlc is not owned.":"已修复未拥有 Moonshot DLC 时出现的错误。",
    "Fixed: Broken smoke bomb and harpoon upgrades.":"已修复烟雾弹和鱼叉无法正常升级的问题。",
    "Fixed: Errors from smoke bomb and harpoon upgrades.":"已修复升级烟雾弹和鱼叉时的错误。",
    "Fixed: Flash effects of cannon's fire effects.":"已修复加农炮开火时的闪光效果。",
    "Fixed: Cannons post-fire smoke effect on their barrels.":"已修复加农炮开火后炮管的烟雾效果。",
    "Smoke Bombs MkIII can be built by the Smoke Bombs Mark II from the game.":"游戏内的二型烟雾弹可升级为三型。",
    "Munitions from Firebird dlc can be fired by harpoon upgrade.":"升级后的鱼叉可以发射 Firebird DLC 的弹药。",
    "Multiplayer::~Multiplayer end":"多人游戏模块清理完成","Starting editors":"启动编辑器",
    "World::~World":"清理游戏世界","World object end delete":"游戏世界对象清理完成",
    "Beginning fort allocation for random pass":"开始随机分配要塞","LaunchGame end":"启动对局流程结束",
    "MenuEvent_SelectMap":"选择地图","MenuEvent_SelectMap started":"开始选择地图",
    "Editor::ReceiveEventEditing NavEvent_Quit":"编辑器收到退出事件",
    "Bullet damage monitoring system activated!":"已启用弹体伤害监控系统",
    "Will monitor and record highest damage bullets in game":"将监控并记录对局中伤害最高的弹体",
    "SteamWeb":"Steam 网页组件","TransferManager":"传输管理器","Lights":"光照","UndoStack":"撤销栈",
    "MedalManager":"勋章管理器","EffectsManager":"特效管理器","ProfanityFilterManager":"敏感词过滤管理器",
    "ObserverToolsDatabase":"观战工具数据库","SkinsManager":"皮肤管理器","MusicManager":"音乐管理器",
    "DigitalSigMaker":"数字签名组件","Console":"控制台","MouseCursor":"鼠标光标","Input":"输入模块",
    "ParticleManager":"粒子管理器","SpriteManager":"精灵管理器","TextureManager":"纹理管理器",
    "RichPresenceManager":"动态状态管理器","Display":"显示模块","UnpausedTimeKeeper":"非暂停时间计时器",
    "PhysicsTimeKeeper":"物理计时器","RealTimeKeeper":"实际时间计时器","ModManager":"模组管理器",
    "WorkshopManager":"创意工坊管理器","FileDetailsCache":"文件详情缓存","Pack":"资源包"})


PREFIXES = {}
for line in """
Executable build time & date is|程序编译时间
Steam App BuildId|Steam 应用构建编号
Logged into Steam as|已登录 Steam，账号
Command line:|启动参数
Successfully loaded|已成功加载
Forts Version:|Forts 版本
Selected monitor|选定的显示器
Display::SetMode|设置显示模式
Pixel format index:|像素格式索引
CPU Brand String:|处理器型号
CPU String:|处理器厂商
GPU Driver:|显卡驱动
Physical Memory (total):|物理内存总量
Page File (total):|分页文件总量
Setting VSync|设置垂直同步
Rendering frame|渲染帧
Playtime:|游戏时长
Initialising|正在初始化
Initialised fmod:|音频系统已初始化
Loading map|正在加载地图
Loading hud skin file|加载界面皮肤文件
Unloading ui skin file|卸载界面皮肤文件
Loading|正在加载
Starting background loading of|开始后台加载
Startup time:|启动耗时
Overriding key|覆盖按键绑定
OnUserStatsStored, result|用户统计保存结果
OnUserStatsReceived, result|用户统计接收结果
GamesStarted|游戏启动次数
Setting NumGames|设置游戏局数
Country code|国家或地区代码
Discord: Status changed to|Discord 状态变更为
MainMenu:|主菜单
WSAGetLastError returned|网络接口返回错误码
FileDetails::RefreshMap: error reading fort count:|刷新地图时无法读取要塞数量
Error loading memory file|加载内存文件失败
Error loading file|文件加载失败
Error: loading texture|纹理加载失败
Failed to get item install info|无法获取创意工坊项目的安装信息，项目编号
Failed to acquire keyboard:|获取键盘输入失败，返回码
Failed to load|加载失败
Could not open file|无法打开文件
Forgetting RakNet join state file receiver|移除 RakNet 加入状态文件接收器
Forgetting join state file receiver|移除加入状态文件接收器
Downloaded game pack at|已下载游戏资源包，时间
IP interfaces found:|找到的 IP 接口数
Attempting net connection on IP interface|正在尝试通过网络接口建立连接
SteamGameServer_Init successful with AppID|Steam 游戏服务器初始化成功，应用编号
CreateListenSocketP2P result:|创建点对点监听套接字的结果
Connected to|已连接到
Connecting to lobby|正在连接大厅
Connection failed:|连接失败
Connection timed out|连接超时
Disconnected:|连接已断开
Client Connected|客户端已连接
Client Disconnected|客户端已断开
Fort Select: Load started|开始加载要塞选择界面
Fort Select: Map not found|选择要塞时未找到地图
SendAIConfig|发送电脑配置
ReceiveAIConfig|接收电脑配置
Applying client status to|应用客户端状态，玩家
Applied new team:|已变更队伍
Catchup required:|需要追赶模拟进度
Activating mod|启用模组
Activating faction mods|启用阵营模组
Canceling background load thread at index|取消后台加载线程，索引
Closing background load thread at|关闭后台加载线程，时间
Skirmish mode:|遭遇战模式
Random seed:|随机种子
Game mode:|游戏模式
LoadAmbientEffect|加载环境特效
State type:|状态类型
ActivateAI team|启用电脑队伍
AllocateFortsToAI|为电脑分配要塞
AI fort pos|电脑要塞位置
Sending load complete, joining|发送加载完成通知，加入标记
Replay saved as|录像已保存到
Loading replay|正在加载录像
Replay desync|回放不同步
Desync detected|检测到不同步
Checksum mismatch|校验值不一致
FileSelect returned|文件选择结果
intercepted|拦截到系统消息
Exit with result|程序退出，返回码
""".strip().splitlines():
    key, value = line.split("|", 1)
    PREFIXES[key.lower()] = value
PREFIXES = sorted(PREFIXES.items(), key=lambda pair: -len(pair[0]))
WORDS = {"input":"输入设备","display":"显示设备","fonts":"字体","movie playback":"视频播放",
         "stats":"统计","resources":"资源","sprites":"精灵图","audio":"音频","cursors":"光标",
         "console":"控制台","managers":"管理器","base material resources":"基础材料资源",
         "icons":"图标","device strings":"设备文本","projectiles":"弹体","devices":"设备",
         "materials strings":"材料文本","effect resources":"特效资源","team death match":"团队死斗",
         "connecting":"连接中","connected":"已连接","disconnected":"已断开","host is full":"房间已满"}

TOPIC_RE = [(key,re.compile(pattern,re.I)) for key,pattern in (
    ("sync",r"desync|checksum|clock sync|out of sync|不同步|同步校验"),
    ("replay",r"\breplay|\.fwr\b|录像"),
    ("status",r"client.?status|^multiplayer\(|player(chatting|loading|loaded|playing)|client_team|^client .*?, id"),
    ("fort",r"^fort |fort allocation|^side[: ]|fort for|assigning client|converting structure|preallocated|^client \d+,"),
    ("mods",r"workshop|item install info|item download|\.lua\b|\bmods?\b|out of bounds|projectile|创意工坊|模组|订阅|地图脚本"),
    ("network",r"multiplayer|network|lobby|connect|timed? ?out|host|chatroom|login|server|steamid|socket|raknet|wsaget|联机|连接|房主"),
    ("load",r"load|resource|texture|\.pack|progress|sprite|加载|下载"),
    ("game",r"world|commander|game mode|physics|team|game|^ai|pause|frame|胜利|游戏"),
    ("system",r"init|steam|display|cpu|gpu|system|manager|discord|setting|windows|startup|build|cleanup|exit"))]
ERROR = re.compile(r"^(?:error\b|fatal\b|exception\b|failed\b|could not|unable to|connection (?:failed|timed out)|host .* has timed out|房主网络连接超时|错误|检测到不同步|desync detected|checksum mismatch)|\b(?:failed|failure|exception|timed out|mismatch)\b|\berror:|: error\b|错误：", re.I)
WARN = re.compile(r"^(?:warning\b|warn\b|警告|hostdisconnected|disconnected|workshop currently offline)|not found \(",re.I)
SAVED = re.compile(r"Replay saved as\s+(.+?\.fwr)[\"']?\s*$",re.I)
MASK = re.compile(r"(?<!\d)(?:\d{17,20}|(?:\d{1,3}\.){3}\d{1,3})(?!\d)")
def redact(text):
    def replace(m):
        val = m[0]
        if "." in val:
            if re.search(r"(?:version|driver|\bv)\s*:?\s*$",text[max(0,m.start()-20):m.start()],re.I):
                return val
            return "[IPv4]"
        return "[ID…"+val[-4:]+"]"
    text = MASK.sub(replace, text)
    return re.sub(r"(?i)\b(password|token|authorization|api[_-]?key)(\s*[:=]\s*).+",r"\1\2[***]",text)

def read_log(path):
    data = Path(path).read_bytes()
    for bom, encoding in ((codecs.BOM_UTF16_LE,"utf-16"), (codecs.BOM_UTF16_BE,"utf-16"),
                          (codecs.BOM_UTF8,"utf-8-sig")):
        if data.startswith(bom):
            return data.decode(encoding, "replace"), encoding
    sample = data[:4096]
    for offset, encoding in ((1,"utf-16-le"), (0,"utf-16-be")):
        if sample[offset::2].count(0) > len(sample)/5:
            return data.decode(encoding, "replace"), encoding
    for encoding in ("utf-8", "gb18030"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8","replace"), "utf-8 (replacement)"

def translate(s):
    if s.isdigit() or re.match(r"^\d+:\d+ .*已被击败",s):
        return s, "original"
    if s in EXACT:
        return EXACT[s], "translated"
    if re.match(r"^(警告|错误|正在|已下载|已向|开始下载|等待其他|房主网络)", s):
        return s, "original"
    if s.startswith("packs/"):
        return "资源包 "+s.replace(": loaded"," 已加载"), "translated"
    if len(s) < 4096:
        for regex, template, tokens in RULES:
            match = regex.fullmatch(s)
            if match:
                args = list(match.groups())
                for i in tokens:
                    args[i] = STATES.get(args[i], args[i])
                if "超出允许范围" in template:
                    field = args[0].split()[-1]
                    if field in TERMS:
                        args[0] += "（"+TERMS[field]+"）"
                return template.format(*args), "translated"
    lower = s.lower()
    for key, zh in PREFIXES:
        if lower == key or lower.startswith(key+" "):
            arg = s[len(key):].strip()
            return (zh+" "+WORDS.get(arg.lower(),arg)).strip(), "translated"
    if lower.startswith(("failed to ", "error:", "fatal:")):
        return "操作失败，"+s, "unknown"
    return s, "original" if re.search(r"^[\u4e00-\u9fff]",s) else "unknown"

def parse_line(number, raw, mask=True):
    if mask:
        raw = redact(raw)
    text = raw.strip()
    stamp = re.match(r"^\d+\.\d+:\s+",text)
    prefix = stamp[0] if stamp else ""
    body = text[len(prefix):]
    chat = re.match(r"^(?:\(团队\))?\[HL(?:=[^\]]+)?\](.*?)\[/HL\](.*)",body)
    saved = None
    if not body:
        level, topic, zh, status = "blank", "other", "", "original"
    elif chat:
        is_chat = chat[2].startswith((":", "：")) or chat[1].endswith(":")
        level = "chat" if is_chat else "info"
        topic = "chat" if is_chat else "status"
        zh = re.sub(r"\[/?HL(?:=[^\]]+)?\]","",body)
        status = "original"
    else:
        level = "warning" if WARN.search(body) else "error" if ERROR.search(body) else "info"
        if body.startswith(("Multiplayer(", "Multiplayer received client status", "ClientStatus(", "Fixed:")):
            level = "info"
        topic = next((k for k,rx in TOPIC_RE if rx.search(body)), "other")
        zh, status = translate(body)
        if m := SAVED.fullmatch(body):
            saved = m[1].replace("\\","/").rsplit("/",1)[-1].strip('"')
    return dict(line=number, level=level, topic=topic, original=raw,
                chinese=prefix+zh, status=status, replay=saved)

def analyze_log(text, name="clipboard.txt", encoding="clipboard", mask=True):
    if "\x00" in text:
        raise ValueError("Expected a text log, found binary data")
    # Only CR and LF are log line separators. Preserve blank and repeated rows.
    parts = text.replace("\r\n","\n").replace("\r","\n").split("\n")
    if parts[-1] == "":
        parts.pop()
    rows = [parse_line(n,s,mask) for n,s in enumerate(parts,1)]
    return dict(schema="forts-log/1", file=Path(name).name, encoding=encoding,
                masked=mask, total_lines=len(rows), rows=rows)

def select_rows(rows, level="", topic="", query=""):
    term = query.strip().casefold()
    return [r for r in rows if (not level or r["level"]==level or
            (level=="unknown" and r["status"]=="unknown")) and
            (not topic or r["topic"]==topic) and (not term or
             term in r["original"].casefold() or term in r["chinese"].casefold())]

def log_summary(report, rows):
    return dict(report, rows=rows, selected_lines=len(rows),
                levels=dict(Counter(r["level"] for r in rows)),
                translation=dict(Counter(r["status"] for r in rows)))

def format_rows(rows):
    for row in rows:
        zh = row["chinese"]
        if row["status"]=="unknown":
            zh = "〔保留原文，暂无译文〕" if zh==row["original"] else zh
        yield f'{row["line"]:06d}  {LEVELS[row["level"]]} · {TOPICS[row["topic"]]}  {zh}\n        原文  {row["original"]}\n'

def save_log(report, out, rows=None):
    out = Path(out)
    out.mkdir(parents=True,exist_ok=True)
    data = log_summary(report, report["rows"] if rows is None else rows)
    stem = Path(data["file"]).stem+".zh"
    i = 0
    while True:
        name = stem+(f"-{i}" if i else "")
        txt, js = out/(name+".txt"), out/(name+".json")
        if not txt.exists() and not js.exists():
            break
        i += 1
    with txt.open("x",encoding="utf-8-sig") as f:
        f.write(f'Forts 日志中英对照    {data["file"]}    编码 {data["encoding"]}\n')
        f.write(f'显示 {len(data["rows"])} / {data["total_lines"]} 行，行号对应原文件。技术标识和聊天保留原文。\n')
        f.write("已遮盖常见长编号和 IPv4 地址，仍可能包含玩家名和聊天。\n" if data["masked"] else "未遮盖个人信息。\n")
        f.writelines(format_rows(data["rows"]))
    with js.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return txt,js
