# 第九轮增量检索与证据盘点

2026 年 12 月 2 日。有界增量：只针对第八轮未覆盖或覆盖不足的格式与操作做 16 条精确检索，不重复 75 组主查询、不重跑 40 个封顶分片。逐仓名录见 [github-reader-round-9.tsv](github-reader-round-9.tsv)（614 行，一仓一行）。

## 检索式与实际范围

全部 `per_page=100`、按星降序，翻到末页。T08、T16 首轮只取了第 1 页，本次补齐第 2、3 页；除 T04、T06 为零结果外，其余 14 条已全部取回。

| 编号 | 检索式 | 命中 | 取回 | 页数 |
|---|---|---:|---:|---:|
| T01 | `topic:acbf` | 4 | 4 | 1 |
| T02 | `"advanced comic book format" in:description` | 4 | 4 | 1 |
| T03 | `acbf reader in:description` | 3 | 3 | 1 |
| T04 | `topic:daisy` | 0 | 0 | 0 |
| T05 | `"daisy 2.02" in:readme` | 68 | 68 | 1 |
| T06 | `topic:opds2` | 0 | 0 | 0 |
| T07 | `"opds" "search" in:description fork:false` | 40 | 40 | 1 |
| T08 | `"smart rewind" in:readme` | 114 | 114 | 2 |
| T09 | `audiobook rewind in:description` | 2 | 2 | 1 |
| T10 | `"reading position" sync in:description` | 26 | 26 | 1 |
| T11 | `"portable" "reader" archive in:description` | 6 | 6 | 1 |
| T12 | `topic:ranobe` | 41 | 41 | 1 |
| T13 | `"comicinfo" in:description fork:false` | 81 | 81 | 1 |
| T14 | `topic:manga-reader fork:only stars:>=2 pushed:>2026-01-01` | 18 | 18 | 1 |
| T15 | `topic:novel-reader fork:only stars:>=1 pushed:>2026-01-01` | 11 | 11 | 1 |
| T16 | `"tts" "epub" in:name,description stars:>=1 fork:false` | 206 | 206 | 3 |
| 合计 | 16 条 | 624 | 624 | — |

去重以 GitHub 数字 ID 为准、全名小写兜底，对第八轮两表（主表 9,857 行、补集 8,003 行）比对：**614 个不同仓库，95 个已收录（71 个按 ID 命中，24 个仅全名命中），519 个未收录**。仅全名命中的 24 个存在改名误判风险，未逐条核对。

## ACBF：分镜与文本/语言层

三条检索式（T01–T03）合计 11 条命中、**8 个不同仓库**，其中 `gmaosn/tessera` 已在第八轮主表，属于重复命中。8 个里 5 个 0 星、2 个 1 星、1 个 13 星；这个分布只说明“本次检索命中的 ACBF 项目很少且很小”，不能当作 ACBF 生态的整体规模。

| 仓库 | 星 | 新旧 | 可核验原文 |
|---|---:|---|---|
| [ACBF-Advanced-Comic-Book-Format/ACBF](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF) | 13 | 新 | 规范把文本层与背景图分开、并规定文本区阅读顺序：[README L7](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF/blob/e033e004e2897fe20ad09cbd649a8ba1d6b38d09/README.md#L7) |
| [francescodifilippo/ACBF-inator](https://github.com/francescodifilippo/ACBF-inator) | 0 | 新 | 工具定位为给漫画补标准 ACBF 文本层：[README L3](https://github.com/francescodifilippo/ACBF-inator/blob/e8f2e86c67fe97fdce3ad7feb8ec4a5fa95dd15d/README.md#L3)；Frame/Panel 定义为坐标 + 导航顺序：[需求文档 L100](https://github.com/francescodifilippo/ACBF-inator/blob/e8f2e86c67fe97fdce3ad7feb8ec4a5fa95dd15d/docs/ACBF-INATOR-REQUIREMENTS-v1.0.md#L100) |
| [Grafcube/libacbf](https://github.com/Grafcube/libacbf) | 0 | 新 | 数据模型含 `text_layers: Dict[str, TextLayer]`：[body.py L55](https://github.com/Grafcube/libacbf/blob/021fad7d8d59d1abd40f0fe926d04f545fa50210/libacbf/body.py#L55) |
| [gmaosn/tessera](https://github.com/gmaosn/tessera) | 1 | 旧（第八轮主表） | ACBF 编辑器/阅读器，fixtures 放官方样书 ACBF 文档：[README L5](https://github.com/gmaosn/tessera/blob/e9ee9026e05ab5eb05ba1dc6fc810667ab62efb9/README.md#L5) |

同组另 4 个只按简介登记、未取文件：`mizaki/acbfxml`（ComicTagger 的 ACBF 插件）、`remggo/prism-panels-android` 与 `remggo/prism-panels2`（按 ACBF 元数据逐格阅读）、`Luk3M/ACBF.js`（网页查看器）。

## DAISY 2.02 有声书

T04（`topic:daisy`）零结果；T05（`"daisy 2.02" in:readme`）68 条，两组去重后 68 个仓库，多为 DAISY 联盟工具链与朗读器。

| 仓库 | 星 | 新旧 | 可核验原文 |
|---|---:|---|---|
| [Skywalker13/DaisyDuck](https://github.com/Skywalker13/DaisyDuck) | 5 | 新 | `DaisyDuck is a Daisy 2.02 player for local (hard disc, CD, ...)`：[README L3](https://github.com/Skywalker13/DaisyDuck/blob/c29550dde7bed4f674be645d293a00dc87d5d2e9/README.md#L3) |
| [xpilgrim/daisy-creator-book](https://github.com/xpilgrim/daisy-creator-book) | 4 | 新 | 生成 DAISY 2.02 数字有声书：[README L6](https://github.com/xpilgrim/daisy-creator-book/blob/3774d3d67a81074956647e3e8bb265c48fa91f39/README.md#L6)；代码写 NCC 文件 `self.writeNCC(...)`：[daisy_creator_book.py L480](https://github.com/xpilgrim/daisy-creator-book/blob/3774d3d67a81074956647e3e8bb265c48fa91f39/daisy_creator_book.py#L480) |
| [julianharty/new-android-daisy-reader](https://github.com/julianharty/new-android-daisy-reader) | 13 | 新 | 存在 `getDaisy202Book` 分支：[BookmarkActivity L161](https://github.com/julianharty/new-android-daisy-reader/blob/d84dbd39cfb9e6191296e80e9787a34fa61f6808/DaisyBookLister/src/org/androiddaisyreader/apps/DaisyReaderBookmarkActivity.java#L161) |
| [hljodbokasafnid/Ascanius](https://github.com/hljodbokasafnid/Ascanius) | 11 | 旧（第八轮主表） | “Converting from Daisy 2.02 to Epub 3”：[README L101](https://github.com/hljodbokasafnid/Ascanius/blob/78229593a3a7d3a302a76bbdaff2d361990033b8/README.md#L101) |

`daisy/obi`（13 星，仓库 36,212 个文件）两次取文都未命中关键词，**没有行级证据**，只按简介记为“生产 DTBook 有声书”，不计入已验证。`daisy/amis`、`daisy/books-to-videos`、`daisy/pipeline-cli-go`、`daisy/pipeline-scripts` 同样只按简介收录。

## OPDS 的搜索与流式入口

T06（`topic:opds2`）零结果；T07（`"opds" "search" in:description`）40 条。没有检索到以 OPDS 2 为主题的项目，命中集中在“把外部源包成 OPDS 搜索入口”的桥接服务。

| 仓库 | 星 | 新旧 | 可核验原文 |
|---|---:|---|---|
| [li-junlei/zlib-opds](https://github.com/li-junlei/zlib-opds) | 3 | 新 | 路由 `GET /search?q=...  Send query to the Z-Lib bot, return OPDS acquisition feed`：[app/main.py L7](https://github.com/li-junlei/zlib-opds/blob/ca0c53e6e0f7216add0ca32107c9d26bbb8724dc/app/main.py#L7)；另有 `OPDS_ACQ_REL` 常量：[app/opds.py L15](https://github.com/li-junlei/zlib-opds/blob/ca0c53e6e0f7216add0ca32107c9d26bbb8724dc/app/opds.py#L15) |
| [anechka-k/opds_search_service](https://github.com/anechka-k/opds_search_service) | 1 | 新 | `HTTP service which allows OPDS search functionality for Telegram bot.`：[Readme L1](https://github.com/anechka-k/opds_search_service/blob/b47119703bd249552c813be3ea8ebb19adefb660/Readme.md#L1) |

旧表已有 `shemanaev/inpxer`（.inpx 库的 OPDS + 全文搜索）、`krruzic/libgen-opds`、`cosoloco/openshelf`，本轮未重复取证。新发现的两个都是桥接器，不是 OPDS 目录服务本身；本轮未发现 OPDS 2 的流式/分页入口实现。

## 有声书 smart rewind

T08 共 114 条，已全部取回；按简介有 47 个与有声书/电子书相关，其余是音乐播放器、Stremio 插件、打轴与视频工具。

| 仓库 | 星 | 新旧 | 可核验原文 |
|---|---:|---|---|
| [TortugaPower/BookPlayer](https://github.com/TortugaPower/BookPlayer) | 2,296 | 旧（第八轮主表） | 功能列表直接列 `- Smart rewind`：[README L42](https://github.com/TortugaPower/BookPlayer/blob/50b7e7d1b8cb53113f976234428faed41c1c1783/README.md#L42) |
| [TortugaPower/bookplayer-android](https://github.com/TortugaPower/bookplayer-android) | 5 | 新 | 同样列出 `- Smart rewind`：[README L50](https://github.com/TortugaPower/bookplayer-android/blob/52e6834c3feccb92bac4108f9c8410df1ffef218/README.md#L50) |

`bennybar/kitzi_abs_player` 的 README 只写“可配置跳转间隔”，不构成 smart rewind。其余 111 个仓库未逐个打开 README，不能断言没有该功能。

## 便携阅读归档

T11（`"portable" "reader" archive`）共 6 条：1 条无关（W3C 报告）、1 条 SolidWorks CAD 查看器、1 条 4chan 离线看图、1 条索引化邮件归档；与“便携阅读归档”沾边的是 `HelpViewer/HelpViewer`（1 星，ZIP 内 Markdown/HTML 阅读器）与 `RakhaRazan/incuna-reader`（0 星，便携 Windows 漫画阅读器）。两者都未取文件，只有简介，因此本轮不把“便携归档”记为已有实现。

## fork 核对：上游是谁、差多少

对检索到的 fork 用 `compare/{upstream_sha}...{fork_sha}` 核对；`ahead` 为独有提交数，`behind` 为落后上游提交数。T14/T15 合计 26 个 fork 仓库。

| fork | 上游 | ahead/behind | 是否独有功能（按提交与 README） |
|---|---|---|---|
| [joyeli/Yakuyomi](https://github.com/joyeli/Yakuyomi) | mihonapp/mihon | 287 / 405 | 提交含多 LLM 供应商翻译设置、模型自动下载、移除 mihon 发布流程；README 自述端上 OCR/去字（[README_zh L16](https://github.com/joyeli/Yakuyomi/blob/582d61bd843b4f13670e3904b75f670ab4dc880d/README_zh.md#L16)） |
| [Grillza/docho](https://github.com/Grillza/docho) | mihonapp/mihon | 121 / 73 | 提交 `Add built-in Kavita support`、`Add BookOrbit support and KOReader progress sync`（[README L9](https://github.com/Grillza/docho/blob/6cb3c7e4d3a8bdc3036d7acf9ff14904e56dcf97/README.md#L9)） |
| [Saud-97/taihon](https://github.com/Saud-97/taihon) | mihonapp/mihon | 89 / 73 | 差异集中在改名、构建、网页条边距（提交 `Rebranding to Taihon`、`Increase maximum webtoon side padding`），未见阅读能力变化 |
| [BaconDroid/rakuyomi](https://github.com/BaconDroid/rakuyomi) | tachibana-shin/rakuyomi | 未取到 compare | README 自述 maintained fork（[README L7](https://github.com/BaconDroid/rakuyomi/blob/9b70378dd617e409a85029b47bf1c12d6436f194/README.md#L7)），独有功能未验证 |
| [vibub/LightNovelReader-enhanced](https://github.com/vibub/LightNovelReader-enhanced) | dmzz-yyhyy/LightNovelReader | 未取到 compare | 简介称支持 EPUB 导出与更新提醒，README 只取到标题行（[README L4](https://github.com/vibub/LightNovelReader-enhanced/blob/091b94c134b77ee0333a7adba8dd6c50cbd0ddb3/README.md#L4)），未验证 |

Yakuyomi 与 docho 的 ahead 数明显大于其它 fork，且提交信息能与 README 对上，可当作“有上游之外改动”；taihon 的差异不足以称为创新；后两个的 compare 未返回，不能据此认定独有功能。

## 其它新方向（只登记，未取文件）

- 俄语 ranobe：`Relorer/NovelParser`（15 星）、`shupkat/RanobeLib2Epub`（7）、`an1by/RanobeLibArchiver`（5）、`ap-atul/ranobe`（4）。
- 漫画元数据：`anansi-project/comicinfo`（246 星，CHANGELOG 有 `StoryArcNumber` 字段，已取到行但未做语义核对）、`comictagger/comicinfoxml`（7 星）。
- 漫画阅读器：`AppFuton/Futon`（501）、`xyrlsz/XCimoc`（50）、`Gent8/Taison`（120）、`Yuneko-dev/Nekori`（39）。
- EPUB 转有声书：`aedocw/epub2tts-edge`（216）、`rafael1mc/epub-tts`（216）、`WhiskeyCoder/Qwen3-Audiobook-Converter`（1,116），与旧表 `epub2tts`、`abogen` 同族。

## 限制

- 证据只到“文件里的这一行”：22 个仓库取了固定 SHA 的具体文件，其中 21 个至少命中 1 行；其余 592 个仅凭简介、主题与提交信息登记，属候选线索。
- 行级证据多来自 README 与需求文档，只证明作者如此描述；`libacbf` 的 `text_layers` 是数据模型字段，不等于已有渲染或语言切换实现。
- fork 只比提交数与提交标题，未做逐文件 diff；`ahead_by` 不区分改动质量。
- 去重对 24 个仓库只能用全名兜底，改名会导致“新/旧”误判；本轮未系统核对仓库 ID 变更。
- 16 条检索式覆盖的是格式关键词，不是穷举；ACBF、DAISY、OPDS 2 的冷门项目可能因命名不同而未被命中。
