# 单书阅读活动 · Web 与 Android

小说用 `{kind:"novel",key:book_key}`，漫画用 `{kind:"manga",source,key:comic_id}`。服务返回规范身份，小说的 source 为空字符串。沿用书库的 CopyManga 传输别名和 JM 标识归一化，Komga 的连接标识属于作品身份。书名仅供展示。

**查询**　`GET /api/book-activity?kind=…&key=…&source=…&order=desc&tz=Asia%2FShanghai&limit=40`。默认按时间倒序、UTC 分日、每页 40 条，limit 可取 1–100。顺序可选 asc、desc。

```json
{"ok":true,"work":{"kind":"novel","key":"example","source":""},"events":[],"next_cursor":null,"empty_reason":"no_dated_evidence"}
```

- 每条事件含 `id,type,at_ms,day,label,detail`。id 在版本内稳定且带版本前缀，可用于跨页去重。at_ms 为 UTC Unix 毫秒，day 是指定 IANA 时区的 YYYY-MM-DD。排序键为 (at_ms,id)，两个方向均为确定顺序。同日跨页时合并日期标题。
- 将 next_cursor 原样附加为 cursor。null 表示已到末尾。切换作品、时区或顺序要重新查询。翻页读取当前可证记录；其他窗口新写入的事件或更新的进度通过刷新首页查看。
- added 为可证入库时间，download 为最近一次下载登记，progress 为最近保存的进度。session 和 reread 是可见阅读会话；annotation、bookmark 是仍保存在这部作品下的个人划线批注、书签创建记录。编辑备注不会改变创建日期。
- 顶层 title 为可选展示名，缺少资料时为空字符串。全库阅读时长区间未保存作品身份，无法归属到具体版本。
- 有活动时 empty_reason 为 null。首页没有带日期的证据时为 no_dated_evidence。旧记录可能只有位置或文字；仅展示有依据的日期。网络失败、存储故障应分别显示失败/重试，不渲染成功空态。

**写会话**　`POST /api/book-activity/sessions`，Content-Type 为 application/json，沿用本机鉴权。

```json
{"kind":"manga","source":"local_cbz","key":"实际归档标识","session_id":"7d289212-a44f-42b5-9bbf-73032edd52d9","at_ms":1764684000000,"mode":"read"}
```

前台正文或解码页图首次实际显示后，记录一个 UUID 和发生时间。详情、预取、占位和失败均不产生会话。普通开始、续读或直接到第一章均为 read；只有读者明确选择从头重读时才用 reread。旋转、刷新或离线重试复用原 ID、时间和身份。服务接受过去的离线时间及最多五分钟的未来时钟偏差。成功与相同请求重放均为 200 `{"ok":true}`，相同 UUID 携带不同内容返回 409。无效参数或跨查询游标返回 400，存储故障返回 503。
