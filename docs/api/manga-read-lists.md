# 跨系列阅读清单 · Android / Web 接口

书架 › 收藏 › 阅读清单。清单项按数组顺序排列。卷册用 `target = {source, comic_id, chapter_id}` 三个字符串定位，清单项另有稳定 `id`。同一卷册可出现在多份清单，也可在同一份清单出现多次。作品版本标签来自既有版本资料。

| 方法与地址 | 输入 | 成功结果 |
|---|---|---|
| GET `/api/read-lists` | 无 | `{ok:true,lists:[{id,name,revision,position}]}` |
| POST `/api/read-lists` | JSON `{name}` | 201，新建空清单 |
| POST `/api/read-lists/import` | 原始 CBL/XML 字节，建议 `application/xml`，上限 2 MiB、3000 项 | 201 新建，200 打开相同输入已导入的清单。两者均为 `{ok:true,created,list}` |
| GET `/api/read-lists/<id>` | 无 | `{ok:true,list}` |
| GET `/api/read-lists/books?q=…&offset=0` | 本机卷册关键词和起始位置 | `{ok:true,books:[book],total}`，每页最多 50 个 |
| PUT `/api/read-lists/<id>` | JSON `{revision,name,entries:[...]}` | `{ok:true,list}`，返回新的整数修订号 |
| POST `/api/read-lists/<id>/position` | JSON `{entry_id,target}` | `{ok:true}`，记录这份清单读到的项 |

`list` 含 `id,name,revision,position,entries`。空清单创建也返回 `{ok:true,created:true,list}`。`position` 为上次读到的清单项 ID，初始为 null。沿用本机服务鉴权。

**条目与编辑**

- `entry = {id,spec,target,status,book,candidates,match_count}`。原始 `spec = {series,number,volume,year}` 均为字符串，缺值为空字符串。CBL 的 `ReadingList/Name` 和 `Books/Book` 决定名称和顺序。
- `status` 为 `ready`、`missing` 或 `ambiguous`。只有 ready 的 `book` 可打开，其余为 null。ambiguous 也涵盖唯一同名候选缺少卷次证明的情况，客户端应提示核对卷次。歧义行返回最多 20 个 `candidates`，其余可在本机卷册查询中选择。`book = {target,title,chapter,edition,filename,series,number,volume,year}`。
- 匹配系列名和期号，兼容“系列名 (卷)”；已知的卷、年份冲突会排除候选。CBL 明确指定卷时，自动匹配需要卷字段或系列名中的对应卷。已绑定卷册消失后保留原三元组和缺册位置。手动选择可指定其他本机卷册。
- 编辑提交完整有序数组。`{id}` 保留旧项，`{id,target}` 选择实际版本，`{target}` 新增；省略旧项即移出清单。命中旧 revision 返回 409，客户端应保留草稿并提供重新加载。400 表示输入无效，404 表示清单不存在。失败 JSON 含 `ok:false,error`。
- 对相同名称和有序书目字段重复导入会打开已有清单，保留后续手动排序、版本选择和阅读位置。不同清单各自记录位置。
- Android 使用 ready 行的实际 `book.target` 进入现有本地漫画阅读器；Web 使用 `/manga_reader?catalog=local&source=…&cid=…&chapter_id=…&read_list=…&list_entry=…`。解码并显示目标章的真实页图后上报 position，服务会核对卷册身份。普通页码续读沿用原阅读器。清单的下一项缺册或有歧义时停在该项供核对。

格式依据为 [Komga 官方阅读清单文档](https://komga.org/docs/guides/readlists/)。

互通实测从 CBL-ReadingLists 的同一提交取出 Watchmen、Vertigo 跨系列事件和 Hellboy 合订本三份清单，分别有 49、7 和 106 项。按 XML 原始顺序逐项核对系列、期号、卷与年份，空书库全部显示缺册。导入两册自制带 ComicInfo 的 CBZ 后，清单自动匹配到对应位置，重复导入保留上次阅读的条目。[原始清单版本](https://github.com/DieselTech/CBL-ReadingLists/tree/bce45c1129203621112faec8c9815832f20b295c)
