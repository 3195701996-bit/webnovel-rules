# 在另一版本找回续读位置

小说和漫画各有自己的阅读位置。当前作品和以前读过的版本分别传作 `work` 和 `previous`，格式为 `{"kind":"novel","key":"书库标识"}` 或 `{"kind":"manga","source":"来源","key":"作品标识"}`。全部操作使用 POST 和 JSON。

| 地址 | 其他参数 | 返回数据 |
| --- | --- | --- |
| `/api/reading-position/history` | 可传 `query,offset,limit` | `items,total,next_offset`。每项含 `work,title,chapter,position,updated_at` |
| `/api/reading-position/preview` | `previous`，可传 `query,offset,limit` 筛选当前目录 | `old,current,revision,suggestion,chapters,total,next_offset`。当前书还没有进度时 current 为空。suggestion 可为空 |
| `/api/reading-position/apply` | `previous,revision,chapter_id,position` | `chapter_id,name,index`，index 是从 1 开始的目标目录序号 |

章节含 `id,name,index,can_keep_position`。确认时 `position` 可为 `start`（从章首起）或 `previous`（使用旧版章内百分比或页号），后者需要目标章节支持。历史行的 position 是显示文本。updated_at 以 Unix 秒计，缺失的日期为 null。书名缺失的旧记录显示其作品标识。

读者先选择旧记录，再核对目标章和已有位置。两个版本的同名章只在可唯一定位时给出建议。翻页继续使用原查询和 next_offset，null 表示已到末页。目录、原位置或目标位置变化后，提交旧预览返回 409，需要重新核对。复制续读位置保留旧记录，漫画的已读集合继续依据实际阅读。

重新导入本应用导出的 EPUB 修订本时，系统会核对旧文件的摘要、修订记录和章节标识。同名章节移位后，建议会指向它在新版中的位置。旧章被移除时留给读者手动选章。预览本身不会改写任一版本的进度。

## 小说下载前换源

从搜索结果打开小说详情、选定书源后，`POST /api/search-toc` 在可用来源返回章节时附带 `position_target`。原样作为上述三个接口的 `work` 传回，保留其中的 `catalog.source_uid` 和 `catalog.book_url`。应用从该书源已缓存的完整目录里按章名或地址找候选。源规则已变、目录已过期或用户停用该源时，先重新打开来源详情。

确认只保存新版本的章地址、章名与章内百分比。读者仍可决定是否下载。之后下载同一来源的书，即使目录重排，阅读器也会按已确认的章地址续读。目标章被删除或无法唯一定位时，会请读者重新选章。
