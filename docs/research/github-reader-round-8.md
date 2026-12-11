# 第八轮 GitHub 同类项目检索与去重盘点

2026 年 12 月 2 日。本轮只做检索、去重与索引，不做功能目标、不做逐仓功能深读。历史基线是 [原逐仓索引](github-reader-index.md)（1,515 条 + 定向补查至 1,587 条）与 [第七轮](github-reader-round-7.md)（累计 1,703 条）。本轮 75 组公开仓库检索合计命中 18,074 条，取回 11,050 条，按 GitHub 数字 ID 去重得 8,915 个仓库；其中 761 个已在 1,703 条历史并集中，新增 8,154 个。明细名录见 [github-reader-round-8.tsv](github-reader-round-8.tsv)（9,857 行：8,154 新增 + 1,703 历史沿用）。三个封顶查询的补充分片、S45 残差与补集名录另见 [附录](github-reader-round-8-supplement.md) 与 [github-reader-round-8-supplement.tsv](github-reader-round-8-supplement.tsv)。

检索走 GitHub REST `GET /search/repositories`，`gh` 已登录账号，`sort=stars&order=desc&per_page=100`，逐页读到每个查询第 10 页或结果末页；默认 `fork:false`。逐页取回的星数、简介、主题、语言、许可证、归档状态和推送时间来自接口返回，未逐个克隆仓库。

## 查询记录与取回边界

命中数是服务端 `total_count`，取回数是实际写入去重集前的条数。`CAP` 表示该查询超过 GitHub 搜索 1,000 条可翻页上限，只取回星数最高的 1,000 条；未取回的部分在本轮没有被判定，不能当作不存在。`INC` 表示接口自报 `incomplete_results`，本轮 75 组均为 false。

| 编号 | 查询 | 命中 | 取回 | 边界 |
|---|---|---:|---:|---|
| S01 | `topic:web-novel stars:>=2 fork:false` | 80 | 80 | — |
| S02 | `topic:webnovel-reader stars:>=1 fork:false` | 0 | 0 | 零结果 |
| S03 | `topic:book-reader stars:>=5 fork:false` | 23 | 23 | — |
| S04 | `topic:webtoon stars:>=10 fork:false` | 62 | 62 | — |
| S05 | `topic:self-hosted topic:books stars:>=10 fork:false` | 22 | 22 | — |
| S06 | `topic:epub stars:>=20 fork:false` | 625 | 625 | — |
| S07 | `topic:mobi stars:>=5 fork:false` | 141 | 141 | — |
| S08 | `topic:cbz stars:>=3 fork:false` | 195 | 195 | — |
| S09 | `topic:comic-reader stars:1..29 fork:false` | 241 | 241 | — |
| S10 | `topic:ebook-reader stars:1..29 fork:false` | 534 | 534 | — |
| S11 | `topic:epub-reader stars:1..29 fork:false` | 361 | 361 | — |
| S12 | `小说 阅读 in:name,description stars:>=3 fork:false` | 502 | 502 | — |
| S13 | `言情 小说 下载 in:description stars:>=3 fork:false` | 0 | 0 | 零结果 |
| S14 | `网文 in:name,description stars:>=3 fork:false` | 5476 | 1000 | CAP 1,000 |
| S15 | `txt 小说 in:name,description stars:>=10 fork:false` | 76 | 76 | — |
| S16 | `漫画 阅读 in:name,description stars:>=3 fork:false` | 213 | 213 | — |
| S17 | `漫畫 in:name,description stars:>=3 fork:false` | 38 | 38 | — |
| S18 | `小說 in:name,description stars:>=3 fork:false` | 37 | 37 | — |
| S19 | `ライトノベル in:name,description stars:>=3 fork:false` | 0 | 0 | 零结果 |
| S20 | `小説 読む in:description stars:>=3 fork:false` | 3 | 3 | — |
| S21 | `소설 뷰어 in:description stars:>=1 fork:false` | 2 | 2 | — |
| S22 | `웹소설 in:name,description stars:>=1 fork:false` | 26 | 26 | — |
| S23 | `roman okuyucu in:description stars:>=3 fork:false` | 0 | 0 | 零结果 |
| S24 | `lecteur epub in:description stars:>=3 fork:false` | 0 | 0 | 零结果 |
| S25 | `leitor epub in:description stars:>=3 fork:false` | 2 | 2 | — |
| S26 | `читалка in:name,description stars:>=3 fork:false` | 14 | 14 | — |
| S27 | `lector epub in:description stars:>=3 fork:false` | 1 | 1 | — |
| S28 | `قارئ كتب in:description stars:>=3 fork:false` | 1 | 1 | — |
| S29 | `novel downloader in:name,description stars:>=10 fork:false` | 40 | 40 | — |
| S30 | `epub downloader in:name,description stars:>=10 fork:false` | 45 | 45 | — |
| S31 | `manga downloader in:name,description stars:>=20 fork:false` | 81 | 81 | — |
| S32 | `book scraper in:name,description stars:>=10 fork:false` | 28 | 28 | — |
| S33 | `topic:text-to-speech stars:>=30 fork:false` | 1040 | 1000 | CAP 1,000 |
| S34 | `topic:audiobook stars:>=50 fork:false` | 59 | 59 | — |
| S35 | `tts reader in:name,description stars:>=10 fork:false` | 51 | 51 | — |
| S36 | `epub highlight in:description stars:>=3 fork:false` | 48 | 48 | — |
| S37 | `dyslexia reader in:description stars:>=3 fork:false` | 2 | 2 | — |
| S38 | `topic:goodreads stars:>=5 fork:false` | 116 | 116 | — |
| S39 | `reading progress sync in:description stars:>=3 fork:false` | 38 | 38 | — |
| S40 | `kindle highlights export in:description stars:>=5 fork:false` | 16 | 16 | — |
| S41 | `kobo annotations in:description stars:>=1 fork:false` | 17 | 17 | — |
| S42 | `topic:calibre stars:>=30 fork:false` | 90 | 90 | — |
| S43 | `topic:calibre-web stars:>=5 fork:false` | 25 | 25 | — |
| S44 | `OPDS in:name,description stars:>=5 fork:false` | 192 | 192 | — |
| S45 | `topic:epub3 stars:>=5 fork:false` | 85 | 84 | — |
| S46 | `小说 书架 in:name,description stars:>=3 fork:false` | 34 | 34 | — |
| S47 | `书源 in:name,description stars:1..29 fork:false` | 3507 | 1000 | CAP 1,000 |
| S48 | `legado 书源 in:name,description stars:>=1 fork:false` | 89 | 89 | — |
| S49 | `topic:tachiyomi-extensions stars:>=1 fork:false` | 6 | 6 | — |
| S50 | `topic:mihon stars:>=1 fork:false` | 91 | 91 | — |
| S51 | `web novel in:name,description stars:>=20 fork:false` | 79 | 79 | — |
| S52 | `light novel in:name,description stars:>=20 fork:false` | 68 | 68 | — |
| S53 | `fanfiction in:name,description stars:>=30 fork:false` | 13 | 13 | — |
| S54 | `topic:ao3 stars:>=3 fork:false` | 92 | 92 | — |
| S55 | `小说 爬虫 in:name,description stars:>=5 fork:false` | 110 | 110 | — |
| S56 | `novel crawler in:name,description stars:>=10 fork:false` | 12 | 12 | — |
| S57 | `书库 in:name,description stars:>=3 fork:false` | 935 | 935 | — |
| S58 | `epub 阅读 in:name,description stars:>=3 fork:false` | 171 | 171 | — |
| S59 | `阅读进度 同步 in:description stars:>=1 fork:false` | 24 | 24 | — |
| S60 | `划线 笔记 阅读 in:description stars:>=3 fork:false` | 18 | 18 | — |
| S61 | `听书 in:name,description stars:>=5 fork:false` | 122 | 122 | — |
| S62 | `有声书 in:name,description stars:>=3 fork:false` | 77 | 77 | — |
| S63 | `朗读 epub in:description stars:>=3 fork:false` | 13 | 13 | — |
| S64 | `离线 阅读 in:name,description stars:>=3 fork:false` | 127 | 127 | — |
| S65 | `novel reader in:name,description stars:>=20 fork:false` | 60 | 60 | — |
| S66 | `comic reader in:name,description stars:>=20 fork:false` | 68 | 68 | — |
| S67 | `ebook manager in:name,description stars:>=20 fork:false` | 18 | 18 | — |
| S68 | `topic:koreader stars:>=3 fork:false` | 384 | 384 | — |
| S69 | `topic:reading-tracker stars:>=3 fork:false` | 26 | 26 | — |
| S70 | `topic:bookmarks stars:>=100 fork:false` | 116 | 116 | — |
| S71 | `漫画 阅读器 stars:1..29 fork:false` | 155 | 155 | — |
| S72 | `小说 阅读 stars:1..29 fork:false` | 853 | 853 | — |
| S73 | `webtoon downloader in:name,description stars:>=5 fork:false` | 22 | 22 | — |
| S74 | `中文 小说 in:name,description stars:>=5 fork:false` | 97 | 97 | — |
| S75 | `小说 音频 in:description stars:>=1 fork:false` | 39 | 39 | — |

合计命中 18,074 条，取回 11,050 条。封顶 3 组（S14、S33、S47），零结果 5 组（S02、S13、S19、S23、S24），跨查询重复命中 2,135 条。

## 去重口径与已知偏差

- **并集口径**：历史 1,703 条只有 `owner/repo` 字符串（原索引表未存数字 ID），本轮按小写 `owner/repo` 与历史并集比对；第七轮表内的数字 ID 另做一次校验。仓库改名会表现为“新增”，这类偏差无法用现有材料消除。
- **只取星数上限内的样本**：三个封顶查询里 `书源`（命中 3,507）和 `网文`（5,476）是最可能漏掉长尾的两组，未取回部分留待后续按字母序或按推送时间分批续取。
- **未做逐仓验证的部分**：8,154 个新增里，3,395 个直接/周边项已批量读取固定版本 README 并抽行（见下节），其余 4,759 个只按名称、简介、主题做机器分流。简介可以夸大或过时，分流标签只用于排优先级。
- **fork**：本轮全部查询 `fork:false`，Tachiyomi/Mihon/Legado 的大量分支未计入；历史索引第七轮已单列 6 个 fork 样本。

## 相关性分流（机器初筛，非功能结论）

规则按“名称 + 主题是否出现阅读域词”先分一层，再用简介关键词判直接、周边、排除。名称和主题都没有域词的记为“未判”，它们多数是技术书单、AI 写作、翻译器、视觉小说引擎等误命中，但未逐条打开，因此不写成“排除”。

| 层级 | 新增条数 | 口径 |
|---|---:|---|
| 直接 | 2,970 | 名称或主题含 reader/阅读/novel/小说/manga/漫画/epub/opds/书源/书库 等，且简介判为阅读客户端、自托管书库、采集下载、书源插件、有声无障碍 |
| 周边 | 425 | 转换、导出、元数据、KOReader/Calibre 插件、创作发布等相邻工具 |
| 排除 | 840 | 简介命中书签管理、AI 写作与短视频、技术书单、成人内容等明确无关项 |
| 未判 | 3,919 | 名称与主题无域词，未进入逐仓判断；含少量只在简介提到阅读的项目 |

直接层级中 600 个星数 ≥30，96 个已归档。语言分布（直接层级，前 10）：Python 488、JavaScript 414、TypeScript 344、Lua 278、Kotlin 201、Java 197、HTML 112、C# 98、Rust 97、Dart 97。

直接与周边合计 3,395 条，按初筛用途：

| 用途 | 条数 |
|---|---:|
| 阅读客户端 | 1542 |
| 书源与插件 | 524 |
| 技术组件 | 380 |
| 自托管书库 | 341 |
| 采集与下载 | 336 |
| 有声与无障碍 | 227 |
| 创作与发布 | 34 |
| 其他 | 11 |

同一仓库只取一类；跨端产品按主要用途归类。“阅读客户端”里含大量低星个人项目和 Flutter/Kotlin 练手 App，星数只说明检索门槛，不代表质量。

## 本轮可追查的代表仓库（已读 README）

以下 37 个仓库在 2026-12-02 通过 `GET /repos/{owner}/{repo}/readme` 取到正文，表中“机制线索”是对 README 开头几行的转述，不是原文引用；功能是否可用仍需代码或实机复核。

| 仓库 | 星 | 机制线索（据 README 开头转述） |
|---|---:|---|
| [koodo-reader/koodo-reader](https://github.com/koodo-reader/koodo-reader) | 29063 | 跨设备同步与备份的多格式电子书管理与阅读器 |
| [crocodilestick/Calibre-Web-Automated](https://github.com/crocodilestick/Calibre-Web-Automated) | 6707 | 在 Calibre-Web 上做自动入库与转换的自托管书库 |
| [talebook/talebook](https://github.com/talebook/talebook) | 5939 | 基于 Calibre 的在线书库管理站点 |
| [freeok/so-novel](https://github.com/freeok/so-novel) | 9205 | 小说/网文下载 CLI，主题含 offline-reader、content-export |
| [ma6254/FictionDown](https://github.com/ma6254/FictionDown) | 1073 | 命令行小说爬取，导出 Markdown/TXT/EPUB、广告过滤、自动校对 |
| [maoserr/epublifier](https://github.com/maoserr/epublifier) | 846 | 把网站页面列表抽成 EPUB |
| [Readarr/Readarr](https://github.com/Readarr/Readarr) | 3456 | 电子书自动化管理；README 首行是项目停止维护公告 |
| [bookstairs/bookhunter](https://github.com/bookstairs/bookhunter) | 1308 | 从 talebook、SoBooks 等站抓取电子书 |
| [heartleo/zlib](https://github.com/heartleo/zlib) | 4931 | Z-Library 命令行：检索、下载、发送到 Kindle 与微信读书 |
| [AhmadHassan-BTed/Parchment](https://github.com/AhmadHassan-BTed/Parchment) | 3585 | Android PDF 阅读器，主打纸感排版 |
| [390057892/reader](https://github.com/390057892/reader) | 371 | Android 小说阅读器，TTS 听书、繁简转换、多种翻页 |
| [aooiuu/any-reader](https://github.com/aooiuu/any-reader) | 1209 | 多平台自定义源聚合，支持小说/漫画与本地 TXT、EPUB |
| [q805699513/flutter_books](https://github.com/q805699513/flutter_books) | 533 | Flutter 小说阅读 App |
| [GGGHub/Reader](https://github.com/GGGHub/Reader) | 1211 | iOS CoreText 电子书阅读器，支持 ePub 与 TXT 排版 |
| [dtysky/Awaken](https://github.com/dtysky/Awaken) | 802 | 基于 WebDAV 的多端阅读器，进度/笔记/书签同步，支持 Kindle 笔记导入 |
| [noembryo/KoHighlights](https://github.com/noembryo/KoHighlights) | 271 | 查看并导出 KOReader 标注 |
| [paviro/KoShelf](https://github.com/paviro/KoShelf) | 256 | 汇总 KOReader 笔记与高亮的看板 |
| [gitalexcampos/highlightsync.koplugin](https://github.com/gitalexcampos/highlightsync.koplugin) | 244 | 跨设备同步 KOReader 高亮、笔记与书签 |
| [dani84bs/AnnotationSync.koplugin](https://github.com/dani84bs/AnnotationSync.koplugin) | 200 | KOReader 标注后台同步 |
| [blindpandas/bookworm](https://github.com/blindpandas/bookworm) | 193 | 面向盲人与视障读者的无障碍文档阅读器 |
| [Read-Aloud/read-aloud](https://github.com/Read-Aloud/read-aloud) | 1800 | 一键朗读网页正文的浏览器扩展 |
| [r4victor/syncabook](https://github.com/r4victor/syncabook) | 359 | 生成文本与音频同步的 EPUB3（Media Overlays） |
| [p0n1/epub_to_audiobook](https://github.com/p0n1/epub_to_audiobook) | 2093 | EPUB 转有声书，面向 Audiobookshelf |
| [denizsafak/abogen](https://github.com/denizsafak/abogen) | 6300 | EPUB/PDF/文本转有声书，带同步字幕 |
| [paulilaaso/lue](https://github.com/paulilaaso/lue) | 824 | 终端电子书阅读器，带有声书级 TTS |
| [mitshel/sopds](https://github.com/mitshel/sopds) | 224 | SimpleOPDS 目录服务 |
| [BookHeaven/BookHeaven.Server](https://github.com/BookHeaven/BookHeaven.Server) | 205 | 自托管电子书库 Web 应用，兼容 OPDS |
| [binarynonsense/comic-book-reader](https://github.com/binarynonsense/comic-book-reader) | 441 | CBZ/CBR/CB7/EPUB/FB2/MOBI/PDF 漫画阅读与转换 |
| [dheerajshenoy/lektra](https://github.com/dheerajshenoy/lektra) | 355 | 高性能文档与图像阅读器 |
| [WANGXIN-567/weread-book-exporter](https://github.com/WANGXIN-567/weread-book-exporter) | 1022 | 微信读书全书导出 PDF/EPUB/Markdown 笔记 |
| [aoout/obsidian-epub-importer](https://github.com/aoout/obsidian-epub-importer) | 245 | EPUB 转 Markdown 笔记导入 Obsidian |
| [finlater/weread.koplugin](https://github.com/finlater/weread.koplugin) | 1131 | KOReader 内阅读微信读书，进度同步与划线拉取 |
| [OnlyFart/Elib2Ebook](https://github.com/OnlyFart/Elib2Ebook) | 216 | 俄语在线书库下载工具（CLI + Web） |
| [montaro2017/bili_novel_packer](https://github.com/montaro2017/bili_novel_packer) | 797 | 哔哩轻小说打包 EPUB，封面/插图/目录/分卷 |
| [7325156/jjwxcNovelCrawler](https://github.com/7325156/jjwxcNovelCrawler) | 576 | 晋江小说爬虫下载 |
| [MapoMagpie/comic-looms](https://github.com/MapoMagpie/comic-looms) | 834 | 漫画阅读与下载 Userscript，强调低站点负载 |
| [jeffersonqin/lightnovel_epub](https://github.com/jeffersonqin/lightnovel_epub) | 356 | (轻)小说站点 EPUB 生成器 |

## 与历史索引的关系

- 8,154 个新增全部带 `queries` 列，可回到本页查询表核对命中来源；1,703 个历史沿用项在 TSV 中 `status=历史沿用`，`tier=未判`、`category=已在历史索引`，不带本轮查询列。
- 历史索引中 761 个本轮再次命中，已按 `历史沿用` 记，不重复计入新增。
- 本轮没有修改 `github-reader-index.md`、`github-reader-round-7.md`、`reader-workflows-round-7.md`，也没有提交或推送。

## 未完成事项

- 阿拉伯语只有 S28 一个窄查询（`قارئ كتب in:description`，1 条命中），不能算覆盖；印尼语书源社区、Telegram 机器人形态的追更工具未检索。
- 3 个封顶查询的长尾、3,919 个“未判”条目、以及 1,703 个历史沿用项均未逐仓复核。
- 功能初筛只覆盖直接/周边 3,395 个，未判与排除层级没有取 README。
- `github-reader-round-8.tsv` 中 `readme_checked` 为 yes 的仅 37 行（人工读标题）；批量取证结果单独记在 `github-reader-round-8-features.tsv`。

## 功能级批量初筛（3,395 个直接/周边新增）

2026 年 12 月 2 日补做。范围是本轮分级为“直接”2,970 个与“周边”425 个的新增仓库，共 3,395 个；这 3,395 个都不在 1,703 条历史并集中，因此没有可直接沿用的旧逐仓证据，历史项继续以 [原索引](github-reader-index.md) 与 [功能线索表](github-feature-evidence.md) 为准，未重复抓取。

取文方式：GraphQL 批量查询，每批 30 个仓库，一次取 `repository.defaultBranchRef.target.oid` 与 `object(expression:"HEAD:README.md")`；根目录没有 `README.md` 的，再查 `HEAD:` 树里的 `README*` 文件名，按同一提交取该 blob。全部 3,395 个都记到默认分支头提交 SHA，证据链接写成 `blob/<sha>/<path>#L<行号>`，是固定版本而非 `main` 浮动地址。

| 取文结果 | 条数 | 占 3,395 |
|---|---:|---:|
| 取到 README 正文 | 3,302 | 97.3% |
| 根目录无 README 文件 | 93 | 2.7% |
| 其中 `README.md` 直接命中 | 3,178 | — |
| 通过 `README*` 其它文件名补取 | 124 | — |

抽行规则：逐行匹配 18 个功能方向，跳过代码块、标题行、徽章与纯链接行、未完成勾选框、TODO/计划/“不支持”表述、以及去链接后不足 10 个字面字符的行。每行必须带支持类动词或列表项才算“明确行”；通用方向（导出、元数据、导入、搜索、词典）还要求同一行出现书/阅读/章节等域词。每个仓库最多留 4 条，因此一个仓库有证据不代表能力齐全。

| 结果 | 条数 |
|---|---:|
| 至少 1 条可核验原文 | 1,965 |
| 4 条（触顶） | 478 |
| 3 条 | 308 |
| 2 条 | 470 |
| 1 条 | 709 |
| README 有正文但无命中 | 1,337 |
| 无 README | 93 |

分层看，直接层级 2,970 个里 1,749 个抽到至少一行，周边 425 个里 216 个抽到。18 个方向被抽到的仓库数（同一仓库可属多方向）：

| 方向 | 仓库数 | 方向 | 仓库数 |
|---|---:|---|---:|
| 元数据与封面 | 620 | 搜索与发现 | 150 |
| 导入迁移与备份 | 577 | 书源与源扩展 | 142 |
| 批注与笔记 | 552 | 阅读统计 | 137 |
| 离线缓存 | 423 | 追更与更新检查 | 131 |
| 有声与 TTS | 341 | 竖排与排版 | 128 |
| 漫画归档 | 320 | 本地文件导入 | 121 |
| 导出 | 285 | OPDS | 101 |
| 词典与翻译 | 181 | 无障碍与读屏 | 73 |
| 进度与书签同步 | 158 | 清洗与去广告 | 45 |

可核验原文举例（均指向固定提交的具体行）：

- [koodo-reader](https://github.com/koodo-reader/koodo-reader/blob/ca0b18cfe49bf35a30c041083015728af548a493/README.md#L60)：`Sync reading progress with KOReader`，同页另有 Comic book archive 与 OneDrive/Google Drive 导入行。
- [dtysky/Awaken](https://github.com/dtysky/Awaken/blob/e1f71625e2ee7b84286e8cd93a185a1dfaffc833/README.md#L88)：Kindle 笔记导入的引文匹配说明，含跨段落、行内样式、重叠与乱序标注的处理条件。
- [blindpandas/bookworm](https://github.com/blindpandas/bookworm/blob/ec58abd8aad2a23e65e10df6ddf8355cec375bfb/readme.md#L3)：`an accessible document reader that enables blind and visually impaired individuals...`。
- [Calibre-Web-Automated](https://github.com/crocodilestick/Calibre-Web-Automated/blob/4fc2c4459965efb1b8ff43ea7849c2f47a755d9c/README.md#L130)：`eBook metadata editing and deletion support`。

这些只是“作者文档写到过”，不等于功能可用、完整或优于本项目；真机行为仍需代码与操作复核。

### 失败与偏差（本轮实际发生）

- 单批 100 个别名时 GraphQL 返回 HTTP 502，改 30 个一批后稳定；中途一次 `HEAD:` 树查询只做了 `...on Blob` 类型转换，entries 恒为空，导致 215 个“无 README.md”的仓库先被判为无文件；修正为 `...on Tree{entries{name}}` 后补取，124 个找回正文，其余 93 个确认根目录没有 README 文件。
- 只读默认分支上的一份根 README：`docs/`、`wiki`、release notes、示例目录里的说明都没有进本表；README 正文超过接口返回上限时按截断处理，未单独记录截断位置。
- 只覆盖直接/周边两层；`未判` 3,919 个与 `排除` 840 个没有取 README。封顶查询（`网文`、`topic:text-to-speech`、`书源`）未取回的长尾也不在范围内。
- 关键词命中受语言影响：中文、英文 README 的“支持……”句式容易命中，日文、韩文、俄文 README 多为名词短语，容易漏；纯截图式 README（如 so-novel）抽不到行，记为有正文无命中。
- 每仓最多 4 条证据，方向靠前的会挤掉靠后的，因此表中“无某方向”不能推断该方向缺失。
