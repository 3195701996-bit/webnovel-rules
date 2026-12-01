# 本地有声书

- `GET /api/audiobooks` 返回 `{books:[book]}`。仅列出已确认的作品。
- `POST /api/audiobooks/preview` 接受 multipart 文件字段 `file`，单个 MP3 或 M4B 最大 2 GiB。返回 `{token,existing,book}`。临时令牌有效期 24 小时。
- `POST /api/audiobooks/import` 接受 JSON `{token}`，返回 `{ok:true,created,book}`。相同文件重复导入保留已有进度。确认前可用 `DELETE /api/audiobooks/preview/<token>` 取消。
- `GET /api/audiobooks/<id>` 返回 `{book}`。`GET` 或 `HEAD /api/audiobooks/<id>/audio` 按原始字节提供媒体，支持单段 Range 和 ETag。
- `POST /api/audiobooks/<id>/progress` 接受 `{position_ms,speed,revision}` 并返回 `{ok:true,book}`。范围为 0 到时长及 0.5 到 3 倍速。过期写入返回 409 和 `{error,book}`，供客户端重新核对。Web 可附同一播放器会话的 `writer` 和递增 `sequence`，用于归并离开页面时在途的最后一次保存。

`book` 含 `id`（文件 SHA-256 小写十六进制）、`title`、`filename`、`format`（mp3 或 m4b）、`size`、`duration_ms`、`chapters:[{title,start_ms,end_ms}]`、`position_ms`、`speed`、`revision` 和 `last_played`（Unix 秒，初始 0）。章节时间相对当前媒体开头。无章标时返回空列表。默认进度为 0 毫秒、1 倍速、版本 0。

两份验收文件均由本地生成的单音编码而成。M4B 第二章开始于 3250 毫秒。[无标签 MP3](../../tests/fixtures/audiobooks/harbour.mp3) · [带章标 AAC/M4B](../../tests/fixtures/audiobooks/harbour.m4b)
