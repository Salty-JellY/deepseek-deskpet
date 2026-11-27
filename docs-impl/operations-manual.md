# 大肥鱼桌宠 · 操作与维护手册

版本：2026-11-27 / UI v2.19。适用Waveshare ESP32-S3-Touch-AMOLED-2.16＋本仓库FastAPI后端。日常操作请先看[用户使用手册](user-manual.md)。设置/主题、待办触摸确认和离线缓存需刷入最新固件；既有闹钟、配网和语音操作保留。完整计划仍有未做功能，详见[差距清单](plan-audit-2026-11-26.md)，本手册只把实际可用操作写成操作步骤。

## 1. 先理解运行条件

设备负责显示、录音和播放；电脑后端负责识别、Flash对话、工具、TTS、待办/日程/天气真源。日常使用需要：设备与后端网络互通、电脑后端在运行、后端能访问模型服务。电脑仅连有线网或进入休眠，都可能使当前局域网方案不可用。

目前是局域网开发部署，设备完整鉴权和固件在线OTA尚未交付。管理页口令只保护管理API，不能代表所有调试接口已鉴权。这里没有公网部署或账号系统的操作流程。

## 2. 启动与检查后端

普通PowerShell打开项目根目录，启动服务：

```powershell
Set-Location 'C:\Users\LENOVO\Desktop\deepseek-deskpet'
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

终端需要保持运行，Ctrl+C正常停止。当前隐藏启动的服务若已在运行，不要再开第二个8000服务。另开终端检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue
netsh wlan show interfaces
Get-NetIPAddress -AddressFamily IPv4 | Select-Object InterfaceAlias,IPAddress
```

`status=ok`表示后端响应，`deepseek_key=True`仅表示已配置密钥，不是实时验证额度；`devices_online=1`表示一台设备控制在线，不证明整条语音正常。8000已被其他进程使用时先核对归属，不盲目杀进程。

管理员终端首次按需放行8000入站（已有规则不重复添加）：

```powershell
netsh advfirewall firewall show rule name="DaFeiYu-Backend-8000"
netsh advfirewall firewall add rule name="DaFeiYu-Backend-8000" dir=in action=allow protocol=TCP localport=8000
```

电脑WLAN应连接设备所在网络。当前曾用地址`192.168.6.191`，以后以实际地址为准；建议路由器为该电脑保留固定租约，避免后端地址经常变化。不要在设备中填写127.0.0.1。

### 迁移到新电脑

先安装Python 3.11或以上和本项目需要的ESP-IDF（编译时才需要），在根目录创建虚拟环境并安装仓库依赖：

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

复制必要的数据库、私有配置和素材，重新确认WLAN地址/防火墙，再按配网步骤改设备引导地址。不要复制旧`.venv`来替代新机器安装。

## 3. 后端配置与凭据

环境变量优先于`backend/.env`；修改这些启动配置后须正常重启后端。常用项目如下，不在文档内填写真实密钥：

| 项 | 用途 |
|---|---|
| `DESKPET_DEEPSEEK_KEY` | ASR/Flash/TTS所用API Key |
| `DESKPET_DEEPSEEK_MODEL` | 当前为`deepseek-flash` |
| `DESKPET_DEEPSEEK_BASE` | API基址，默认`https://api.deepseek.com` |
| `DESKPET_DB_PATH` | SQLite实际路径，默认`backend/data/deskpet.db`；自定义建议绝对路径 |
| `DESKPET_ADMIN_TOKEN` | 可选的管理页口令；未设则自动生成口令文件 |
| `DESKPET_PUBLIC_HOST` | 回给设备的音频`host:port`，不是完整URL；留空按请求Host推断 |
| `DESKPET_DEVICE_TOKEN` | 现阶段不要直接开启来当作完整鉴权方案，设备控制Bearer配置尚无闭环 |

日常只改人设/声音等，使用管理页，不编辑`.env`。API密钥、管理口令、备份里的私人日程不发到公开日志或仓库。新机若改了引导地址，另核对`DESKPET_PUBLIC_HOST`没有残留旧IP。

## 4. 给设备配网/改后端地址

1. 先让后端监听8000，确认电脑WLAN地址。
2. 设备亮屏、录音/等待AI/播报/闹钟均结束后，按住**BOOT至少3秒**再松开。黑屏第一次只唤醒；停铃的第一次只停止，松开重按才进入配网。也可在主界面齿轮→网络→第一行请求同一配网流程。
3. 手机连接`Xiaozhi-XXXX`热点，在浏览器打开`http://192.168.4.1/`。这是配网热点名，不是规划中的Dafeiyu热点。
4. **先点“高级选项”**，在“自定义OTA地址”填写真实引导URL，例如`http://192.168.6.191:8000/xiaozhi/ota/`，点保存。
5. 再回“Wi-Fi配置”，选择2.4GHz Wi-Fi、填密码、连接。连接会跳完成页，因此先保存高级设置。
6. 保存后由你重启设备。设置不会热切换当前连接；应看到后端`ota bootstrap`、`ctrl online`、`snapshot`。

URL必须HTTP或HTTPS、ASCII≤255字节、固定`/xiaozhi/ota/`路径且有末尾斜杠；不填`/ws`、`/manage`、密码、Token或参数。HTTP对应控制WS，HTTPS对应WSS；HTTPS还需实际部署证书，语法支持不代表私有CA/TLS已验机。

错误地址不会偷偷回退旧IP。重新进配网页修正、保存、重启即可。清空自定义地址会恢复本版编译缺省`.191:8000`；不必擦NVS。热点约1秒后开始切换，“请求受理”不是“手机已能搜到热点”。详见[配网说明](network-config.md)。

## 5. 按键与屏幕

| 操作 | 当前行为 |
|---|---|
| KEY/GPIO18按住≥300ms | 请求录音；看到红点/LISTENING再说，松开发送 |
| KEY短按/双击 | 当前不增加业务动作；本轮负责人选择保持现状 |
| BOOT短按 | 停止/取消当前语音，启动阶段原配网入口保留 |
| BOOT亮屏空闲长按≥3秒 | 进入现有配网；忙碌时忽略 |
| BOOT双击 | 调试用途切换AEC；日常保持启用即可 |
| 黑屏第一次按键/整次触摸 | 只唤醒，须松开后再操作 |
| 闹钟横幅时第一次按键/整次触摸 | 只停止当前及同批已到点待响项，须松开再操作 |

实际录音最长60秒，到点结束；要再说需先松键。慢连接期间已松键不会迟到开麦。未做按下预热/首字缓冲，所以不要在红点出现前抢说。

四页为主界面→月历→待办→天气。横滑切页；月历上下切月，没有点日期打开日程；待办上下翻页，每页3条；天气上下切详情。屏幕小，待办**双击整行**即可，不必精确点勾框。非主页闲置30秒回主页。

左上网络图标表示**后端控制连接**在线；警告符号表示未连，不是Wi-Fi信号格。电量图标约10秒刷新，`?`表示设备没有提供数值；详细百分比见设置→关于。

## 6. 日常语音指令

每次按住KEY说一轮，松开后等待回复。普通聊天使用Flash；可以接着问上一轮内容，后端最多保留6轮/6000字符、闲置10分钟清空，后端重启也清空。人设不等于可任意执行外部系统，目前只有实际工具目录中的操作能执行。

| 目的 | 例句 |
|---|---|
| 新增 | “记一下买牛奶”“记一下明天下午三点交作业” |
| 查询 | “我还有几件待办”“明天到期的有哪些”“继续” |
| 修改 | “把买牛奶改成买酸奶”“把交作业的截止改到明晚九点”“去掉买酸奶的截止” |
| 完成/恢复 | “买酸奶完成了”“把买酸奶恢复成未完成” |
| 删除 | “删除买酸奶这条待办” |
| 批量清理 | “清掉已完成的待办”“所有待办全部清空” |
| 确认/取消 | 听清条数后60秒内下一轮“确认删除”，或“取消”；“好”不代替明确确认 |
| 撤销 | 成功语音修改后5分钟内“撤销刚才的操作” |
| 天气/日程 | “武汉今天天气怎么样”“明天有雨吗”“今天有什么日程”“11月30日有哪些日程” |
| 设备 | “现在音量和亮度多少”“音量调到40”“亮一点” |

标题有多条匹配时不会随便改第一条，需要说清对象。查询会报完整数量，一次最多播3条，可继续。设备最多显示24条，后端保留其余，页头会说明已显示/总数。

撤销只针对最近一次成功语音修改；后续触摸、清理等写入会让旧撤销失效，不覆盖新数据。它不是无限历史，也不等于撤销全部多工具操作。单次修改和批量删除的确认规则以工具回执为准，混合指令中失败/待确认会停止后续动作。

每天**04:00删除已完成或已过期的待办，未完成但过期也删**；无截止且未完成保留。这是既定规则，不是异常。后端停服跨过04:00目前没有补清理，下一次运行中的04:00再执行；自动清理不提供5分钟语音撤销。

### 触摸勾选的保存状态

双击后行标题暂用强调色、页头“正在同步”，此时保持上次勾选、不提前翻转或播放happy。仅一个修改在途，先等这一条；收到服务端快照且状态吻合才完成。发送被拒绝时不改变原状态；断线或3秒未确认恢复最近服务端显示，并提示“未确认，请核对”。3秒阈值由已有250ms计时器检查，不是硬实时承诺。

超时不代表服务端一定没写入，不自动重发；迟到的新快照仍按真实值显示。连接恢复后先等新快照再双击。可用语音查询核对真实状态；不要因本地提示失败便断言数据库没有保存。详见[ADR-022](../dafeiyu-deskpet-docs-v1/docs/adr/ADR-022-todo-delivery-feedback.md)。

## 7. 闹钟

可说“两分钟后提醒我喝水”“每天早上七点叫我起床”“工作日八点提醒上课”“周末九点提醒吃饭”，以及查询、改时、启用/停用、删除、明确确认和最近操作撤销。最多20项（含停用），只支持单次/每天/工作日/周末；不支持任意RRULE或每小时等复杂重复。

新建/改时/启用需要设备在线并确认保存。回复中的“已写库”和“设备已确认”是不同阶段；未校时、静音、未确认会说明。持续供电且此前已校时/保存，断网仍可本地响约3秒；冷启动离线没有有效时间，不能保证响。忙碌最多等120秒，过窗记错过，不补响整夜历史。

音量0仅亮屏/横幅。横幅约10秒，首个KEY/BOOT/整次触摸停止，松开再操作；工作日/周末后续重复保留。**待办截止不会自动响铃**，要响请明确设置闹钟。删除/停用未送达设备时，旧镜像仍可能响，务必听清回执。详见[闹钟手册](alarms.md)。

## 8. 改人设、音色与能力开关

本机打开`http://127.0.0.1:8000/manage`；手机打开`http://电脑WLAN地址:8000/manage`。未设置管理环境口令时，根目录复制自动口令到剪贴板：

```powershell
Get-Content -Raw backend\data\manage-token.txt | Set-Clipboard
```

粘贴登录，不把口令放URL。自定义数据库时口令在数据库同目录；设置了`DESKPET_ADMIN_TOKEN`则用那个值。

选择真实设备ID，加载后编辑名称/Prompt（≤2000字符）、stella女声或tide男声、正式回答思考开关、80–400字回答上限、语音待办和闹钟各自的查询/修改权限。试听在浏览器播放，不在设备播放，会调用TTS；单次文字≤80字。

保存下一轮生效，不刷机/不重启。保存、恢复默认和清对话都会清近期历史，但不删除待办/闹钟。关闭闹钟语音修改不等于停用已有闹钟，应先明确停用并取得回执。冲突时重新加载，不覆盖另一个页面的新设置；刷新页面需重新登录，口令不持久存浏览器。

人设示例：“你叫大肥鱼，平时说话简洁自然。称呼我为主人。解释技术时先给结论，再给必要步骤。”业务校验和工具权限仍由后端执行，Prompt不能开启未实现的搜索、音乐或代码执行。更多接口见[管理页说明](manage-ui.md)。

## 9. 设备设置与自定义主题

主界面右上齿轮→主题/音量/亮度/网络/关于。左上返回，先退设置列表再退主页；闲置30秒关闭。三套内置为深海、纯黑、暖光；选中立即应用并存NVS，重启保持。SD自定义最多8套，卡根目录`theme/<id>/theme.json`，每个≤4KiB，重启识别；格式和示例见[主题说明](themes-settings.md)。

音量0–80、亮度10–100，每步10。0为本次运行静音，上游重启会把0恢复到10，不能承诺重启静音。亮度设置与夜间熄屏相容，不把夜间0写回个人亮度；关于显示真实设备/SD信息，素材暂无独立发布号。

## 10. 天气与日历数据

天气目前固定武汉华科坐标，约15分钟后台刷新。主页数据、详情五行都来自同一真实快照；缺失为`--`。风单位km/h，与[Open-Meteo官方API默认单位](https://open-meteo.com/en/docs#api-documentation)一致。三日条用MM-DD，不把旧缓存叫成今天/明天；底部保留更新时间。旧数据或控制离线时变暗并标离线；限流时继续显示旧值，不会凭空更新日期。

日程需要先导入真实ICS，当前没有持续订阅拉取；重复规则RRULE不展开，查询会说明。设备月历只显示有事件圆点；语音可查单日，最多播3条、说明完整总数。导入到错误设备ID不会出现在当前设备。

维护者可在本机导入自己的ICS文件（**会写真实日程**，不要用演示文件）：

```powershell
$deviceId = '替换为管理页中的真实设备ID'
$body = @{ics_text = Get-Content -Raw -Encoding UTF8 .\my-calendar.ics} | ConvertTo-Json -Compress
Invoke-RestMethod -Method Post -Uri ("http://127.0.0.1:8000/api/v1/calendar/import?device_id=" + [Uri]::EscapeDataString($deviceId)) -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

新增记录后推月历；原导入去重不代表完整日程编辑/删除/订阅功能。跨月只切月历显示，其他月份缺少事件数据时不编圆点。查询当天日程不等于到点自动提醒。

## 11. 夜间与断网

上海时间22:30–07:00停显、亮度0，首触只唤醒，夜间空闲30秒再黑；07:00不自动亮，手动唤醒后白天常亮。录音/等待AI/播报、配网等忙碌时不会按空闲熄屏。旧5分钟自动关机已移除，CPU light sleep/低电策略还没做，不据此承诺电池续航。

持续供电断网时已有时钟继续走、已加载页面可看、已保存闹钟按本地时间运行；不能识别新语音或离线修改待办。2026-11-27版按ADR-023增加冷启动显示缓存：装有可写FAT32 SD时，正常联网同步后自动保存最近24条待办、天气和月历；不用配置开关。

以后冷启动离线，匹配本设备及完整后端引导地址的有效缓存会显示“离线缓存”。待办可翻页但不能勾选，天气保留旧更新时间，月历可浏览。**时钟未授时仍为`--:--`，没有今日高亮，也不能据此保证冷启动离线闹钟**。缓存不在设备执行04:00清理；联网后每类实时快照（包括空列表）替换旧内容。

写盘合并门槛是最后一次变化后10秒，网络建连阻塞/慢卡可能延后；正常可从monitor看到`display cache flush: saved`。断电可能丢最后尚未保存的显示变化，后端数据不受影响。无卡、坏缓存或换了后端地址就等待同步；无须擦NVS。两个文件是SD根目录`dfy-cache-0.bin`、`dfy-cache-1.bin`，逻辑总长度5,972 B，FAT实际占簇另计。损坏一槽可回退另一槽，不能保证整卡损坏恢复。

需要清除设备旧显示副本时，先断电，再用读卡器仅删除上述两个文件，插回并启动；不删主题、表情或其他文件。重新联网后会自动生成。文件含待办标题等个人显示数据，转交SD前可按此清理。本版软件检查已完成，实际冷启动恢复/重连覆盖和SD调用栈余量仍待验机。

## 12. 固件编译、刷写与素材

在根目录加载环境后按固定板型构建：

```powershell
$setup = Get-Content -Raw -Encoding UTF8 tools\idf-env.ps1
Invoke-Expression $setup
Set-Location firmware
& $script:IdfPy scripts\build.py waveshare/esp32-s3-touch-amoled-2.16 --name esp32-s3-touch-amoled-2.16
```

确认构建成功后，由负责人在已加载ESP-IDF环境的`firmware`终端执行一直使用的命令：

```powershell
idf.py -p COM3 flash monitor
```

Ctrl+]退出monitor、释放COM3，再交给日志工具。不要同时开两个串口程序。Agent只提供代码/命令和分析，不替你烧写、复位、按键或拔插。当前不需要`erase-flash`，它会丢Wi-Fi、地址、主题和本地闹钟镜像。

app来自`firmware/build/xiaozhi.bin`，assets来自`generated_assets.bin`，两者分区分别4,128,768 B与8,388,608 B；预算和最新实数见HANDOFF §7.23。2026-11-27已统一根Git仓库，固件是普通目录，所有源码一起提交；迁移前固件历史保留在本机备份。发布时记录根仓库提交号、工作区是否干净和产物散列，详见[仓库迁移记录](repository-layout.md)。

SD卡为FAT32，素材根目录`pet/<state>/pack.bin`与`index.json`，生成结果在`tools/sd-stage`。SD缺素材时回退assets。自定义主题目录另见上节；`/music/*.ogg`尚不能播放，不要照未来规划拷歌后当成硬件坏了。

维护者更新素材用`tools/emoji_pipeline.py`；更新中文固定文案后用`tools/gen_fonts.py`，再标准构建。大字库/表情进入assets或SD，不塞app；补动画用同图局部编辑，避免独立图切换抖动。不要运行出厂整片恢复来升级普通版本。

## 13. 备份与恢复

SQLite是业务真源，包含待办、日程、闹钟和人设；`.env`、管理口令、SD素材另行私下保存。近期对话和删除确认在内存里，重启会清空。设备NVS镜像不能替代后端备份。

**在线备份用SQLite backup API，不只复制正在运行的deskpet.db**（WAL可能还有新数据）。在`backend`目录运行以下代码，读取实际配置，不打印密钥：

```powershell
$OutputEncoding = [Text.UTF8Encoding]::new($false)
@'
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
import uuid
from app.config import settings

source = settings.db_path.resolve()
if not source.is_file():
    raise SystemExit("数据库不存在，未创建空备份")
folder = source.parent / "backups"
folder.mkdir(exist_ok=True)
target = folder / ("manual-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8] + ".db")
target.touch(exist_ok=False)
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(target)) as dst:
    src.backup(dst)
    result = dst.execute("PRAGMA quick_check").fetchone()[0]
    if result != "ok":
        raise SystemExit("备份校验失败，请保留现场核对")
print(target)
print("quick_check=ok")
'@ | .\.venv\Scripts\python.exe -
```

完成后只把打印路径和quick_check=ok当作本次备份成功；额外计算散列可用`Get-FileHash -Algorithm SHA256 -LiteralPath '备份绝对路径'`。大版本升级、迁移或恢复前各留一份，不覆盖旧备份。

恢复旧库属于有意回退真实数据：先停所有使用该库的后端，保留当前一致性备份和日志，核对目标库quick_check；使用SQLite backup API恢复，不能在线覆盖db或乱删wal/shm。整库恢复会恢复备份时的闹钟，可能与设备NVS的版本/内容冲突；**当前没有安全的一键整库恢复按钮**，应由维护者对齐数据库/闹钟镜像、重新核对ACK及闹钟清单后再用，不承诺只换文件便恢复正常。不要为解决版本冲突擦设备NVS。本手册不提供会直接覆盖当前业务库的一键命令。

若仅改坏人设，在管理页“恢复默认”即可，无需恢复数据库。若改错待办且仍符合5分钟/版本条件，先语音撤销。网络改错则走配网页，不恢复业务库。

## 14. 日志与常见故障

后端前台终端保留业务回执日志；当前隐藏服务的本轮记录为`tools/codex-backend-observer-server.log`与`.err.log`。它们是运行记录，不是永久服务名。设备信息可本机只读查看`/api/v1/devices`，但部分遥测字段没有周期上报时可能为空，不据此判断硬件坏。

| 现象/日志 | 先做什么 |
|---|---|
| 时间--:--、无天气/日程 | 查电脑WLAN/IP、8000监听与health、后端控制在线；冷启动未授时可能一直等待 |
| `connect_failed native=113` | 先查电脑是否仍连设备所在SSID、引导地址IP是否变；曾多次是电脑WLAN掉线 |
| health正常但0在线 | 设备Wi-Fi/地址、同网可达性、防火墙、串口连接日志依次核对；health不证明设备能访问 |
| `invalid backend URL` | 回配网页改固定路径/格式并重启；不清库 |
| `todo.set queued` | 只表示入队；继续看state confirmed或超时、后端todo.set/pushed ui.todo |
| 待办未确认 | 不假定后端没写，先查询真实状态/等新快照；不反复自动重发 |
| 天气变暗/旧数据/HTTP429 | 保留上次预报是预期降级；等待源恢复，不高频强制刷新 |
| 闹钟只亮屏 | 查音量0、clock_valid、设备保存ACK、实际到点/忙碌；不会由待办截止自动响 |
| 管理页401/409 | 401核对口令来源；409重新加载新版本再编辑 |
| 连续重启并有`xPortCheckValidTCBMem` | 旧闹钟首版已修内部RAM分配，核对新固件；不要先重配Wi-Fi或擦NVS |
| 表情不显示 | 查SD/asset包存在与FishAssets解码日志，字体/表情版本与固件配套 |

抓串口前先关monitor。不加主动复位参数的监听例子（根目录，使用含pyserial的IDF Python）：

```powershell
$setup = Get-Content -Raw -Encoding UTF8 tools\idf-env.ps1
Invoke-Expression $setup
& $script:IdfPy tools\serial_log.py -p COM3 -s 120
```

`--reset`会复位设备，是否加它由负责人决定。无COM3/端口占用时先保留原错误，不推断成配网坏。以同轮设备日志、后端回执和真实屏幕/声音定位，不凭一行日志猜原因。

## 15. 维护节奏与尚未开放的功能

日常：电脑后端保持运行，实际用不到时正常退出；确认网络稳定和磁盘余量，重要日程/闹钟修改听清保存回执。配置/依赖/数据升级前备份，更新后只做必要检查，不为验收向业务库灌演示数据。

目前已有一轮72小时PC只读资源观察：`tools/backend-observer-active.json`记录启动身份，`tools/backend-soak-20261126.jsonl`为采样，默认10分钟一次，计划2026-11-29 20:54结束。查看`Get-Content tools\backend-soak-20261126.jsonl -Tail 3`即可，不必另开观察进程。关机/休眠/后端重启会留下缺口，不等于整个设备测试通过；停止方法和容量上限见[观测说明](backend-observation.md)。

尚未开放：真正固件OTA/回滚、完整设备鉴权、冷启动可靠时间、维护自检、CPU休眠/低电、音乐/白噪音、语音备忘、敲击互动、完整番茄钟/自动轻提醒、通用联网执行。流式TTS是负责人暂缓项；日期详情、唤醒词和Hermes默认分流不应擅自补回。后续开发以[计划差距清单](plan-audit-2026-11-26.md)为入口，逐项完成并更新本手册。

SD离线显示缓存按已批准[方案](offline-cache-proposal.md)/ADR-023实现，操作见§11；它不包含RTC授时，不把冷启动旧显示当成实时数据。
