# 两本小说对读

同一书库的 Web 与 Android 按打开普通阅读器时的 `book_key` 恢复一组对读。左右作品均可更换。同名或已关联的版本用各自书库 key，读者明确选择第二本。对读独立保存各书的位置，退出回到此前的普通阅读位置。

| 调用 | 用途 |
| --- | --- |
| `GET /api/books` | 从 `books` 选择具体版本，`done > 0` 表示有本地正文。用作者、来源、已有版本标签及 key 区分同名项 |
| `GET /api/edition-links?kind=novel&key=<key>` | `editions` 里的 `label` 与关联版本供优先展示 |
| `GET /api/books/<key>` | 读取该侧目录，使用有唯一稳定 URL 的已下载项 |
| `GET /api/books/<key>/chapter/<index>?chapter_url=<编码后的 URL>` | 按地址复核章节。确认 `downloaded`、`url`、`revision` 后显示真实 `content`，目录重排以返回的 `index` 为准 |
| `GET /api/books/<入口 key>/parallel-reading` | 读取最近组合和当前两部书的已存位置 |
| `POST /api/books/<入口 key>/parallel-reading` | 传 JSON 修订号和要改变的字段，原子保存，成功返回与 GET 同形 |

首次读取示例（入口书为 A）：

```json
{"ok":true,"revision":0,"left_key":"A","right_key":null,"active":"left","positions":{}}
```

POST 必传整数 `revision`。可选 `left_key`、`right_key`、`active` 和 `positions`。两侧须为不同作品，右书可为空，此时 active 须为 left。互换时一次提交两侧的 key，并将 active 指向之前正在读的作品。未传字段沿用已有值。只传发生变化的位置，键须属于提交后的两侧。例如：

```json
{"revision":3,"positions":{"B":{"chapter_url":"urn:example:chapter:2","index":2,"revision":"<章节接口的64位小写摘要>","paragraph":5,"fraction":250}}}
```

`index` 从 1 开始，仅作序号提示。`paragraph` 从 0 开始，-1 表示章标题。段落按换行切分，去首尾空白、忽略空行，依 `skip_title` 去掉重复标题；内嵌插图占一段。`fraction` 是当前段内已滚过的高度比例，以 0–1000 表示。服务按章地址复核并保存当前序号。换走一本书后再选回，可取回该书之前的对读位置。

首次对读以入口书当前可见段落起读；另一侧优先取该书普通续读位置，尚无进度才打开首个可读章。再次打开优先用对读记录。内容摘要变化、章节失去唯一身份或本地缺正文时，在该侧提示重新选章，不自动覆盖旧位置。宽屏独立滚动；窄屏只显示活动侧，切换侧时保留原处。关闭前提交已显示正文的最后位置。失败保持可重试状态。

并发写过期返回 409 和 `code: session_changed`，客户端重新读取后再操作；章内容或身份已变化返回 409 和 `code: position_changed`。无效参数 400，入口书或新选的本地作品缺失 404，记录损坏或存储失败 503。异常 JSON 含 `error`。

无痕阅读沿用现有约定，隐藏会自动保存位置的对读入口，无痕请求提交对读位置会收到 409（`private_reading`）。
