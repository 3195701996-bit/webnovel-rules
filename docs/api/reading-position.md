# 在另一版本找回续读位置

小说和漫画各有自己的阅读位置。当前作品和以前读过的版本分别传作 `work` 和 `previous`，格式为 `{"kind":"novel","key":"书库标识"}` 或 `{"kind":"manga","source":"来源","key":"作品标识"}`。全部操作使用 POST 和 JSON。

| 地址 | 其他参数 | 返回数据 |
| --- | --- | --- |
| `/api/reading-position/history` | 可传 `query,offset,limit` | `items,total,next_offset`。每项含 `work,title,chapter,position,updated_at` |
| `/api/reading-position/preview` | `previous`，可传 `query,offset,limit` 筛选当前目录 | `old,current,revision,suggestion,chapters,total,next_offset`。当前书还没有进度时 current 为空。suggestion 可为空 |
| `/api/reading-position/apply` | `previous,revision,chapter_id,position` | `chapter_id,name,index`，index 是从 1 开始的目标目录序号 |

章节含 `id,name,index,can_keep_position`。确认时 `position` 可为 `start`（从章首起）或 `previous`（使用旧版章内百分比或页号），后者需要目标章节支持。历史行的 position 是显示文本。updated_at 以 Unix 秒计，缺失的日期为 null。书名缺失的旧记录显示其作品标识。

读者先选择旧记录，再核对目标章和已有位置。两个版本的同名章只在可唯一定位时给出建议。翻页继续使用原查询和 next_offset，null 表示已到末页。目录、原位置或目标位置变化后，提交旧预览返回 409，需要重新核对。复制续读位置保留旧记录，漫画的已读集合继续依据实际阅读。
