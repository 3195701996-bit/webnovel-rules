# 临时无痕阅读（109）

从作品详情的更多操作选择「无痕阅读」。模式属于当前阅读器实例和版本。可从原续读点起读，浏览其他章节、页或段落后，退出回进入时的作品详情与目录范围。普通阅读重新读取当时最新的记录。

| 入口 | 契约 |
|---|---|
| Web | 小说 `/reader/<key>?private=1`，漫画 `/manga_reader?source=…&cid=…&private=1`。本地入口保留 `catalog=local`。刷新或切章仍为无痕 |
| Android / 共享 API | 请求可带查询参数 `private=1` 或请求头 `X-Reader-Private: 1`。内容、目录、原进度和已读集合沿用原读取接口 |
| 无痕写入 | 下列 POST 在处理前返回 HTTP 409 与 `{"ok":false,"code":"private_reading","error":"本次无痕阅读不保存阅读记录"}`。客户端丢弃该无痕事件，不排队重试 |

受保护的写入包括小说 `/api/books/<key>/progress`、漫画 `/api/manga/history`、小说 `/api/books/<key>/recap/passages`、`/api/reading-stats/intervals`、`/api/book-activity/sessions`、`/api/read-lists/<id>/position`、`/api/reading-position/apply`、`/api/home-libraries/<id>/sync-progress`、`/api/books/<key>/parallel-reading` 和 `/api/manga/<source>/<cid>/download/reading-priority`。Web 同源阅读器来源地址也可识别无痕标记。

客户端在收集阅读事件时就跳过记录，覆盖翻页、切章、自动阅读、前后台、离开和恢复联网。阅读器临时位置可保存在内存。设备的离线续读游标、阅读统计待传队列、朗读停点和本地续读副本均保留原值。退出无需服务端请求或回填快照，多窗口普通阅读仍可推进。

作用范围是应用的自动阅读记录。用户主动保存的笔记、书签和偏好沿用各自操作，浏览器导航、内容缓存和服务器访问日志按原机制工作。
