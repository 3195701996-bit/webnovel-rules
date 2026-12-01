# 收藏作品的新章通知

设备在用户开启通知并授权后请求 `GET /api/manga/favorites/notifications`。这次返回当前起点，`items` 为空。收藏检查仍由现有单书或整架 `POST /api/manga/favorites/check-updates` 流程触发。首次成功检查建立目录基线。随后成功检查中具有明确身份的新增正篇和番外可以提醒，旧未读、补页、歧义和检查失败均不产生事件。

继续读取使用 `GET /api/manga/favorites/notifications?after=<cursor>&limit=30`。每页默认 30 项，最多 100 项。游标是不透明字符串，按原样保存和传递。

```json
{
  "ok": true,
  "cursor": "<下一游标>",
  "has_more": false,
  "items": [{
    "event_id": "<64 位小写十六进制>",
    "cursor": "<已处理本项的游标>",
    "source": "xkcd",
    "comic_id": "harbor",
    "chapter_id": "chart-2",
    "index": 1,
    "title": "港区图记",
    "label": "第2话 海图",
    "cover": "/api/manga/xkcd/harbor/cover?catalog=local"
  }]
}
```

`event_id` 由规范来源、作品、订阅和章节 ID 确定。阅读使用返回的来源通道和精确章节 ID；`index` 是当次目录中的零基序号。封面仅使用本地缓存或个人封面，无图时为空字符串。

设备成功显示一项后可保存该项的游标，处理完本页后保存响应游标。`has_more` 为真时继续取下一页。设备应串行处理同一偏好和游标，以事件 ID 去重。取消授权或关闭后停发；再次开启时重新取起点。HTTP 400 表示输入无效，409 表示本地通知记录已更换，503 表示当前读写失败。503 后从原游标重试。
