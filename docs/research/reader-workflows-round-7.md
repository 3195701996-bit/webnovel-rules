# 第七轮同类项目研究 · 从追更、离线阅读到导出

2026 年 12 月 1 日。此次核对的是读者从一个入口走到结果的过程。例如「预读了下一话」只要有首图即可成立，「明天断网能读完下一话」则需要这台设备持有每一页。对照现有清单后，将需要独立验证的读者任务编号为 140–153，原编号再补 9 条验收情境。[原 001–139 清单](../competitor-feature-gaps.md) · [本轮逐仓记录](github-reader-round-7.md)

**优先建议**是 140 提前备好整话、141 识别原址修订、142 发现跨章固定广告，以及原 120 的缺章导出。前两项影响读者能否拿到预期的内容，后两项决定导出的书是否值得留存。四项均可用本地合成作品和同一套目录在两端复核。代码判断取自开发分支 `834bcd78` 及当时的工作区。下文的双端场景是验收设计。这次没有给产品新增功能或发布安装包。

## 扩展检索怎样做

上轮已有 1,587 个 GitHub 候选记录与 139 个编号。本轮补搜 calibre 插件、稍后读、漫画管理、有声书、阅读跟踪、日文小说下载、中文下载器、韩文电子书、双语对照、跟读和订阅迁移等方向。18 组公开检索共 172 次命中，按仓库数字 ID 得 171 个，与历史集重合 55 个，新增 116 个。两批索引并集现有 **1,703 个仓库**。检索条件、零结果、逐仓证据及归档状态见附表。站外手册与按产品名称定向打开的一手资料另作功能证据。[检索快照](github-reader-round-7.md) · [原索引](github-reader-index.md)

深入对照优先看作者手册、发布记录和具体实现。比如 Mihon 的提前下载有明确触发条件，CLU 的坏档恢复有明确失败处理。在我们的设计中扩展了哪些步骤，逐项标出。检索还命中了书单、源集合、教学代码和同名的机器学习项目；它们留在检索快照供查重。产品覆盖受公开资料、语言、搜索标签和门槛限制。

## 漫画与小说的日常使用

<a id="r140"></a>
**140 · 出门前备好接下来的两整话。优先。** Mihon 能在满足下载前提和阅读进度条件后继续下载后续章节；Suwayomi WebUI 也支持按数目补未读。项目已有下一话前五页预热，以及用户已勾选范围内的队列调序。建议提供按作品开启的离线储备，并显示内容实际存放在哪台设备。验收用已完结漫画，从空队列在线读第 20 话。Web 保持本机引擎运行、切断外网后重新打开 21–22 并翻到末页；Android 在第 22 话中途断网、重开，先能读完 21，恢复后只补 22 缺页。读进 21 后只需追加 23。关联 019、042、116、121。[现有预热](../../server/manga_api.py) · [现有调序](../../engine/manga/reading_priority.py) · [触发条件及入队](https://github.com/mihonapp/mihon/blob/3866a85205811c76960fca5dfce31d67047d17f4/app/src/main/java/eu/kanade/tachiyomi/ui/reader/ReaderViewModel.kt#L557-L594) · [Suwayomi WebUI 功能记录](https://github.com/Suwayomi/Suwayomi-WebUI/blob/0aaec98bc7ef6b457d9a9e6aece71b612260f9f0/CHANGELOG.md#L874-L879)

**Web 已验收。** 在「漫画详情 → 更多操作」开启「离线备读后两话」。用桌面和手机宽度的 Chrome 实际读进第 20 话后，下载队列备好第 21、22 话。关闭样本来源，在本地阅读器重新打开两话，核对末页像素。回到在线目录打开已经下载的 21，只新增 23。去掉 22 的最后一页后重试，来源只收到那一页的请求；手动暂停的下载保持暂停。[正常入口与实盘回归](../../tests/test_offline_reserve.py)

<a id="r141"></a>
**141 · 作者悄悄改了旧章，读者能查到改了哪里。优先。** FanFicFare 能复查旧书最近若干章的实际正文、识别改动，并在取新正文失败时复用旧章。项目的小说查更会对比目录 URL 和本地缓存，并处理空章；同一 URL、同一标题仍可能有新版正文。建议在书库详情提供「复查最近章节」，展示修订、增章和暂时无法核对的数量。验收让源在原址修改第 40 章，另加第 42 章，第 41 章网络失败。Web 与 Android 应分别只识别一处修订和一处新增，保留可读的旧 41；重试同一快照不重复提醒。第 40 章已有书签应能回到原句或提示需要重定位。070、071 继续负责导出文件的更新与修订记录。[当前查更](../../server/state.py) · [原文锚点](../../engine/novel_locations.py) · [FanFicFare 旧章复查](https://github.com/JimmXinu/FanFicFare/blob/639a1fefbd9fbd9c04b109715f9e360620fe9369/fanficfare/adapters/base_adapter.py#L309-L335)

**141 验收（12 月 2 日）。** 两端从已下载书架进入作品，主动核对本地末 3 章。第 40 章显示原句差异，第 41 章读取失败仍可打开旧正文，第 42 章列为新增。同一快照复查只报告第 41 章暂时失败，恢复后未发现其他变化。主动重取第 40 章后，原句书签仍能定位到新增段落之后。[操作记录与截图](../../android/verification/141-recent-chapters/README.md)

<a id="r142"></a>
**142 · 整本书找出反复出现的推广页脚。优先。** Trafilatura 支持跨文档重复片段检测。当前清洗器有人工整理的推广规则和章内重复块清理，复查流程逐章运行。可用重复频率、章首章末位置给读者列候选，展示上下文，由读者选择删除范围。验收在 100 章中插入 80 处此前未知的同款页脚，再放入 12 处作者刻意重复的誓词。Web 批量确认、Android 抽看首末命中并应用，两端导出均要保留 12 处正文、清除 80 处页脚，并能恢复原书。这样能检查漏删和误删。关联 066、079。[章内清洗](../../engine/cleaner.py) · [清洗复查](../../engine/cleaning_review.py) · [Trafilatura 段落去重与缓存作用域](https://github.com/adbar/trafilatura/blob/f2345ea79039820140c667c5e842856544f9b011/docs/deduplication.rst#L22-L56)

**共享引擎验收（12 月 2 日）。** 在单本书的 100 章样本中选中一组推广后，实际导出的 TXT 和 EPUB 都保留 100 个顺序正确的章节标题与 12 处誓词，选中的 80 处推广全部移除。按批次恢复后逐章比对，原始换行和全部文字均一致。另测同一句出现在正文中、跨书使用预览、两次同时确认和写入中断后的恢复重试。[导出与恢复回归](../../tests/test_repeated_footers.py)

桌面 Chrome 和 320 像素宽触屏页面都从小说详情进入。确认前可以逐处查看上下文、跨页勾选，初次进入选中 0 处。批量移除后实读两种导出文件，恢复后重新导出，80 处原页脚和 12 处誓词均可读回。另测单独勾选末处，前 79 处保留。[浏览器验收](../../tests/test_repeated_footers_web.py)

Android 15 模拟器从本地文件导入 100 章样书，通过系统文件选择器保存 TXT 和 EPUB。两种成品均移除 80 处已选页脚，保留 12 处誓词，以及第 93 章正文中与页脚完全相同的一句。保留首末两处的另一轮仅移除 78 处。两轮回退后，100 章缓存与导入原件逐字节一致。[Android 操作与成品计数](../../android/verification/142-repeated-footers/README.md)

<a id="r143"></a>
**143 · 翻下一话之前，知道剧情会从 10 跳到 13。** Tsumiru 在跨缺号章节前提供提示和取消。当前目录比较已有稳定 ID 和本地缺失判断，章末还能跳到未读，但来源本身可能只返回头尾几话。验收同卷 9、10、13、13.5 和番外：两端在 10 末页显示可能缺 11–12，取消后 13 仍未读。再分别用筛选隐藏、只下载了 10 和 13、目录没拉全、跨卷重新编号复核。须区分原因；证据不足时允许查看完整目录。117 仍负责补读目录中已存在的漏章。[目录差异](../../engine/manga/catalog_diff.py) · [Tsumiru 发行说明](https://github.com/Suwayomi/Suwayomi-Tsumiru/releases/tag/v1.4.0) · [取消和继续](https://github.com/Suwayomi/Suwayomi-Tsumiru/blob/2756f1aad5b4b3100a7f40c6ce123bc242646599/lib/src/features/manga_book/presentation/reader/widgets/reader_chapter_gap_warning.dart#L34-L48) · [MANGA Plus FAQ，There is a missing chapter](https://mangaplus.shueisha.co.jp/faq/eng/)

**双端验收（12 月 2 日）。** Chrome 与 Android 15 从作品详情打开第 10 话，用章末按钮、阅读区快捷键确认跳号。取消后在持久记录中核对第 10 话仍是当前位置、第 13 话仍未读。筛选隐藏 11、12 时仍按原目录翻话；仅下载 10、13 时显示本地可读范围，来源目录未全时保留不确定提示。13.5、番外和新卷重新编号均正常打开。飞行模式下，纯文件阅读器能查看本机记录的未下载章节。[测试、截图与适用边界](../../android/verification/143-chapter-gap/README.md)

<a id="r144"></a>
**144 · 一话多个翻译组，只追自己选的发布。** MangaDex 适配器会取多种语言的章节，现有阅读器使用发布 ID，书签可以区分重名行。参照两款下载器，可增加单书的语言、首选翻译组和「缺组时等待／允许同语言替代」。给同一话放入两个简中译本和一个英文译本。Web 连查两次只通知、下载首选版一次；Android 重开保留选择，首选缺话时按已选策略处理，手动打开另一版也能回到该版的书签。来源缺少译组字段时显示未知。关联 022、138。[MangaDex 适配器](../../engine/manga/mangadex.py) · [桌面下载器语言与翻译组](https://mangadownloader.cat/docs/cli/#language-and-scanlation-group) · [mansuf 分组筛选](https://github.com/mansuf/mangadex-downloader/blob/a0c28102bcb3e18c478044cc08bdd82bc3d3a884/docs/cli_usage/advanced/scanlator_group_filter.md#L1-L14) · [缺组时的回退选项，见 Group related](https://mangadex-dl.mansuf.link/en/v3.0.0/cli_ref/cli_options.html)

**144 共享层验收（12 月 2 日）。** 逐书保存语言、翻译组和缺组策略。用含两个简中译本和一个英文译本的同话目录，连续检查两次，持久队列只收到一次首选发布，通知只生成一条。允许替代时，首选版晚到会更新原通知的打开目标，已经入队的章节跳过，尚在等待的任务改用首选版。缓存重载、个人配置备份恢复后保留选择，完整目录仍能按各发布 ID 打开。已从 MangaDex 公共接口核对语言与翻译组字段；上述更新时序使用可控样本复现。[译本与下载回归](../../tests/test_manga_release_preferences.py) · [备份恢复](../../tests/test_auto_backups.py)

<a id="r145"></a>
**145 · 从书架一次找出坏档，并在原位置恢复阅读。** CLU 汇总加载失败的漫画，区分源文件损坏与缩略图缓存无法写入，替换前校验新文件。本项目已有逐章修图和事务恢复，可以增加全库问题列表，并允许从自己的完好副本恢复。验收准备一个损坏 CBZ、一个缺单页的在线章节和一册只有封面缓存写入失败的好书。桌面定位三种原因；Android 接收中断的修复并重开。好书不应出现删档建议，失败的替换保留旧文件；修好后从原页和原书签读起。与 075 的相同内容比对分开。[现有逐章修复](../../server/manga_api.py) · [原有恢复测试](../../tests/test_repair_transaction.py) · [CLU 修复流程与失败处理](https://github.com/allaboutduncan/clu-comics/pull/572)

共享引擎与桌面 Chrome 已完成三种原因定位、副本校验、跨进程恢复和原页书签回读。Android 原生流程待验。[实现与验收](../api/library-file-health.md)

<a id="r146"></a>
**146 · 书架上的合订本，到底覆盖了哪些单期。** Issuarr 提供系列缺期与合订本馆藏报告。本项目可以关联同一作品的版本、标持有和首选副本；还缺卷与具体期号的收录映射。验收已知系列 1–6，持有单期 1、2、4 和明确收录 2–4 的合订本。Web 只报缺 5、6，点 2 可选两个副本，点 3 找到合订本；Android 断网仍可打开本地对应内容。映射没有出版社目录或读者确认时显示「待核对」。015 的书单和 138 的版本关系各保留原编号。[版本管理](../../server/edition_links.py) · [Issuarr 馆藏报告](https://github.com/issuarr/issuarr/blob/adfcbc95ccd8099f5331a435da3fcf3ffd31e7da/README.md#L70-L73) · [作者列出的导入、缺口与导出](https://github.com/Leemotheyer/ComicReadListManager/blob/5b4acf7e92bafd102df372fdf815c3b984619f2d/README.md#L5-L15)

## 采集、导出与扩源

<a id="r147"></a>
**147 · 连载没有目录，沿「下一章」收集指定范围。** Novel-Grabber 支持指定首章、末章和下一章链接。当前引擎能解析目录和同章分页。验收乙→丙→丁三章，丙另有一页；两端先预览，生成三个章节，断网能读到丁。将丙的下一章改回乙时应停止，明确末章尚未抵达。该入口只沿作品内选定的章节导航，不跟随通用推荐链接。008 和 076 已分别覆盖单页收存和已知 URL 列表。[目录与章内分页](../../engine/crawler.py) · [Novel-Grabber 按章导航模式](https://github.com/Flameish/Novel-Grabber/blob/7a29e46830088ee9ea2dcb1982aa05f442cc9dc8/README.md#L28-L41)

**147 双端验收（12 月 2 日）。** Web 从书架的「收藏网页 → 按首末章保存连载」进入，Android 从浏览器分享给「存到书架」后选择「按首末章」。两端用乙、丙、丁三章样本先预览，丙的续页合并到丙。停用样本来源后，Chrome 从本地目录打开丁，Android 模拟器逐章读到丙的续页和丁的末句。将丙的导航改回乙时，两端提示未抵达末章，无法确认入库。相同预览再次保存会打开同一本本地 EPUB。[范围、分页与离线导入](../../tests/test_chapter_ranges.py) · [宽窄屏 Chrome](../../tests/test_chapter_ranges_web.py) · [Android 分享和本地阅读](../../android/app/src/androidTest/java/com/webnovel/mobile/WebCaptureShareUiTest.kt)

<a id="r148"></a>
**148 · 把书库里的几本独立小说合成一本可带走的 EPUB。** EpubMerge 支持多书排序及保留各书原目录。项目有分组目录写入及 RSS 编刊，可复用；还需要处理不同书中同名图片、同名章节和站内锚点。用甲、乙两本各有「序章」和名为 cover.jpg 的不同插图。Web 排为乙→甲，Android 导出相同选择，外部阅读器断网能按「书名→原章」找到正确插图及脚注。两份原件仍可单独阅读。关联 015、072、077、138。[目录写入](../../engine/epub_export.py) · [订阅编刊](../../server/rss_issue.py) · [EpubMerge 合书、排序和目录选项](https://github.com/JimmXinu/EpubMerge/blob/8cc76632722a94abc2ad08ff0f5cbda83ffb96eb/README.md#L9-L25)

<a id="r149"></a>
**149 · 直接打开数字图书馆提供的扫描册。** Mirador 可按书页、画廊或滚动方式显示 IIIF 清单；清单用稳定的画布 ID 表示页，可带原页标。本轮调研时，OPDS 已支持取得电子书和漫画，按 IIIF 清单阅读仍待实现。验收选择有封面、无页码扉页和印刷页码的扫描本。Web 读到指定原页、缩放；Android 保存选页，断网重开回到同一画布。缩略图可读但大图取不到时分别标状态；只有完整取到的范围才能承诺离线。印刷页标可复用 130，来源取证见后面的样本。[现有取书入口](../../server/opds_api.py) · [Mirador](https://projectmirador.org/) · [IIIF 图书示例](https://iiif.io/api/cookbook/recipe/0009-book-1/)

**149 双端验收（12 月 2 日）。** 从书架的在线书目打开自编测绘扫描册，能区分两张同标「42」的原页。选存画布 2、4、5 时，第 5 页仅缩略图可读，离线范围为 2、4。Chrome 和独立 API 35 模拟器均从本机大图恢复到第 4 个画布；Android 强制停止后重开，访问馆方次数为零。[实测记录与截图](../../android/verification/149-iiif/README.md)

## 阅读辅助和家庭书库

<a id="r150"></a>
**150 · 用读屏器问「我读到哪里了」，播完从原句继续。** Thorium 和 Victor Reader 有主动报告当前位置的操作。项目已有 EPUB 页标导航和段落定位。验收同屏有纸书第 41 和 42 页标，读屏光标在 42 后的第二句而屏幕顶部仍是 41。Web 键盘配读屏器、Android 用 TalkBack 调用，播出当前章与 42，再继续原句；TXT 没有印刷页码时只播可证实的位置。关联 110、130、131。[出版物导航](../../engine/publication_navigation.py) · [Thorium 快捷键 · SpeakReaderInfoWhereAmI](https://github.com/edrlab/thorium-reader/wiki/Keyboard-shortcuts#:~:text=SpeakReaderInfoWhereAmI) · [Victor Reader Stream 手册 §3.9](https://www.humanware.com/wp-content/uploads/2024/11/Victor-Reader-Stream-User-Guide.html#_Toc178090793)

**Web 与 Android 已验证。** Web 在键盘正文模式按 Alt + Shift + I，Android 从当前段落的读屏操作中选择「播报当前位置」。同屏有纸书 41、42 两个页标时，光标在 42 后的段落，两端均报告 42，保留焦点和滚动位置。Web 另测无页标、同一位置有相互冲突的页标和旧修订页标，均只报可核实的章段。Chrome 已核对无障碍树，Android API 35 模拟器启用 TalkBack 后已核对系统实际发出的播报文本。[键盘与无障碍树测试](../../tests/test_reader_publication_navigation_web.py) · [Android 真实 EPUB 与系统无障碍操作](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicationNavigationEngineUiTest.kt)

<a id="r151"></a>
**151 · 手机上按正确栏序读双栏 PDF。** KOReader 和 PocketBook 的栏模式会从左栏底端接到右栏顶端。本轮调研时本地书库以 TXT、EPUB、CBZ 为主，依赖 062 先有可靠的 PDF 导入和原页显示。验收两页双栏带跨栏图表；窄屏 Web 与 Android 竖屏均按左上、左下、右上、右下、次页左上前进，后退及临时看整页后回到原栏。第一阶段可让读者选栏数，不把复杂杂志的自动栏序作为已解决能力。[本地书导入](../../engine/local_books.py) · [KOReader 手册第 23 页](https://koreader.rocks/koreader-user-guide.pdf#page=23) · [PocketBook Pro 612 手册 · Zoom / Columns](https://support.pocketbook-int.com/fw/612/ww/2.1.2/manual/User_Guide_PocketBook_612_EN.pdf#page=64)

**151 双端验收（12 月 2 日）。** 书架支持导入本地 PDF 并保留原件。360 像素宽 Chrome 和 360 dp 宽 Android 竖屏均按次序走过两页八栏，跨页后退，临时查看完整水深折线并返回原栏，重开后继续同一栏。[实测、样本和截图](../../android/verification/151-pdf-columns/README.md)

<a id="r152"></a>
**152 · 将生词连同读过的原句留到以后复习。** KOReader 可保存词与语境，并按复习结果安排下次出现；Kindle 也能按书看例句。依赖 053 的查词和现有原文锚点。验收同一词分别出现在两本书里，读者只收藏其中一句；Web 查回该句，Android 离线选择「忘了」或「记得」，分别核对下次到期时间，复习和回读均不覆盖正在看的章节。[段落定位](../../engine/novel_locations.py) · [KOReader · Review words / Word context](https://github.com/koreader/koreader/wiki/Vocabulary-builder#review-words) · [Kindle Paperwhite 手册 · Vocabulary Builder](https://kindle.s3.amazonaws.com/UserGuide/Paperwhite_V2/Kindle_Paperwhite_V2_UserGuide_AU.pdf#page=25)

**Web 与 Android 已验证。** 从正文选中词语后可保存所在句，按书查看、回看原句、选择复习结果或移除该条记录。实测同一词在两本书和同章多处出现，只保存选中的那一处。Chrome 从书架与查词窗口都能进入生词本。Android API 35 模拟器关闭网络并停用引擎服务，直接在阅读器保存和复习；选择「忘了」后十分钟到期，「记得」后一天到期，退出仍在同一阅读位置。原文变动且无法唯一定位时仍保留原句。[来源与复习回归](../../tests/test_vocabulary.py) · [Android 离线操作](../../android/app/src/androidTest/java/com/webnovel/mobile/ReaderDictionaryDeviceTest.kt)

<a id="r153"></a>

**范围更新（12 月 2 日）**　本项仅保留为竞品研究记录，家庭成员申请与审批已退出项目。
**153 · 家庭成员搜不到某个版本时，留下到书申请。** Shelfmark 和 Bookseerr 提供申请、审核或馆藏核对。现有书架能检索，家庭身份与权限依赖 089。验收两人申请同一译本，Web 管理端只见一条待办；批准后仍待入库，补入同名原版不会结单；导入正确译本后用两端从申请打开。成员只能看见授权馆藏的状态。适合家庭服务器阶段，本机单用户阅读优先处理前述日常问题。[书架检索](../../server/shelves.py) · [Shelfmark 申请与查库](https://github.com/calibrain/shelfmark/blob/fda5c2ab8085a70ce7f47a26f87ac2841cca7deb/readme.md#L22-L25) · [Bookseerr 库存核对条件](https://github.com/TeamCogs/bookseerr/blob/69b8f0e766ea87c51682b6019fa5f14c339881d3/README.md#L44-L48)

## 沿用原编号的验收补充

| 原项 | 本地现状与建议验收 | 一手对照 |
|---|---|---|
| 007 · RSS 订阅迁移 | Web 与 Android 已实现分组预览、勾选、只重试失败项和 OPML 导出。Chrome 和 Android API 35 系统选档实测同一地址出现在两个分组时只订阅一次，导出保留两条分组路径。另用 sfeed 2.4 的导入器从导出文件读回两份订阅地址。[Web 与接口测试](../../tests/test_rss_opml.py) · [Android 选档与导出](../../android/app/src/androidTest/java/com/webnovel/mobile/RssOpmlUiTest.kt) | [订阅接口](../../server/rss_api.py) · [Miniflux 导入导出](https://github.com/miniflux/v2/blob/a5ff7e7430ac37b1586fc1497ce640cf74ac258c/README.md#L15) |
| 008 · 选区收存 | 现有稍后读可存链接。从浏览器只选一段正文，Web 和 Android 离线重开应只见选段与来源。手机浏览器只给链接时明确显示保存范围。 | [Readeck 开发者的选区说明](https://addons.mozilla.org/en-US/firefox/addon/readeck/) · [Obsidian Web Clipper 选区变量](https://obsidian.md/help/web-clipper/variables) |
| 025 · 查更日期的依据 | 查更收件箱已有实际快照。区分出版方预告、按历史估算、最近成功检查；上游改期时替换旧预告，日期到了还没出章时不增加未读。 | [MANGA Plus FAQ，When are comics updated?](https://mangaplus.shueisha.co.jp/faq/eng/) · [Mihon 的预计日期与误差](https://mihon.app/docs/faq/updates/upcoming#why-are-my-chapter-updates-on-the-wrong-day) |
| 035 · 避免侧边误翻 | Web 漫画分页可设仅滑动，Android 横向分页仍有侧边点按处理。两端开「仅滑动」后边缘各点五次都留在原页，滑动正常，小中央区域仍可唤栏，重开仍生效。 | [Web 分页](../../templates/manga_reader.html) · [Android 分页](../../android/app/src/main/java/com/webnovel/mobile/MangaScreens.kt) · [Kobo 防误翻设置](https://help.kobo.com/hc/en-us/articles/21346752946839-Prevent-accidental-page-turns-while-reading) |
| 044 · 墨水屏全刷 | 现有墨水屏导出调整的是文件。实体 Android 墨水屏分别验每三页和每章全刷；无硬件支持的浏览器应按实际能力展示选项。 | [墨水屏导出](../../engine/manga/eink_book.py) · [Kobo 清残影手册](https://help.kobo.com/hc/en-us/articles/44388182029079-How-to-reduce-ghosting-on-your-Kobo-eReader-screen) |
| 081 · 回读后的同步 | 已读集合与当前页分开存储。手机离线从 30 回读 12，Web 重连能看到设备和准确位置，由读者选是否跟过去。重放相同记录不再重复提示。 | [KOReader 策略设置](https://github.com/koreader/koreader/blob/cd7c3cf4c6b67fcb83933bc27ad3586f4fd2a796/plugins/kosync.koplugin/main.lua#L323-L394) · [拉取、版本判断与提示](https://github.com/koreader/koreader/blob/cd7c3cf4c6b67fcb83933bc27ad3586f4fd2a796/plugins/kosync.koplugin/main.lua#L888-L928) |
| 083 · 失败后恢复备份 | 已有手动备份和中断恢复。桌面下一次备份遇满盘、手机失去目标写权限时，各自仍能看到上次成功及其内容范围，并实际从那版恢复分组和进度。 | [Android 备份](../../android/app/src/main/java/com/webnovel/mobile/Backup.kt) · [Suwayomi 备份设置](https://github.com/Suwayomi/Suwayomi-Server/wiki/Configuring-Suwayomi%E2%80%90Server#backup) · [Mihon 备份范围与恢复](https://mihon.app/docs/guides/backups#what-is-not-included-in-a-backup) |
| 086 · 离线阅读回传到原账号 | 现有 OPDS 本地导入可读。家庭服务器支持进度写入时，区分「保留服务器副本」和「导入本地」；先重连同名 B 账号不能写入 A 的离线进度，再连 A 仅同步一次。 | [Komga 离线阅读](https://komga.org/docs/guides/tritonpanels/#offline-reading) · [TritonPanels 的 Komga 与普通 OPDS 说明](https://tritonpanels.tritonapps.com/komga-app) |
| 120 · 导出后也看得到缺了哪章 | 当前预览报告缺章，导出会跳过无缓存章。允许选择保留目录占位。让 42 抓取失败、70 从未下载、另有主动排除的推广章；两端导出后用外部阅读器翻 41→42→43，补 42 重导只消去它的占位。 | [当前导出](../../engine/reader_export.py) · [FanFicFare 实际失败与尚未尝试的两个分支](https://github.com/JimmXinu/FanFicFare/blob/a7d198ab6a31efc2418108061182210b76d67d98/fanficfare/adapters/base_adapter.py#L548-L594) |

## 两个来源样本

- **Gallica 扫描册。** 法国国家图书馆页面列有《基督山伯爵》第一卷的 527 个视图。本轮从当前环境直接获取该册 IIIF 清单收到 HTTP 403。另取 IIIF 官方图书样例，实际解析出 5 个有序画布，并把第三幅扉页的缩小图解码为 240 × 346 JPEG。这两个结果属于不同书目。前者仍是待验证来源，后者可用于开发 149 的格式兼容。批量缓存、再分发及作品级使用条件需按馆方说明核对。[馆藏页](https://gallica.bnf.fr/ark:/12148/btv1b8600196s/f5.image) · [官方样例数据](https://iiif.io/api/cookbook/recipe/0009-book-1/manifest.json)
- **小説家になろう的书目。** 官方 API 区分作品更新时间和系统记录更新时间，还能按需返回作品编号及连载总话数，适合验证 025 的日期依据。此次请求官方示例作品字段时当前环境收到 HTTP 403。公开文档支持书目字段设计，正文、整章目录和离线使用仍待逐项核对。[官方 API 字段与示例](https://dev.syosetu.com/man/api/)

## 哪些能力排在前面

1. **先巩固从发现更新到断网读完的流程。** 优先做 140、141，再配合 143、145。可共用含重名话、原址修订、缺页和一次断网的固定样本，分别测误提醒、重复下载和离线完整率。当前开发分支的日历接入及阅读器设备验收仍应单独收尾。
2. **随后改善本地书的质量。** 把 142 和 120 的缺章占位放在同一份小说上验收，一次检查清洗误删、导出目录与可恢复原件。目录正确性与广告识别使用各自的指标。
3. **依赖成熟后再上专用能力。** 家庭到书申请随 089 一并退出。双栏阅读依赖 062，生词复习依赖 053。它们有独立用例，排期时可按真实用户需求与开发成本取舍。

本轮还核对了落回旧任务的实例。YACReader 的逐格和双页分别归入 029、028；Komga 与 ComicReadListManager 的书单缺册归 015；WebToEpub 的指定节点清理归 006、066；Readest 的阅读标尺归 050。它们为旧需求增加验证样本。[YACReader](https://www.yacreader.com/features) · [Komga 手册 · Import read lists from ComicRack](https://komga.org/docs/guides/readlists/) · [WebToEpub 默认解析器与 Test 操作](https://dteviot.github.io/Projects/webToEpub_DefaultParser.html) · [Readest 官方手册 · Reading ruler 与 Speed reading](https://readest.com/docs/customization#:~:text=Reading%20Ruler%20helps)
