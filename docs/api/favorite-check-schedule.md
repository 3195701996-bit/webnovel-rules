# 收藏追更检查计划

书架 › 收藏 › 追更收件箱 › 检查计划。使用现有管理鉴权。范围为支持在线查更的漫画收藏。小说书库已有的自动追更独立运行。

## 读取与保存

`GET /api/manga/favorites/check-schedule` 读取，`POST` 同一路径提交完整设置。首次读取的 `revision` 为 0，默认关闭。下例仅列请求字段。

```json
{"revision":0,"enabled":true,"time":"08:30","scope":"shelves","shelf_ids":["later"],"skip_unread":true}
```

| 响应字段 | 含义 |
|---|---|
| `ok, revision, enabled, time, scope, shelf_ids, skip_unread` | GET 和 POST 成功均返回完整设置，已保存更改会增加整数修订号 |
| `timezone` | 引擎当地时区的显示名。每日按当地民用时间执行 |
| `shelves` | 可选分组 `[{id,name}]`。按稳定 ID 选择，支持手动分组、智能分组、稍后读。已删除的 ID 可能仍在计划中 |
| `next_run_at` | 下个计划时刻的 Unix 秒数，关闭时为 null。到点等待引擎时可能早于当前时间 |
| `last_run` | 无记录为 null。否则含 `date`（当地 YYYY-MM-DD）、`status`、`succeeded/failed/skipped/pending`（作品数）和 `error`（可显示文本） |

范围 `all` 须带空数组，`shelves` 须选择至少一个 ID。多个分组取并集，再与当前在线漫画收藏相交。仅在分组里的作品不会自动加入收藏。删除分组会缩小范围。积压条件使用本地目录与实际阅读记录，尚无本地目录时沿用已记录的未读数。无已知积压的收藏可建立首次目录。

400 表示输入错误。409 表示计划已被改动，客户端保留草稿，重读并让用户再次确认保存。存储不可用返回 503。相同设置和当前修订号重复保存不会重排时间。

## 运行语义

启用后首次从下一个设定时刻开始。引擎停止后，当天已到期的计划可在同日启动时补跑，往日漏跑不累积。重复时钟小时按当地日期只运行一轮，跳时按系统对缺失时间的前移规则处理。受管任务 `favorite-schedule` 遵循引擎后台任务开关。Android 系统唤醒后绑定同一引擎，由该任务认领当天的作品。

状态为 `running`（包含等待重试）、`done`、`partial`（仍有失败）或 `interrupted`（计划变更或跨日中止）。成功逐部登记，失败在五分钟后重试，单部每日最多尝试三次。停用或修改计划时，已发出的请求可完成，剩余项停止派发。重新收藏按新订阅处理。

客户端自动启动检查应使用 `POST /api/manga/favorites/check-updates?trigger=startup`。计划启用时返回 `{ok:true,scheduled:true,started:0,already_running:false}`。显式的手动检查保持现有无参数调用和返回值。

## 查更日期

`GET /api/manga/favorites/check-schedule/dates?page=1` 返回 `{ok,page,pages,total,items}`，每页 20 部在线漫画收藏。条目含 `source,comic_id,title,publisher_next_date,estimated_next_date,checked_at`。前两种日期为 YYYY-MM-DD，最近成功检查为 Unix 秒数，三者缺值各自返回 null。

出版方预告只采用适配器明确提供的日期，后续改期或撤回在下次成功检查后替换。历史估算至少需三个不同日期实际观察到新增正篇，取最近至多六个观察日之间的间隔中位数。只有实际章节目录参与未读与通知计算。

## Android 后台执行

原生「检查计划」和本机 Web 保存同一份设置。启用后手机按引擎返回的下次时刻登记非精确闹钟，到点交给要求联网的系统作业。应用进程已退出时，作业可以重新绑定引擎。关闭计划会撤销闹钟和作业。通知权限只影响通知展示，计划查更无需精确闹钟权限。省电策略、网络和系统后台限制可能推迟执行。[Android 闹钟](https://developer.android.com/develop/background-work/services/alarms)

系统强行停止应用后，重新打开可恢复下一次调度。应用内明确停止引擎时也暂停计划唤醒。设备启动、应用升级或时间变动时，接收器会重新核对已启用的计划。[Android 强行停止语义](https://developer.android.com/about/versions/15/behavior-changes-all#stopped-state)

### 隔离设备回归

在名为 `ReaderSchedule025` 的专用模拟器上安装 debug 和 androidTest 两个 APK。构建时用 Gradle 初始化脚本给 debug 的 `applicationIdSuffix` 设为 `.schedule025qa`。运行 `python3 android/tools/verify_favorite_schedule.py --serial emulator-端口`。脚本会清空该测试包，使用回环 Komga 夹具，并在系统唤醒期间从应用外只读检查 SQLite 回执。[设备测试](../../android/app/src/androidTest/java/com/webnovel/mobile/FavoriteCheckScheduleDeviceTest.kt) · [进程退出验收脚本](../../android/tools/verify_favorite_schedule.py)
