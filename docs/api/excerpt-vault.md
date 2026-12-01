# 摘录持续投递到 Markdown 目录（#094）

两端共用既有小说批注 API。以下文件约定用于用户选定的本机目录或 Android 文档树。投递范围是读者选中的版本和摘录，个人想法默认关闭。一次性 Markdown 导出继续使用原文件名。

## 共享数据和回指

| 操作 | 契约 |
| --- | --- |
| 枚举 | `GET /api/books` 取 `books[].key`，`GET /api/books/<key>/annotations` 取 `{ok,items}`。每项有 `id,revision,url,title,quote,note,color,chapter_revision,start,end`，可含 `tags` |
| 生成当前版本的 Markdown | `POST /api/books/<key>/annotations/export`，JSON 为 `{"items":[{"id":"…","revision":"…"}],"include_notes":false}`。取 `markdown`；409 时刷新枚举并重新评估 |
| 删除原批注 | `DELETE /api/books/<key>/annotations/<id>?revision=…`，成功返回 `{"ok":true}`，旧修订返回 409。这是读者在原书主动删除批注时使用的接口 |
| 核对原文 | `POST /api/books/<key>/annotations/<id>/resolve`，请求 `{}`。从 `location` 取当前 `url,index,revision,start,end,quote`。若无法唯一定位，保留摘录并显示原因 |
| 跳转 | Web 使用阅读器所在源的 `/reader/<key>?annotation=<id>`，Android 使用约定的 `webnovel://annotation/<key>/<id>`。分别对 key、id 做 UTF-8 URL 组件编码。链接里只放稳定身份 |

同名版本分别使用自己的 `book_key`。编辑批注保留 `id`，变更 `revision`。旧库没有批注删除墓碑。即使枚举缺项或作品返回 404，也保留目标文件；可以提示源缺失。用户关闭持续投递即停止更新。如果读者另行明确要求移除已投递内容，只移除经过验证的受管块，保留文件和块外字节。

## 文件、写入与重试

`token = hex_lower(SHA256(UTF8(book_key + U+0000 + id)))`。文件名为 `webnovel-<token>.md`，同一摘录编辑、书名变化和重试都使用同一文件。每个文件只投递一条，块内容按 UTF-8、LF 生成。

```text
<!-- webnovel:begin:v1:<token> -->
<该单条摘录的导出 markdown，结尾留一个空行>
[回到原文](<该端可打开的链接>)
<!-- webnovel:end:v1:<token> -->
```

标记必须各自独占一行、各出现一次、顺序正确。受管字节从开始标记首字符到结束标记末字符。新文件末尾加一个 LF。已有文件的块前、块后字节原样保留，包括 BOM 和换行。使用导出接口已经转义的引文与个人想法，避免正文形成标记或链接。

1. 按目标目录和 token 记录投递状态。一次操作先保存待写块的摘要、目标修订和旧块的成功摘要。恢复中断操作时先读取目标。
2. 目标块已与待写块完全相同，直接确认；仍与上次成功块相同，才替换它。首次写入可新建文件。遇到同名的既有文件且未能确认归属、标记损坏、用户改了块或目标被用户移走，保留现状并提示处理。
3. 完成写入并回读核对后，再推进已投递修订。目录授权失效、容量不足、读取失败或中断保留待处理状态。重新授权、重新检查后再试；不要在每次失败时新建带数字后缀的文件。

## 桌面 Web 的运行范围

在设置的「关联服务」中打开「摘录同步到 Obsidian」。桌面浏览器须支持目录读写、独占写入和安全上下文（HTTPS 或本机回环地址）。目录授权、所选摘录和写入记录保存在当前浏览器配置中。目录授权过期时，可在同一设置页恢复授权后重试。

开启「持续同步」后，设置页、书架、小说详情或普通小说阅读器在前台可见时会检查更新。关闭这些页面后暂停，重新打开会继续核对。外部 Markdown 中的回链指向写入时的服务地址，打开时需要能访问该书库并具备相应的阅读权限。
