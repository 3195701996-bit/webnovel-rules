# 漫画换源迁移

从目标在线漫画的完整详情进入“从其他来源迁入阅读记录”。接口只读取已缓存的目录，目标可以尚未下载。作品身份沿用阅读位置接口的 `{kind:"manga",source,key}`。以下接口均以 POST 接收 JSON，`work` 表示目标，`previous` 表示用户选定的原作。

| 路径 | 请求字段 | 成功响应中的业务字段 |
| --- | --- | --- |
| `/api/manga/source-migration/history` | `work,query?,offset?,limit?` | `items,total,next_offset`。每行含作品身份、书名、原话、位置文本和可空的更新时间，与阅读位置历史结构一致。 |
| `/api/manga/source-migration/preview` | `work,previous,query?,offset?,limit?` | `work,title,previous,old_title,old,current,revision,items,total,next_offset`。`old`、`current` 为续读记录，没有位置时为空。查询只筛选原话显示范围。 |
| `/api/manga/source-migration/apply` | `work,previous,revision,selected,cursor` | `ok,selected_count,cursor_updated`。数量为确认迁入的已读映射数，目标本来就读过的话也计入。 |

预览行含 `old_id,id,name,read,cursor,candidates`。客户端原样回传不透明的 `old_id`。每个候选含目标 `id,name,index,group,match,can_keep_page`。目录序号从 1 开始，`match` 为 `exact`（规范化名称相同）或 `number`（带类型的话号相同）。同号异名、重名和不同组的候选都由用户逐项选择。空候选表示保留原记录。翻页应沿用查询及返回的 `next_offset`，在同一 `revision` 下保留已有选择。

```json
{
  "work": {"kind":"manga","source":"mangadex","key":"estuary"},
  "previous": {"kind":"manga","source":"baozi","key":"harbor"},
  "revision": "<预览返回的修订>",
  "selected": [{"old_id":"<原已读记录标识>","chapter_id":"new-1"}],
  "cursor": {"old_id":"<原续读记录标识>","chapter_id":"new-3","position":"start"}
}
```

`selected` 只接受原记录中已读的话；可以为空。`cursor:null` 保持目标原有续读位置，单独迁入续读位置也可以。续读可选 `start`，或在 `can_keep_page` 为真时选择 `previous`。迁移页号表示用户确认的同一页码。不同来源的分页和画面内容可能不同。应用时重新读取目录和进度，校验整批映射后一次写入目标历史。409 后需重新预览和确认。原作、两边收藏、下载副本均保留。

MangaDex 的“编号: 标题”按来源返回的话号参与逐话核对。番外标题或番外分组不会因数字相同成为正篇的同号候选。读者确认的已读映射按目标 ID 保存。首次只下载同名的另一话时，本地详情会提示所选续读话尚缺；补齐后按确认的 ID 和页码续读。实际打开前，单独选择的续读话不会计入已读。[Android 首次下载与离线复验](../../android/verification/021-source-migration/README.md)
