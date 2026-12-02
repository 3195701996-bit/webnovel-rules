# 匹配外部书目

Web 和 Android 的小说、漫画详情均可从「更多工具 → 匹配外部书目」进入。小说需要已有书库版本。原来的「刷新书名与作者」和「编辑漫画资料」仍可独立使用。

## 查询与选版

打开工具只读本地资料。用户提交后，服务向 Open Library 发送填写的 ISBN，或填写的书名与作者；两者同时填写时仅发送 ISBN。请求使用项目标识、进程内共用的每秒一次上限、按需翻页和缓存，遇到限流提示稍后重试。预览以公开作品号、版本号及封面号取资料。书库清单、路径、阅读进度和本地校订均留在本机引擎或用户自托管的引擎。[使用规则](https://openlibrary.org/developers/api) · [检索文档](https://openlibrary.org/dev/docs/api/search) · [版本记录](https://openlibrary.org/dev/docs/api/books) · [封面文档](https://openlibrary.org/dev/docs/api/covers)

搜索结果按出版者、出版时间、ISBN 和版本号区分。「同作其他版本」按需每次取 12 条。ISBN-10 与 ISBN-13 均校验，按 ISBN 检索时还核对所选版本自己的 ISBN。选版仅打开预览。小说可逐项采用书名、作者、简介和封面，漫画可采用显示名、简介和封面。作者使用作品检索记录提供的作者，封面仅取所选版本。版本缺简介时可展示同作简介并注明。出版者、日期、ISBN、版本号供辨版。

预览并列本地值与候选，每项默认不勾选。文字可在应用前校订。一次成功修改保留一个本机恢复点，重开工具可选「恢复匹配前资料」，确认前可取消。资料在预览后变动时需重读，恢复只还原仍等于上次匹配值的字段，提示保留其后的编辑。远端不可用时可重试，封面失败时仍可采用文字。退出预览不会写入。原文件、章节和阅读进度保持原有身份。

## HTTP

小说使用 `/api/books/<key>/catalog-match`，漫画使用 `/api/manga/<source>/<id>/catalog-match`。GET 返回 `{ok,revision,matched,restorable,current}`。POST 为 JSON 对象。

| action | 输入 | 成功结果 |
| --- | --- | --- |
| search | isbn 或 title、author | items 中每项含 edition、work、title、author、publisher、date、isbn、candidate |
| editions | candidate 或上页的 page 令牌 | items 和 next，空字符串表示末页 |
| preview | candidate | 本地状态及 edition、fields、token、cover、notice。cover 是本地预览 URL |
| apply | token、非空 fields 数组、可选 edits 对象 | 更新后的本地状态。相同值返回 unchanged 并保留旧恢复点 |
| restore | revision | 更新后的本地状态及 kept，列出保留后续编辑的字段 |

候选、翻页与预览令牌绑定目标作品和操作，15 分钟有效。字段名为 `title`、`author`、`description`、`cover`。修订变化、令牌过期或没有可安全还原的字段返回 409。输入错误返回 400，上游不可用返回 503。恢复点记录在引擎当前书库；本接口提供该处最近一次匹配的撤销。
