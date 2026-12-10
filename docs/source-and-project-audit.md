# 4.0.0 书源实测、同类项目与新增迭代项

2026-11-30。原有 139 个读者任务继续按各自的验收条件推进。本次增加书源盘点、扩源候选、按仓库检索的功能索引，以及来源维护和家庭书库的验收场景。[原有功能对照](competitor-feature-gaps.md) · [GitHub 逐仓索引](research/github-reader-index.md) · [书源实测明细](research/source-stage-results.md)

12 月 1 日的扩展检索与 140–153 号研究候选已另行归档，按仓库 ID 与本页旧样本核重。[第七轮功能与验收设计](research/reader-workflows-round-7.md) · [新增检索快照](research/github-reader-round-7.md)

## 基础能力核查

| 检查对象 | 结果 | 读者会感受到什么 |
|---|---|---|
| 小说源数量 | 36 份配置、32 个不同 UID，Android 出厂启用 17 个。桌面逐源记录包含新增的青空文库。 | 配置文件数会受重复文件影响，同站不同镜像也可能同时失效。 |
| 小说取数 | Android 模拟器有 14/17 个默认源能完成搜索、目录和正文。另外 15 个默认停用源逐一复验，10 个取得样章。两组合计 24/32。爱下电子书和一个御宅屋配置在该环境超时，思路客的一个镜像返回 503。 | 停用源有可恢复候选，其中包含同一书库的镜像。是否启用可据本机实测决定。单次样章通过不能保证作品后段完整。 |
| 漫画取数 | 桌面注册 8 个通道，Android 提供其中 7 个。拷贝漫画、禁漫天堂、nhentai、MangaDex、xkcd 原版与繁中译本有设备解码记录。 | 包子漫画在该网络下搜索返回 HTTP 403。[分阶段实测](research/source-stage-results.md#漫画) |
| 新增小说来源 | 中文维基文库提供 24 个古典小说版本。青空文库提供日文一般小说书目，按作品卡保留作者和译者。 | 输入“古典小说”能选不同版本，搜索“绿野仙踪”能找到李百川原著。青空支持书名、读音、作者和译者检索。[新增三部的验收记录](research/wikisource-catalog-verification.md) |
| 新增漫画来源 | xkcd 原版与繁中译本保留独立的作品、来源和下载记录。 | 模拟器已通过第 353 篇《Python》核对译本的搜索、下载与离线页。[译本验证](research/source-stage-results.md#xkcd-繁中译本) |
| 公共电子书目录 | Wolne Lektury 与 Unglue.it 加入 Web 和 Android 的在线书目。 | 两个来源都在模拟器通过正式入口下载 EPUB，再从本地章节接口读到作品正文。[分阶段结果](research/source-stage-results.md#公共书目取回正文) |
| 失败归因 | 修正小说专属适配器把搜索异常吞成空列表的路径，搜索工作线程和来源自检现在能取得原错误。探针优先使用各源的自检词；目录从序文或“新书感言”开始时，额外识别实际章节并记录章名。 | 9 个原先会抽到序文或感言的来源复测了实际章节。例如啃书网读取《剑来·第一章 惊蛰》3,029 字。 |
| 相关推荐 | Web 和 Android 的作品详情可从书库找同作者、同题材作品。漫画在线详情还可展示来源推荐。 | 本地条目仍走本地目录；模拟器已验证点开另一部作品后返回原作，Chrome 已验证同作者小说往返。 |

## GitHub 与站外调研

32 组检索包含漫画、轻小说、EPUB、OPDS、书源、下载、听书及家庭书库，覆盖中文、英文、日文、韩文、法文和葡萄牙文条件。逐页读完这些查询本次返回的 1,851 条命中，按仓库 ID 合并得 1,515 个候选。已取得 1,483 份根目录 README 并记录具体提交。先复核 161 个用途待定条目，再逐条辨认剩余 498 项，原查询的 1,515 项现均有初筛用途。小说创作、教程和无关工具也保留检索来源。把专项调研中引用的项目按 GitHub 仓库 ID 与原检索集核重，另有 34 个仓库。随后补查 38 个日文青空阅读项目，其中 37 个此前未收录，累计 1,586 个候选。此次来源分组与迁移专项再复核 5 项，其中仅 ShinKu 为新增，累计 1,587 个不同仓库。原查询中缺少可读 README 的 32 个仓库已补查仓库目录和作者简介，其中 3 个根目录 README 为空。其中有 12 个可从项目说明和目录识别为随书示例或教学资料。部分源库只是配置集合，另有同名分支和中文分词造成的误命中。索引给每个候选保留检索条件、初筛用途、主题、许可字段与归档状态。GitHub 之外补查项目官方手册和 GNOME 应用目录。此范围仍会漏掉私有仓库、没有相关描述的实现和部分小语种项目。[逐条记录和检索条件](research/github-reader-index.md) · [GNOME Komikku](https://apps.gnome.org/Komikku/)

下表按作者文档逐项核对，给出与本项目的具体结合方式。表内体验判断来自文档对照，本轮未逐个安装这些竞品。

另从固定提交的 1,040 份项目说明中，提取到 343 个仓库的 575 组「仓库、功能方向」线索。可点入作者原文对应行，核对语音朗读、双页、查词、跨设备进度等操作。原文中术语涉及的范围可能比本项目验收项窄。[逐仓功能与原文行号](research/github-feature-evidence.md)

| 参考项目 | 作者列出的能力 | 对本项目的具体意义 |
|---|---|---|
| Yomi | 支持不同生态的扩展索引，并可合并导入 Mihon、Tachimanga 的备份。 | 010 应区分“索引可读”和“插件可运行”；跨阅读器迁移应先预览重复作品与进度冲突。[项目说明](https://github.com/PacoDealer/Yomi) |
| onidoku | 浏览器扩展能添加 Paperback 来源，也有面向自托管服务器的阅读路径。 | 086 增加从远端打开同名作品、回写到正确服务器身份的验收。[项目说明](https://github.com/onidoku/app) |
| Codexa | OPDS 书目可先预览，支持整文件夹进入书架并检测陈旧书目。 | 084 拆成浏览、预览、选择性同步。移出远端文件夹的项目需要单独提示。[项目说明](https://github.com/thehijacker/codexa) |
| oboku | OPDS 能作为内容同步来源，文档说明可获取的资源范围和限制。 | 订阅过程中区分书目、可取文件和不可取得的项目，保存每项同步结果。[OPDS 文档](https://docs.oboku.me/sources/opds) |
| Mankai | 支持 Komga、Kavita、Suwayomi、OPDS 及 SMB、SFTP、NFS、WebDAV 等文件来源。 | 家庭来源需要单独记录连接方式。验收包括掉线后读缓存、重连后认回原作品。[项目说明](https://github.com/mankai-app/mankai) |
| Trove | 自托管电子书、漫画和有声书库，支持 Kobo、KOReader 和 OPDS。 | 085 与 088 要分别测目录发布与阅读位置往返，校验同书不同文件版本。[项目说明](https://github.com/X2-Consult/trove) |
| GNOME Komikku | 离线阅读、多种翻页方向、自动下载更新和外部追踪。 | 跳读、回读之后，下载新章和向追踪服务报告进度应各自有结果。[官方应用页](https://apps.gnome.org/Komikku/) |
| LightNovelReader | Compose 多数据源轻小说阅读、EPUB 导出、书架与更新提醒。 | 用含章节插图的样本从更新提醒进入，导出后在另一阅读器核对目录与图序。[项目说明](https://github.com/dmzz-yyhyy/LightNovelReader) |
| Venera-Next | 同时支持本地漫画、WebDAV 和第三方网络来源。 | 本地、远程文件和站点目录拥有不同身份；同一本书三条路径的续读要可重现。[项目说明](https://github.com/CyrilPeng/Venera-Next) |
| Flow | 浏览器内 EPUB 检索、插图预览、注释与数据导出。 | Web 端补验从命中段落打开大图、返回高亮、随后导出注释的操作链。[项目说明](https://github.com/pacexy/flow) |
| murerkinn/bookshelf | OPDS 目录可按系列顺序取书，同一作品各文件分别标注大小。 | Web 和 Android 已在取书按钮上显示来源声明的文件大小。085 的发布端仍须验证一本书有多种格式及同系列的次序。[取书协议](https://github.com/murerkinn/bookshelf/blob/f057c00c143523b8ad7b66f564e7d597c75bfc12/docs/opds.md) |
| EDRLab catalog-registry | 参考数据有 8 个推荐条目及 4 个图书馆条目，目录链接可能指向网页、音频或 OPDS。 | 084 需要在选择机构之前说明服务类型、语言及取书条件。公开名单不直接写入本机可用源数。[推荐数据](https://github.com/edrlab/catalog-registry/blob/4175166f8255fc8ee3c5b9ce3870aa8bd9d1b80e/data/recommended.json) · [图书馆数据](https://github.com/edrlab/catalog-registry/blob/4175166f8255fc8ee3c5b9ce3870aa8bd9d1b80e/data/libraries.json) |
| Later.Ink | 将稍后读队列发布成 OPDS，阅读时生成单篇 EPUB，保留上游队列。 | 008 和 085 增加同一篇文章重新取书的场景，区分本机已读、已获取和上游归档三个动作。[项目说明](https://github.com/brendanlefebvre/later-ink) |
| Pocketbeam | 电纸书通过 OPDS 或 WebDAV 拉取新增及改版文件。 | 084、086 要测同名文件修订后仅更新该项，并让读者找回旧版的位置。[项目说明](https://github.com/haraldpdl/pocketbeam) |
| Tranga | 自动下载漫画及元数据，下载后通知 Komga 或 Kavita 扫描书库。 | 新增验收场景为最后一张图落盘后再触发扫描，失败重试不重复通知。自定义连接器另有开发分支。[项目说明](https://github.com/C9Glax/tranga) |
| Origo Source Protocol | 来源可声明检索、书籍、分页目录和章节资源，并可选提供分类和榜单。 | 005、010 可比较由来源提供 HTTP 服务和本机安装插件两条路径。需要两个使用相同书籍 ID 的来源验证身份隔离。[协议](https://github.com/miloquinn/origo-source-protocol) |
| xin-verify-book-source | 校验网址能否打开，可去重并输出结果。作者说明搜索结果尚未校验。 | 来源管理可借鉴重复项处理，搜索、目录、正文及首图继续独立验收。[项目说明](https://github.com/CalmXin/xin-verify-book-source) |

### 从远程书库、选文章和跨系列书单补充的验收

本次复核还找到了以下可直接用于验收的操作。与原编号重复的能力沿用原编号，保留新增的边界情形。

| 项目 | 作者提供的操作 | 在本项目中如何核对 |
|---|---|---|
| OPDS Page Streaming Extension | 从目录提供的分页地址请求指定页，读者可以先看漫画再决定是否下载整本。 | 084 支持整本 CBZ 和 Atom 逐页入口。Chrome 和 Android 模拟器已验证无整包链接时直接跳末页、仅保存该页、断开书目后重开和缺页提示。[协议作者](https://github.com/anansi-project/opds-pse) |
| RSS Books | 读者勾选订阅中的文章，预览选文后生成一期 EPUB。 | 007 和 008 需覆盖同一篇推送两次、只导出手选文章以及导出后依旧能打开原文。[作者说明](https://github.com/JonahZander/rss_books) |
| CBL-ReadingLists | 按故事事件维护跨系列阅读顺序，以 CBL 文件供阅读器导入。 | 015 可用真实书单验证同一期漫画出现在两份清单、某一期本地缺失和导入后重排。重复导入也要保留读到哪一期。[项目说明](https://github.com/DieselTech/CBL-ReadingLists) |
| Passage | 集中检索 Kindle 与 KOReader 等设备的摘录，保存书封并备份。 | 047、088 补测同一句在两个版本中页码不同及离线设备晚同步。摘录来源、章内定位与最后续读位置要能分别找回。[作者说明](https://github.com/skyerus/passage) |
| Library Sync for KOReader | 按馆藏或书架把缺少的 EPUB、CBZ 补到电纸书，镜像删除另行启用。 | 086 补测远端移出收藏后，已下载文件能否继续阅读，以及主动选择镜像前能否预览受影响作品。[作者说明](https://github.com/komadorirobin/library-sync.koplugin) |

### 日文小说阅读和导出专项

下列项目来自补充的日文专项检索，独立于 32 组 GitHub 查询的计数。下表按作者文档逐一记录。

| 项目 | 读者能做什么 | 对应实现或待验收事项 |
|---|---|---|
| 青空文庫リーダー（smartglass-lab） | 在小屏按页读青空作品，字库外的字从原站图片编号恢复成 Unicode。 | 本项目已在青空适配器按 JIS X 0213 面区点恢复文字。无法识别的图片保留原站文字说明；已测试第一、第二字面各一例。[作者说明](https://github.com/smartglass-lab/aozora-reader) |
| ッツ Ebook Reader | 可调节注音显示，在阅读器内使用 Yomitan 等词典扩展。 | 当前青空的纯文本阅读与导出保留汉字。可选注音与查词需要额外保存原文结构并保持阅读位置稳定。[项目说明](https://github.com/ttu-ttu/ebook-reader) |
| AozoraEpub3 | 输出横排或竖排 EPUB，可给 Kobo 段落添加书签定位编号。 | 058 已实测两端导出竖排 EPUB，并在 Foliate 引擎中往返翻章。Kobo 重开后恢复原段仍待验。[作者说明](https://github.com/hmdev/AozoraEpub3) |
| ayati/novel_downloader | 导出 EPUB 时写入来源名称与底本地址；分享已在历史中的链接时可直接查更。 | 本项目已有下载、历史和查更。待核对分享旧链接时能否认回书架版本，以及导出后能否找到同一底本。[作者说明](https://github.com/ayati/novel_downloader) |
| Aozora Viewer | 在同一桌面阅读器中搜索青空文库、竖排阅读与朗读。 | 青空搜索和本地正文已接入。跨端的日文语音选择、停止后恢复原句与竖排阅读仍需验收。[项目说明](https://github.com/c1t0d0s0/aozora-viewer) |

### 公共书目与漫画服务器专项

本表补充核对 5 个项目。其中 catalog-registry、Issued 与 Prismedia 已在 1,515 项索引内，以下逐项记录发现和使用结果。古登堡与 textos.info 以目录服务的方式接入，按需取书；不计入逐章抓取的小说 UID 或漫画适配器数量。

| 项目 | 核对到的能力 | 本项目已接入或还需验证的部分 |
|---|---|---|
| EDRLab catalog-registry | 发布用于客户端互操作的目录注册表，目录条目本身还会指向另一个书目或网站。 | 识别 JSON 注册表中指向 OPDS 目录的 catalog 链接，用其登记的古登堡目录实测中文书名检索。普通网页入口不能作为下载书目。[作者仓库](https://github.com/edrlab/catalog-registry) |
| EDRLab publications | 同一 OPDS 目录可列多语种技术文档，获取链接指向单独的 EPUB。 | 解析样本识别英语、法语两个版本和各自文件。两种语言的正版文档保留独立条目。[出版目录](https://github.com/edrlab/publications) |
| Codex 漫画书库（ajslater/codex） | 按出版社、系列、单期、文件夹和书单浏览，并支持漫画流式阅读和远程进度。 | 实际读取其公开示范目录的分组与相对地址，导入一卷并在 Android 打开本地首尾页。按页流式远读、将阅读位置写回服务器仍待开发。[作者文档及演示](https://github.com/ajslater/codex#-demonstration) |
| Issued | 家庭 NAS 暂时没有挂载漫画目录时，服务端保留数据库，等文件就绪再供读取。 | 纳入 086 的断线场景。验收时先卸载测试共享，确认已下载版本与书架个人记录仍可用，恢复后再辨认原远端文件。[作者仓库](https://github.com/metalogico/issued) |
| Prismedia | OPDS 条目包含作者、简介和可获取格式，服务器可输出 CBZ 或 ZIP 媒体类型。 | 阅读器可识别明确标为 CBZ 的文件，并对标作 ZIP 的链接核对扩展名；归档导入时再校验实际内容。登录型书库另需认证测试。[作者文档](https://pauljoda.github.io/Prismedia/docs/library/opds) |

古登堡的公开 OPDS 2 结果同时给出候选作品与排序、主题及语言筛选。西语书库使用 OPDS 1.2 的 Atom 导航，并用单独的 OpenSearch 描述提供检索模板。两种结构已通过同一书架入口接入。[OPDS 1.2 规范](https://specs.opds.io/opds-1.2) · [OPDS 2.0 规范](https://specs.opds.io/opds-2.0) · [古登堡书目](https://opds-test.pglaf.org/opds/) · [textos.info 书目](https://www.textos.info/catalogo.atom) · [项目验收](4.0.0-development.md#公共书目取书)

### 自建来源分组、组内搜索与失效书源迁移

**TachiyomiSY · 来源分类已实现，组内搜索是提案。** 在设置的 Browse → Sources → Edit categories 建组后，一个来源可归入多个分类。#1320 希望全局搜索也能选这些组，发起人后来指向同诉求的 #959，#1320 以 `not_planned` 关闭。核对上游默认分支，普通全局搜索的范围仍只有 All 和 PinnedOnly。漫画迁移则已有“复制”和“替换”两条调用路径。[#1320 及发起人说明](https://github.com/jobobby04/TachiyomiSY/issues/1320#issuecomment-2508456218) · [#959](https://github.com/jobobby04/TachiyomiSY/issues/959) · [来源与分类的保存](https://github.com/jobobby04/TachiyomiSY/blob/5c77cad3039dc846943196beb97cba586d470efe/app/src/main/java/eu/kanade/domain/source/interactor/SetSourceCategories.kt#L16-L25) · [搜索范围](https://github.com/jobobby04/TachiyomiSY/blob/5c77cad3039dc846943196beb97cba586d470efe/app/src/main/java/eu/kanade/tachiyomi/ui/browse/source/globalsearch/SearchViewModel.kt#L239-L242) · [漫画迁移操作](https://github.com/jobobby04/TachiyomiSY/blob/5c77cad3039dc846943196beb97cba586d470efe/app/src/main/java/mihon/feature/migration/list/MigrationListViewModel.kt#L280-L308)

**tsundoku · 命名分组实际约束搜索。** #378 于 2026-08-04 合并。长按来源的图钉或从来源选项建组，把 A、B 加入同一组，留下组外的 C。在全局搜索再点已选中的 Pinned，展开组名并选择该组。漫画和小说各自先限定来源类型，再按组内来源 ID 选择要查询的来源。可在两个搜索入口分别验证 C 都不参与。[PR #378 与操作截图](https://github.com/tsundoku-otaku/tsundoku/pull/378) · [组名选择器](https://github.com/tsundoku-otaku/tsundoku/blob/1bd99fc88aa0444e28d2d977c13b225618a0d440/app/src/main/java/eu/kanade/presentation/browse/components/GlobalSearchToolbar.kt#L174-L190) · [漫画查询范围](https://github.com/tsundoku-otaku/tsundoku/blob/1bd99fc88aa0444e28d2d977c13b225618a0d440/app/src/main/java/eu/kanade/tachiyomi/ui/browse/source/globalsearch/GlobalSearchScreenModel.kt#L22-L32) · [小说查询范围](https://github.com/tsundoku-otaku/tsundoku/blob/1bd99fc88aa0444e28d2d977c13b225618a0d440/app/src/main/java/eu/kanade/tachiyomi/ui/browse/source/globalsearch/NovelGlobalSearchScreenModel.kt#L22-L33)

**Reikai · README 的合并对象是作品。** 同一作品的多个来源版本可合成一张书架卡片。自定义来源分类曾列入路线图，随后被无限期搁置，当前全局搜索的来源范围仍为 All / PinnedOnly。[README 对合并的介绍](https://github.com/unseensnick/Reikai/blob/00206fe6ae0c6cf87e2f6114b59164ea295a6fd1/README.md#L39-L42) · [早期路线图](https://github.com/unseensnick/Reikai/blob/e28f523d90dbcee6fec2854ac8b785bd579c950b/ROADMAP.md#L50) · [搁置记录](https://github.com/unseensnick/Reikai/blob/00206fe6ae0c6cf87e2f6114b59164ea295a6fd1/docs/dev/parked.md#L67) · [全局搜索类型](https://github.com/unseensnick/Reikai/blob/00206fe6ae0c6cf87e2f6114b59164ea295a6fd1/app/src/main/java/reikai/presentation/browse/globalsearch/BrowseSearchRow.kt#L8-L9)

Reikai 的作品迁移已实现。从书库更新错误页选择同一类型的作品，核对候选后可复制或替换。小说按可识别章号匹配，又将不高于最高已读章号的目标章节标为已读。只读过第 1、3 章时，第 2 章可能随迁移变成已读。已下载文件不会复制到新源，确认时可选择保留旧下载。[错误页迁移入口](https://github.com/unseensnick/Reikai/blob/00206fe6ae0c6cf87e2f6114b59164ea295a6fd1/app/src/main/java/reikai/presentation/library/updateerror/UpdateErrorsScreen.kt#L89-L107) · [候选复核与复制](https://github.com/unseensnick/Reikai/blob/00206fe6ae0c6cf87e2f6114b59164ea295a6fd1/docs/guides/source-migration.md#L74-L86) · [小说已读和章内位置](https://github.com/unseensnick/Reikai/blob/00206fe6ae0c6cf87e2f6114b59164ea295a6fd1/app/src/main/java/reikai/domain/novel/interactor/MigrateNovelUseCase.kt#L232-L254) · [原下载的去留](https://github.com/unseensnick/Reikai/blob/00206fe6ae0c6cf87e2f6114b59164ea295a6fd1/docs/guides/source-migration.md#L17-L21)

**ShinKu · 缺少扩展和单书更新失败有不同入口。** README 提到两种迁移工具。作者代码从书架作品提取来源 ID。只有来源管理器返回 `StubSource` 且 ID 不等于 1 才列为失效。扫描后点来源，进入该源的漫画清单。另一个入口读取作品的 `lastUpdateError`，点失败作品直接搜索替代版本。复验时可分别卸载测试扩展、保留扩展但使一本书的目录请求失败。前者在扫描中按源出现，后者在更新失败页按书出现。[README 介绍](https://github.com/Harrys-HQ/ShinKu/blob/67434a03337378aff6ffa87286bcdd4589672d1b/README.md#L60-L61) · [扫描条件](https://github.com/Harrys-HQ/ShinKu/blob/67434a03337378aff6ffa87286bcdd4589672d1b/app/src/main/java/com/shinku/reader/data/migration/DeadSourceScannerJob.kt#L42-L55) · [从来源看受影响作品](https://github.com/Harrys-HQ/ShinKu/blob/67434a03337378aff6ffa87286bcdd4589672d1b/app/src/main/java/com/shinku/reader/ui/browse/migration/dead/DeadSourceScannerScreen.kt#L87-L93) · [写入更新结果](https://github.com/Harrys-HQ/ShinKu/blob/67434a03337378aff6ffa87286bcdd4589672d1b/app/src/main/java/com/shinku/reader/data/library/LibraryUpdateJob.kt#L539-L561) · [失败清单的取数条件](https://github.com/Harrys-HQ/ShinKu/blob/67434a03337378aff6ffa87286bcdd4589672d1b/app/src/main/java/com/shinku/reader/ui/browse/migration/failed/FailedUpdatesMigrationScreen.kt#L156-L164) · [从作品发起迁移](https://github.com/Harrys-HQ/ShinKu/blob/67434a03337378aff6ffa87286bcdd4589672d1b/app/src/main/java/com/shinku/reader/ui/browse/migration/failed/FailedUpdatesMigrationScreen.kt#L85-L91)

**LNReader · 小说迁移可选择重下旧版已下载的章节。** 补查这个独立客户端，是因为它把封面、元数据和重新下载做成三个独立选择。代码按章号对齐，把书签、已读状态和章内进度写到目标章。若缺少可用章号，会跳过当前配对。勾选重下只会把匹配到的已下载章节加入新源队列。用一章无编号的番外即可复核这个边界。[迁移确认选项](https://github.com/lnreader/lnreader/blob/64f85879851ede6480ace51bb14011f434989fcb/src/screens/browse/migration/MigrationReviewDialog.tsx#L39-L88) · [章节匹配与重新下载](https://github.com/lnreader/lnreader/blob/64f85879851ede6480ace51bb14011f434989fcb/src/services/migrate/migrateNovel.ts#L156-L216)

#### 本项目的操作与复验

| 场景 | 本地入口、可观察结果 |
|---|---|
| 已验证 · 按组选源 | Web 在“来源管理 → 我的来源分组”新建组，勾选中文维基文库，保存并刷新，组内搜“钱彩”，打开《說岳全傳》，详情地址带 `source_uid=zh.wikisource.org`。另一个 Chrome 用例让组内小说源失败、漫画源返回结果，记录到的查询只有所选两项，漫画详情链接仍指向成功的来源。移除来源后分组保留其记录，同一身份重新导入后会显示新的名称和启停状态。Android 在“浏览 → 来源分组”使用同一接口，已有建组、搜索、备份恢复和删除的仪器测试。[Web 测试](../tests/test_source_groups.py) · [分组 API](../server/source_groups.py) · [Android 测试](../android/app/src/androidTest/java/com/webnovel/mobile/SourceGroupsUiTest.kt) |
| 已有 · 来源掉线后的操作 | 在漫画追更收件箱可对检查失败的作品点“重试这部”。小说多源结果的详情可切换当前来源并重新加载目录。漫画持久记录只把拷贝漫画的两个传输入口归到同一身份。单书转移包能在另一测试库恢复已有版本、下载和阅读记录。同名异版及中断恢复已有测试。[收件箱操作](../static/js/manga_inbox.js) · [小说切源](../templates/novel_detail.html) · [漫画身份](../server/state.py) · [单书转移测试](../tests/test_book_transfer.py) |
| 待实现、待验收 · 将失效作品迁到另一站 | 当前未找到从故障作品选定异站版本、核对两套目录并写入目标书架的完整入口。可用旧源失效的测试书，仅读第 1、3 章，在第 3 章中途留书签，让新源同名异版插入序章、缺一篇番外。先取消一次，核对旧下载与进度，再选定正确版本，逐项检查第 2 章仍未读、书签能回到目标正文、缺章有提示，重试后没有重复书架记录。单独制造一次超时并恢复，用原源重试，核对作品身份和下载仍指向原版。 |

本轮在隔离测试库执行 `venv/bin/python -m pytest -p no:cacheprovider tests/test_source_groups.py tests/test_book_transfer.py`，14 项通过，含真实 Chrome。Android 本轮核对现有仪器测试代码。竞品结论来自 GitHub 固定提交的源码与作者文档。

## 把逐仓主题落到本项目

下列仓库数来自 1,483 份已读 README 的术语统计，同一项目可出现多次。每行给出本项目已有的操作，以及还需要验证或实现的具体操作。优先级仍由读者任务和故障影响决定。

| 调研主题与提及数 | 项目已有入口 | 尚需覆盖的操作 |
|---|---|---|
| 来源扩展 150、追更 33 | 来源可注册、自检，声明式小说源可从仓库选择性安装。收藏有追更收件箱。 | 005 的漫画扩展运行时，019、025 的按收藏设自动下载和检查条件。[漫画来源管理](../engine/manga/manager.py) · [收件箱](../templates/manga_inbox.html) |
| 书架 223、离线 107 | 本地目录、收藏、个人分组和按书管理阅读状态。 | 012 的动态分组，021、022 在作品换源、两组目录错位时保住跳读记录。[个人书架](../server/shelves.py) · [阅读状态](../server/reading_status.py) |
| 格式 622、存档导出 360、清洗 33 | EPUB 导入导出、CBZ 导入、小说清洗复查、逐书转移。 | 066、067 的按书源替换与用户分章规则；070 将新章更新到已导出的电子书。[导入](../engine/epub_import.py) · [导出](../engine/epub_export.py) · [清洗](../engine/cleaning_review.py) |
| 下载调度 46 | 按章补下载及本地完成度识别。 | 失败重试分别覆盖站点暂时不可达、只缺一页、原章 ID 已变化；116 验证清理时保留唯一原件。[漫画下载管理](../engine/manga/download_manager.py) |
| 注释 323、跨设备进度 72 | 本地位置、已读章节和单书转移可保留。 | 047、094 导出摘录后可回到原文；088 区分最后位置、最远位置和实际已读集合。[单书转移](../engine/book_transfer.py) |
| OPDS 186、家庭漫画库 94、WebDAV 85 | 公共 OPDS 已支持浏览、筛选和选择 EPUB、TXT 或 CBZ 加入本地书架。 | 084、085、086 仍须验收私有目录认证、发布本地目录、从远端打开并回写位置。导入文件成功只覆盖其中的取书步骤。[现有功能对照](competitor-feature-gaps.md) |
| 电纸书 166、朗读 152、无障碍 49 | 可把书导出交给其他阅读器；作品详情、书内导航和阅读进度已有本地实现。 | 分别检查 051 的朗读中断与恢复、073 的墨水屏漫画输出、088 的位置同步和 133 的脚注朗读偏好。[现有功能对照](competitor-feature-gaps.md) |

## 扩源生态的实际规模

| 上游 | 本次实际读取的清单 | 整合条件 |
|---|---|---|
| Venera 配置 | 33 项。包含拷贝漫画的两种配置，也包含连接私人服务器的配置。 | 先核对来源身份与适配器能力。Komga/Kavita 放到家庭书库任务，拷贝多账号配置不另算内容库。[固定版本索引](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/index.json) |
| LNReader 插件 | 直接位于语言或共享目录下的 JS/TS 文件 231 个，14 个文件名明确标记 broken，中文目录 8 个。 | 优先审查中文样本的搜索、目录、正文和插图契约，单独记录失效和共用模板。[来源目录](https://github.com/LNReader/lnreader-plugins/tree/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins) |
| Keiyoushi | 22 个分类目录，按每个来源的 build.gradle.kts 识别出 1,723 个构建模块，其中 zh 有 83 个。 | 这些是供其运行时构建的模块。逐项比较来源、语言、交互与授权范围；移动安装量不能据此增长。[模块目录](https://github.com/keiyoushi/extensions-source/tree/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src) |
| XIU2/Yuedu | 作者的合集内有 22 份小说源声明。 | 对照本项目现有 UID、域名和规则语法，区分可直接用的声明式规则及依赖外部运行时的规则。[固定版本合集](https://github.com/XIU2/Yuedu/blob/426b24f59aa763ee0f2d9cc094612d2ef42c8293/shuyuan) |

[包含逐项名称的扩源候选清单](research/source-candidates.md)

## 追加到迭代清单的验收场景

| 优先级 | 交付内容 | 验收情境 | 现状 |
|---|---|---|---|
| P0 | 双端分阶段来源健康记录 | 同一来源分别返回空结果、非 JSON 网页、403、有效目录但首图坏文件；重试只针对失败来源。前台显示上次成功阶段、时间及本次错误。 | Web 和 Android 已支持停用小说源单独取样、漫画源单独验图、按阶段展示最近结果和上次通过时间。Chrome 验证任务冲突、切源、失败重试和手动启用。模拟器逐个复验 7 个漫画源。两端可展开此前五次实测，查看各次最后通过的阶段和失败原因；相同任务的落盘进度不重复计入。 |
| P0 | 版本化来源升级与回退 | 来源更新导致章序变化，旧下载与进度仍按稳定章节身份打开。只撤回这次来源升级后，手动停用、用户新增来源和书架不丢失。 | 小说仓库可看变更字段和受影响的本地作品、缓存章节数。手工导入和仓库更新共用单源回退。已验证旧文件名、手动停用和目录重排后通过章节 URL 找回 62% 进度。内置种子升级与手工更新交错、跨设备冲突仍待验。关联 006、010。 |
| P1 | 选择性安装来源 | 浏览仓库时逐项显示语种、规则格式、所需运行时与可用阶段，选一项试跑到正文或首图后加入。重复导入同一仓库能认回已有来源。 | 双端可订阅、按状态筛选、取样和选择性安装声明式小说规则，取样结果随对应规则保存。Venera JavaScript 和扩展 APK 标注宿主要求，漫画扩展加载仍待开发。关联 005、010。 |
| P1 | 家庭书库订阅一个目录 | 浏览远程书库不产生下载，单独预览，然后同步指定文件夹；目录内有同名作品、改名文件、远端移除项时都逐项说明。 | 已支持在公网目录浏览和逐书选取；局域网连接、文件夹同步及远端变更识别待开发。关联 084、086。 |
| P1 | 异构书库迁移预览 | 导入其他阅读器的收藏、分组和跳读记录；预览哪些能精确匹配，合并后原有较新进度可保留，重复导入无副作用。 | 本项目已有逐书转移；第三方备份格式映射待开发。 |
| P1 | 远端阅读状态的冲突处理 | 同书在网页与电纸书上分别读到不同位置；断网重连后读者可选续读点，已读章节集合保留跳过的空洞。 | 本地已有阅读记录。多设备协议与回写冲突待开发。关联 088。 |
| P2 | 来源提供的题注与无障碍描述 | 单幅漫画可主动查看作者题注，读屏可读出说明；缺少说明时仍能正常翻页，静态图有外部互动版本时可回到来源页。 | xkcd 已保留官方 alt 与作品 URL。逐页双端标签、互动作品说明待开发。 |

来源实测和新适配器单独记入开发验收。候选仓库数、可构建模块数以及单次通过的源数均不计作 4.0.0 已交付功能数。


### 日文阅读项目补出的体验

| 操作 | 本项目现状及可验收的补充 |
|---|---|
| 在原文选定位置开始定点速读 | 加入候选。在同一本本地小说中按原文位置启动，可调速度、暂停和返回。切换前后的正文位置须一致。[RSVP Reader 的操作说明](https://github.com/usisks/RSVP-Reader/blob/616f57a3d0e1222cc91759f158610402a8f5d0c0/README.md#L14-L19) |
| 按次日日期发现一部可离线阅读的作品 | 订阅能汇总来源书目。每日选书可从本地完整作品中产生，当天重开保留同一本，读过或选择跳过的书按照用户选择处理。[M5Paper 每日选书](https://github.com/qnaiv/m5paper-aozora-reader-and-server/blob/d7ecb07612b0c021ddeb7f0e06b057bbd2ce3b3e/README.md#L3) |
| 注视阅读的辅助操作 | 眼动实验提供了适合手部操作不便读者的对照。验收需测误触与替代手势，且由读者主动开启摄像头。此项仍属探索。[WebGazer 项目说明](https://github.com/mitonnu/aozora-eyetracking-reader/blob/465e065bb51067235333c6047d9f9b2ff375bb6b/README.md#L5) |
