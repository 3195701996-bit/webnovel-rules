# 083 桌面自动备份

桌面设置 › 存储与连接 › 自动备份与恢复。计划默认关闭，使用引擎所在机器的本地时间。已启用时，当天到点或错过后启动会执行一次；停机多日只补当天。当天失败可手动重试。移动端沿用系统文件选择器和原生恢复事务。

| 方法与路径 | 行为 |
|---|---|
| GET /api/backups | 返回 `config{enabled,time,keep}`、`zone`、`points`、`last_success`、`last_failure{at,reason}`、`pending`、`excluded`。无记录时相应值为 null |
| PUT /api/backups/config | JSON `{enabled:true,time:"03:00",keep:7}`，保留 1 至 30 份，返回当前状态 |
| POST /api/backups | 立即生成并校验，成功返回 201 和当前状态。达到保留上限时，在新包发布的同一事务内清理最老的包 |
| GET /api/backups/<id>/file | 下载所选恢复点的 v1 ZIP |
| GET /api/backups/<id>/preview | 只读对照，返回 `revision`、`rows[{action,category,path,record,before,after}]`、`excluded`。书签逐条显示，批注以作品版本及批注 ID 匹配 |
| POST /api/backups/<id>/trial | JSON `{revision}`。把配置复制到私有临时库，执行原恢复事务，从临时库读回分组、进度、批注等记录。返回 `{ok:true,restored,records}`，随后清理临时目录 |
| POST /api/backups/<id>/restore | JSON `{confirm:"<同一 id>",revision}`。在原恢复事务锁内重新核对本机记录。成功返回 `{ok:true,restored:文件数}`，缺失或过时的修订返回 409，恢复点已轮转返回 404 |

### 恢复前预演（#158）

设置中选择恢复点可展开差异。新增、替换、随文件替换移除、保留本地编辑、包外保留与相同分别计数。同一条批注保留本机编辑；普通书签和进度沿用整文件替换。正文与媒体继续沿用原库，试恢复只复制配置及批注所需的作品版本身份。退出预览丢弃本次选择。正式恢复需要明确确认。

Android 的自动恢复点和系统文件选择器都进入同一预览。预览绑定 v1 清单、包内内容及本机业务记录；正式确认沿用停引擎、原生恢复事务、重连流程。隔离试恢复不切换正在使用的书库。

漫画进度同时显示本机与备份的章名、页码及有章节 ID 的已读数。即使双方都停在同一页、已读数相同，也会列出各自独有的已读章节。每侧最多举出三话，超过时附总数。仅认领续读位置且尚未打开该页时，该话不计入已读。

手机尚未提交给引擎的离线翻页记录也参与比较。预览、取消、隔离试恢复和拒绝过期确认均保留这些原始记录。Chrome 测试核对了同一停点、不同跳读章节的画面对照，iQOO 独立书库逐文件比对了试恢复前后的内容。[浏览器与共享服务用例](../../tests/test_restore_review.py) · [Android 真机用例](../../android/app/src/androidTest/java/com/webnovel/mobile/OfflineMangaBackupDeviceTest.kt)

每个恢复点有独立 `id`、`created`、压缩包字节数 `bytes` 和按类别统计文件数的 `inventory`。备份页可见时每 15 秒刷新记录，保留尚未保存的计划输入。失败记录独立于最近成功点。包和索引存于 `WR_DATA_DIR/config-backups/catalog.sqlite3`（未指定时使用应用数据目录）。可从所选恢复点下载独立 ZIP。桌面和手机的计划与目标目录各自管理。

## 与 Android Backup.kt 的互通

沿用 `format=1`、`app=com.webnovel.mobile` 和 `manifest.json`，每个条目带相对路径、解压大小和 SHA-256。桌面将 `sources/*.json` 映射到实际 `SOURCES_DIR`。固定项包括小说进度、段落书签、清洗例外、个人书架、保存的搜索、来源分组、阅读状态，以及漫画书签、书库、历史、收藏。按版本另收逐章订阅、漫画个人资料与自选封面、小说划线与批注的业务 JSON。恢复批注调用共享的 `annotation_archive.prepare_restore`，本机同一批注的现有修改优先。

包及清单解压后合计最多 64 MiB，普通单文件 16 MiB，个人漫画资料 6 MiB，清单 2 MiB。配置含清单最多 128 项，逐章订阅、个人漫画资料、小说批注各最多 2048 项。排除正文、原始 TXT、漫画章节图、缓存、日志、回收站和白名单外的设置。恢复只触及所选包列出的路径。

桌面恢复先将待写文件和原件副本暂存到各目标所在的文件系统，写入恢复日志后逐项原子替换。提交前中断会在引擎启动或处理下一次数据请求前回滚；已提交事务只清理暂存。回滚遇到另有变更的文件时保留现场并返回错误。
