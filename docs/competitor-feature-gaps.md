# 同类阅读产品功能差距与迭代机会

**现行范围（2026-12-12）：** 本文各轮差距及“候选”状态保留首次研究时的上下文，不能据此计算当前缺项。001–171 扣除 10 项社交／账号和 7 项外设退出项后，有效 154 项；154 项均已有声明范围内实现及阶段操作记录，128 仍有两组外部配置未验，不计通过。Linux 用户端已退出。逐项现状、扩展编号证据和发布门统一见[发布验收矩阵](4.0.0-acceptance-matrix.md)。第八、九轮原件随仓库保留，不把历史检索线索数当成逐仓实测数。

前六轮于 2026 年 11 月 29–30 日核对。对照范围包括 Android 独立 APK、桌面 Web 和共享 Python 引擎。参考基线为 3.0.0 及本地工作树（基础提交 `659764e5`）。已落在候选代码里的能力也算已有。首轮对照 42 个项目，记录 110 项差异，其中 71 项缺少入口、38 项可深化、1 项存在双端差异。第二轮增加 Kindle、Kobo、Libby、wallabag 和 Sigil，沿具体操作补录 12 项。第三轮查阅 ReadEra、Librera、FBReader、Moon+ Reader 和 PocketBook Reader 的官方说明，新增 7 项。第四轮复核已收录的 Thorium Desktop，并新增 Dolphin EasyReader。四轮累计 53 个产品或开源项目、133 个比较项。第五轮增加 Serial Reader、The StoryGraph 和 Hardcover，补录 6 个读者任务。第六轮增加 BookWyrm 与 Open Library，核对已有书架与版本管理需求的验收条件。累计 58 个参考产品、139 项差异。按各项首次核查时的状态统计，92 项缺少入口、46 项可深化、1 项属于双端差异。开发进展单独列在[4.0.0 验收记录](4.0.0-development.md)。

**4.0.0 完成条件。** 2026 年 12 月 2 日起，产品面向独立的个人书库。原 139 个调研编号保留，其中 9 项因涉及社交、账号或向其他人开放书库而退出，剩余 130 项继续按操作和适用平台验收。退出项单独标注，完成数只取实际验收结果。本人设备迁移、个人笔记、文件导出和公共书目检索继续保留。[阶段构建验收](4.0.0-development.md)

扩展调查新增了逐仓索引、来源对照和七个验收场景。有关联的场景沿用原编号；基础来源在独立清单记录运行结果。[书源与项目扩展调查](source-and-project-audit.md)

## 本轮定向复核与增量验收（2026-12-02）

本次先核对整个工作区，再对 GitHub 做定向检索与一手正文读取。开发基线为 `feature/reader-4.0.0@fcf5a3c0` 加已有未提交变化，不是已发布包。前九轮已经积累至 171 号，本次**不增加产品功能编号、不重报历史仓库线索数**，重点将上游经验转成现有编号的回归、集成与排期。[更新后的开发队列](4.0.0-development.md#基于-github-复核的开发队列)

### 本次实际读到的上游证据

六个阅读相关项目用于功能对照，restic 只作恢复机制参照。README 是作者能力声明；固定提交是特定实现路径证据；均不等于本次运行过对方软件。下表各源于 2026-12-02 读取，未做同机性能或识别准确率比较，不依据星数或仓库数量宣称领先。

| 项目与读取来源 | 正文支持的观察 | 对本项目的补充与取舍 |
|---|---|---|
| [Mihon 仓库](https://github.com/mihonapp/mihon)、[发布记录](https://github.com/mihonapp/mihon/releases)、[取消请求修复 e1f0f8f](https://github.com/mihonapp/mihon/commit/e1f0f8f10e174305c5cfaa71405b29b6c7117510) | README 列出本地阅读、分类、定时更新与备份。发布页提示后续将不再恢复旧 `.tachibk`，且列出暂停产生重复文件等修复。所读取消提交在读取响应体时传播取消，并避免旧任务退出覆盖后续加载状态。 | 对 078 建生产者版本/格式/支持字段矩阵；对 042/121 加慢响应体、跳走再跳回、暂停和旧请求迟到回归。当前[已验导入](api/mihon-import.md)限所记格式与 0.21.3 样本，不推断新格式兼容。 |
| [Suwayomi-Server](https://github.com/Suwayomi/Suwayomi-Server#readme)、[恢复缓存修复 1dabd040](https://github.com/Suwayomi/Suwayomi-Server/commit/1dabd040641de99f4512f23db15498d337651a2d) | 作者明确区分服务端能力与各客户端实际支持。提供自动更新、下载、备份和 OPDS。该提交及测试保留未变化的封面，作品新建或封面网址变化时才失效相应缓存。 | 140/144/146 必须按两端入口验收，不能以服务端完成结项；为 081/083/129/158 加恢复后封面与完整媒体保全测试。借鉴边界，不把 Android 改成依赖远端服务器的客户端。 |
| [Readest](https://github.com/Readest/readest#readme) | 作者列出全文检索、批注、并行阅读、跨端同步、键盘/读屏、EPUB 媒体旁白和本地录音配对；另有独立的 Planned Features 表。 | 048/046/052/055 已有记录，不重立项；深化 155 注释往返及 154 PDF 定位。把计划、代码、实际体验分别记账，不因 README 声明就标兼容；不为了对齐其同步功能引入公共云账户。 |
| [Anx Reader](https://github.com/Anxcye/anx-reader#readme) | 作者列出 WebDAV 同步书籍/笔记/位置、笔记导出、阅读统计、TTS 和按需取书，OPDS 在所读表中仍列进行中。 | 081/082/094/092 属已有相关能力，重点看离线修改冲突、授权撤销和资料带走；165 补字段级合并，不把“有 WebDAV”重复计作新功能。上游进行中能力不当已交付参照。 |
| [Komga](https://github.com/gotson/komga#readme) | 作者列出嵌入元数据、阅读清单、文件/页面查重、OPDS、Kobo 与 KOReader Sync。 | 延续 074/075/084/088 的格式和设备边界；146 验收“哪一版覆盖哪一期”，不以重复页或标题猜整套齐全。多用户服务不是本项目方向，不恢复已退出的 085/089。 |
| [FanFicFare](https://github.com/JimmXinu/FanFicFare#readme) | 作者明确列出更新已下载 EPUB 时只取新章、正文插图/封面以及可选更新日志。 | 保留 068–071 的现有流程；166 区分源站正文修订、用户清洗批次和导出文件修订。为当前正在修改的导出链补目录、插图、脚注、更新和再次导入的组合验收，不再另建一套导出器。 |
| [restic 恢复源码 9a2accf](https://github.com/restic/restic/blob/9a2accfdde2fcfa9a831d560677868bf3761e7e4/cmd/restic/cmd_restore.go#L89) | 源码把 `dry-run`（不写数据、显示将做什么）和 `verify`（核验已恢复内容）分开，且拒绝同时启用。 | 158 分成只读差异预演与隔离恢复后读回两步；校验压缩包、预览包内条目不能替代这两步。不引入 restic 仓库格式作为手机必需依赖。 |

### 当前代码对研究结论的修正

- **048 与 081 不再列“待实现”。** [已读正文检索](api/read-text-search.md)已有曾显示范围、跳读与冲突记录；[私人阅读备份](api/private-reading-backups.md)已有逐条分歧、删除与跨版本接读记录。本次只核对源码和文档，未重跑这些测试。
- **140/144/146 先处理集成差距。** 140 主树有共享与 Web，Android 入口在独立工作树方向；144 主树有选择逻辑与备份，尚缺已核实的双端设置入口；146 分支记录不能当作主树完成。先整合既有工作，不重写已有能力。
- **142 是记账差距。** 双端代码和本表第七轮验收说明已有，入口表不能继续称其纯研究候选；最终版本回归仍保留。
- **154/158/164 是可确认的后续增量。** 151 原页渲染不等于 PDF 字符层检索；083 包内清单与事务不等于恢复前新旧差异；140 按话数备读不等于用户字节预算。建议顺序仍为 158 → 154 → 164，其中 164 等 140 双端集成。

### 本轮补入原编号的验收场景

| 原编号 | 补入的可执行样本 | 通过标准 |
|---|---|---|
| 042 / 121 / 140 | 慢图片正文读取时跳远页再返回；暂停后继续；旧请求最后才结束。 | 不被旧任务覆盖新状态；取消原因可见；已完成页不重取；暂停语义及真正停止读取的时刻分开测量。 |
| 078 | 当前 0.21.3 已验备份、损坏压缩包、未知格式及同源不同生产者版本。 | 预览无写入；支持字段明确；未知格式拒绝或明确列未识别内容，不返回“成功但零记录”；无新上游样本不宣称支持。 |
| 081 / 082 / 083 / 129 / 158 | 恢复同版旧进度、同名异版、改变封面、不改变封面，并在无网络下重开。 | 未变化缓存和唯一原件不丢；冲突由读者确认；未读集合与续读位置各自正确；成功提示之外核对内容摘要和实际可读。 |
| 070 / 071 / 120 / 166 | 同一本连载 A→B→C 修订，带同名章、插图、脚注、缺章与既有批注，再导出并重导入。 | 原始文件保全；修订来源可区分；不把用户排除章当下载失败；目录/图片/脚注与预览一致，歧义定位不默默覆盖。 |

本轮没有取到可用正文的来源：Venera 页面只返回导航；PDF.js 与 BookPlayer 固定文件页返回 GitHub 故障页。因此不把三者算作本轮成功复核，不补写其实现细节。154、170 的原计划及历史引用保留，实施前需再次读取对应上游或取得本地固定样本。

**边界：** 只借鉴已核实的操作和失败模式，不推断其他项目缺少功能。采用源码或新增运行依赖前，逐个核对固定提交的许可证、第三方代码与移动包成本；当前没有批准技术栈重写、公共账号服务、自动上传私人内容或扩大来源采集范围。

## 第九轮开发目标 · 2026 年 12 月 2 日

[增量检索](research/github-reader-round-9.md)去重后得到 614 个仓库（519 个此前未收录）。对照本地已有入口后增加以下 5 项，均为**待排期**。下表区分缺少的操作、已有功能缺的一步、以及局部优势，不以仓库数量衡量成熟度。[各端操作、固定提交与验收样本](research/reader-workflows-round-9.md)

| 分类 | 编号与目标 |
|---|---|
| 目前缺少该操作 | 167 按出版者分镜读漫画、切换书内对白语言（P2）；168 选存订阅音频分集并离线续听（P2） |
| 已有但操作或输出较弱 | 169 DAISY 2.02 原录音的层级导航（P2）；170 按停顿时长回听，不越过章首（P2，本轮建议先做） |
| 已有局部优势仍可深化 | 171 对没有分镜元数据的页，从本机推断起步校正画格，导出可交换副本（P3，依赖 167） |

OPDS OpenSearch 与分页沿用 084；逐页取图只补原编号的边界验收。没有加入 4.0.0 的 130 项既有验收范围。

## 第八轮开发目标 · 2026 年 12 月 2 日

对照个人书库开发分支 `fcf5a3c0` 与 GitHub 固定版本实现，追加 154–166，全部为**待排期**。不计入上文 130 项既有验收分母，也不代表 4.0.0 已实现或承诺发布。这里的“优势”只针对已核实的操作，不是整款产品排名。[逐项目标、上游源码、本地差距与验收](research/reader-workflows-round-8.md) · [GitHub 检索范围与逐仓索引](research/github-reader-round-8.md)

| 分类 | 编号与开发目标（P1 优先，P3 先做样机） |
|---|---|
| 目前缺少该操作 | 154 PDF 字符层搜索与回原页（P1）；155 批注可定位文件交换（P2）；156 EPUB 无障碍审计（P2）；157 章节导出为有声副本（P3） |
| 已有但操作或输出较弱 | 158 备份恢复差异预览与试恢复（P1）；159 RSS 按订阅补全文（P2）；160 书目批量改字段与撤销（P2）；161 生词原句导出 Anki（P2）；162 扫描跨页可逆拆读（P2）；163 既有录音自动对齐草案（P3） |
| 已有局部优势仍可深化 | 164 字节预算下的整话离线备读（P1，原未编号样机正式立项）；165 Markdown 摘录冲突逐字段合并（P2）；166 来源旧章多版本留存和选版恢复（P2） |

## 第七轮扩展清单 · 2026 年 12 月 1 日

新增 14 个可独立验收的研究候选，沿用编号 140–153。另为 007、008、025、035、044、081、083、086、120 补充操作情境。原 139 项的 4.0.0 验收进度仍按原表记录。新增候选各有本地代码依据、上游资料及双端验收设计，其中 153 家庭到书申请已退出，保留 13 项。140 正在实现按作品备好后两话。141 已在 Web 和 Android 验证原址修订、重复复查、失败时保留旧正文和原句书签回读。142 已在 Web 和 Android 核对清洗、成品导出与原文恢复。[第七轮研究全文](research/reader-workflows-round-7.md) · [171 个 GitHub 命中仓库](research/github-reader-round-7.md)

| 工作范围 | 新增候选 |
|---|---|
| 追更、离线、内容质量 | [140 提前备好整话](research/reader-workflows-round-7.md#r140) · [141 原址旧章修订](research/reader-workflows-round-7.md#r141) · [142 跨章推广页脚](research/reader-workflows-round-7.md#r142) · [143 翻章前提示跳号](research/reader-workflows-round-7.md#r143) · [144 单书译组偏好](research/reader-workflows-round-7.md#r144) · [145 书架坏档定位和替换](research/reader-workflows-round-7.md#r145) |
| 书目与导出 | [146 合订本收录范围](research/reader-workflows-round-7.md#r146) · [147 沿下一章生成目录](research/reader-workflows-round-7.md#r147) · [148 多作品合订 EPUB](research/reader-workflows-round-7.md#r148)（[双端已验](../android/verification/148-novel-anthology/README.md)） · [149 图书馆扫描册](research/reader-workflows-round-7.md#r149) |
| 阅读辅助与家庭书库 | [150 读屏时报告当前位置](research/reader-workflows-round-7.md#r150) · [151 PDF 按栏阅读](research/reader-workflows-round-7.md#r151) · [152 原句生词复习](research/reader-workflows-round-7.md#r152) · [153 家庭到书申请（已退出）](research/reader-workflows-round-7.md#r153) |

## 从实际使用出发

- **手机上有几十部收藏。** 此前 iQOO 走查记录了 59 部收藏、54 部有未读、64 条下载任务。本次通过 USB 重核已安装包的版本名为 3.0.0。对于这样的书库，启动后最有用的入口是“今天哪些书出了新章，哪些检查失败，点开从哪里读”。单个封面的未读数无法回答全部问题。[真机走查与候选版验证](iteration-backlog.md) · [Komikku 的更新与失败视图](https://github.com/komikku-app/komikku#readme)
- **跨设备接读需要两种记录。** 当前章节和页码记录“此刻读到哪里”，已读章节集合记录“曾经读过哪些”。用户回读第 12 话，另一设备离线读过第 30 话，合并时应保留两端已读集合，并给出清晰的续读位置。现有章身份和跳读计数是实现这一步的基础。[架构与数据边界](architecture.md) · [Readest 跨端同步](https://github.com/readest/readest#readme)
- **广告清洗与准确分章需要分别验收。** 前者关注误删、漏删和能否复原，后者关注输出是否有明确目录和每章边界。结构化 EPUB 能直接表达章、卷和插图；TXT 仍需覆盖用户常用的导入方式。本轮按用户要求跳过 QQ 阅读实测。[当前导出](../engine/reader_export.py) · [wenku8-downloader 的插图与封装校验](https://github.com/Messiahhh/wenku8-downloader#readme) · [calibre 的校对与检查点](https://manual.calibre-ebook.com/edit.html#checkpoints)
- **书库也可以服务用户自己已有的书。** 把现成 CBZ 或 EPUB 拖进书架，即可断网阅读、设书签，并与在线作品共存。这个入口同时改善第一次使用、换机和旧书整理，并给网络来源故障时留下稳定的阅读路径。[Aidoku 的本地 CBZ](https://github.com/Aidoku/Aidoku#readme) · [Readest 的文件与阅读能力](https://github.com/readest/readest#readme)

## 调研与计数口径

使用中文、英文、日文关键词交叉检索漫画阅读器、书源应用、轻小说下载器、电子书工具和家庭书库，沿上游、分支及官方手册扩展样本。每项至少有一处作者仓库、产品手册或厂商页面作为正面证据，并按领域列出本仓库实现入口。对各端同时核对配置、界面和共享接口，历史设计稿和迭代待办不视为已经交付。

表中按可独立验收的用户任务计数。同一能力被多个项目支持只计一次。同一导出任务的多个文件后缀合并统计；“使用外部书目”和“开放自己的书目”涉及不同角色，分别统计。分支单独列名用来定位功能出处，不作市场占有率或功能普及率样本。网页手册、商业订阅和主线实验功能均可供参考，相应条件随条目标明。搜索结果受语言、索引和公开资料影响，本表是可追溯的公开样本盘点，范围限于与本项目相关的阅读、采集和书库任务。

| 领域 | 缺少入口 | 可深化 | 单端缺口 | 合计 |
|---|---:|---:|---:|---:|
| 发现与书源 | 6 | 4 | 0 | 10 |
| 书架、追更与迁移 | 9 | 8 | 0 | 17 |
| 漫画阅读与图像 | 10 | 6 | 1 | 17 |
| 小说阅读、无障碍与学习 | 15 | 2 | 0 | 17 |
| 导入、清洗、下载与输出 | 11 | 8 | 0 | 19 |
| 多设备、服务与阅读生活 | 14 | 4 | 0 | 18 |
| 交互与个性化 | 6 | 6 | 0 | 12 |
| **总计** | 71 | 38 | 1 | 110 |

“缺少入口”指在核查路径中没有找到可完成该任务的产品操作。“可深化”指已能完成同类目标，具体差距在每行写明。“单端缺口”用于一端已有同一能力的明确情形。三种分类反映功能范围。手感、耗电、速度和识别准确率需要同设备对照才能判断优劣。

## 建议先验收的八个场景

| 顺序 | 交付给用户的改变 | 验收方式 |
|---|---|---|
| 1 | 从一个收件箱处理新章和检查失败 | 混入正篇、番外、重复旧章和超时源。连续刷新两次，验证新章不重复、超时可单独重试、点击进入正确章节。断网时仍能读已缓存内容。 |
| 2 | 下载和去重都能解释到具体页面 | 同一本中放入同名不同 ID 的章、缺页的章以及只共用一张扉页的两章。分别显示为什么补、补哪一页、为什么疑似重复；共用扉页不触发整章删除。 |
| 3 | 一本书可以导出为准确分章、带图的 EPUB | 准备含合卷、小数章号、番外、独立推书章和正文中提及书名的测试书。核对目录与正文一一对应、插图断网能开、清洗前后可对照，再用 EPUBCheck 和独立阅读器复核。 |
| 4 | 自己的 EPUB、TXT、CBZ 能与下载书共存 | 从文件选择器导入，覆盖非 UTF-8 TXT、同名不同书、旧版 EPUB、损坏压缩包、重复导入和离线重启。验证目录、进度与文件归属。 |
| 5 | 书签、正文搜索和多端续读共享稳定位置 | 给第 12 章一段文本和漫画某一页设书签，源插入新卷后仍能回到原处。A 设备回读、B 设备离线读新章后，核对位置、未读数与冲突说明。 |
| 6 | 在小手机、横屏平板上更容易读清楚 | 小屏试局部放大与逐格；平板试双页、右开本、横跨两页插画和奇数末页。在拖动、缩放或翻页时检查小中央唤栏区是否误触。 |
| 7 | 书架把“想读”“正在追”“长期积压”分开 | 同一部作品加入两个自建架；条件书架随阅读状态变化；移出收藏夹再撤销；本地文件、进度、其他夹中的归属均按选择处理。 |
| 8 | 弱视、通勤或双手不方便时也能读 | 小说切换语音和睡眠定时后恢复到原段落；Web 纯键盘完成查找、跳段和加书签。真机额外检查大字号和屏幕阅读器焦点次序。 |

前五项的共同基础是稳定的作品与章节身份、可核验的本地文件清单，以及独立保存的阅读位置与已读集合。图像增强、社交、AI 和自托管账号各有不同成本，适合在独立原型中验证使用频率。现有迭代项的落地和测量状态见[阶段清单](iteration-backlog.md)。

## 功能明细

### 发现与书源

本地核查入口包括[书源管理](../engine/source_mgr.py)、[搜索与分组](../engine/search_service.py)、[Web 书源](../templates/sources.html)、[漫画源注册](../server/state.py)、[Android 分类](../android/app/src/main/java/com/webnovel/mobile/ExploreScreens.kt)。

| 编号 | 起点 | 用户能做什么 | 当前差距与适用条件 | 参考实现 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 001 | 缺少入口 | 保存并复用搜索 | 能搜书、筛分类；下次还需重选主题、地区和排序。竞品支持保存一组查询条件。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme)、[Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [双端可保存、重开和移除搜索与分类](4.0.0-development.md#保存搜索与分类条件) |
| 002 | 缺少入口 | 跨源发现订阅流 | 现有跨源搜索要先输入关键词；多个源的新作、保存的搜索可汇成持续更新的一页。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [双端订阅、排序、失败重试与按版本打开已验](4.0.0-development.md#跨源发现订阅) |
| 003 | 缺少入口 | 从当前作品找相似作品 | 详情已有作者与标签；可补站内相关推荐或第三方相似作品入口。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme)、[TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme) | [双端本地作品跳转已验，来源推荐保留独立入口](4.0.0-development.md#从详情打开相似作品) |
| 004 | 可深化 | 按个人习惯组织来源 | 已有按名称、网址、原始分组过滤及启停；可自建“常用日漫”等来源组。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme) | [双端分组搜索、成员管理、备份恢复已验](4.0.0-development.md#个人来源分组) |
| 005 | 可深化 | 手机上增装漫画源 | 小说支持导入规则，漫画适配器随引擎注册；阅读器可提供独立漫画源扩展的安装、升级、停用。 | [Venera](https://github.com/venera-app/venera#readme)、[Suwayomi-Server](https://github.com/Suwayomi/Suwayomi-Server#readme)、[Mangayomi](https://github.com/kodjodevf/mangayomi#readme) | [单幅画册安装、升级、停用及断网回读已验](4.0.0-development.md#安装声明式漫画源) |
| 006 | 可深化 | 在书源编辑时即时诊断 | 现有导入校验和分阶段自检可判断可用性；源作者还需要边修改边诊断、立即试跑并查看结果。 | [Lightnovel Crawler](https://github.com/lncrawl/lightnovel-crawler#readme) | [双端规则试跑、保存与冲突核对已验证](4.0.0-development.md#在书源编辑器中试跑和保存规则) |
| 007 | 缺少入口 | 订阅 RSS 内容 | 书源搜索和探索之外，可添加自定义信息源，不依赖作品先进入收藏。 | [KOReader](https://github.com/koreader/koreader#readme)、[阅读（Kilge 分支）](https://github.com/Kilge/legado#readme) | [双端已验证添加、未读、刷新与离线重读](4.0.0-development.md#自定义-rss-与-atom-订阅) |
| 008 | 缺少入口 | 从浏览器收藏当前文章或连载 | 可在浏览器直接把正在看的网页收进阅读库或制作为离线书。 | [WebToEpub](https://github.com/dteviot/WebToEpub#readme)、[BookFusion](https://www.bookfusion.com/features)、[专项文档](https://www.bookfusion.com/reading/articles) | [双端选段、版本与离线重开已验证](4.0.0-development.md#从浏览器收藏网页或选段) |
| 009 | 缺少入口 | 登录来源后进行作品互动 | 支持的站点可在阅读器内查看、发表站点评价或评论，动作需要源能力与用户授权。 | [Venera](https://github.com/venera-app/venera#readme) | 已退出 · 个人书库范围 |
| 010 | 可深化 | 书源仓库订阅与选择性安装 | 双端可订阅 JSON 仓库、按状态筛选、试读样章，选择单项安装或撤回更新。 | [Shosetsu](https://shosetsu.app/help/guides/getting-started.html)、[Suwayomi-Server](https://github.com/Suwayomi/Suwayomi-Server#readme) | [声明式小说源已验证，外部漫画运行时见 005](4.0.0-development.md#书源仓库和单源回退) |

### 书架、追更与迁移

本地核查入口包括[收藏与进度](../server/manga_api.py)、[目录差异](../engine/manga/catalog_diff.py)、[Web 更新预览](../static/js/manga_update_preview.js)、[Android 详情](../android/app/src/main/java/com/webnovel/mobile/MangaScreens.kt)、[Web 书架](../templates/library.html)。

| 编号 | 起点 | 用户能做什么 | 当前差距与适用条件 | 参考实现 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 011 | 缺少入口 | 自建书架和收藏分组 | 现有最近、已缓存、收藏等固定入口；用户还需要建立自己的多个分类。 | [Mihon](https://mihon.app/docs/guides/source-migration)、[Suwayomi-Server](https://github.com/Suwayomi/Suwayomi-Server#readme)、[Calibre-Web](https://github.com/janeczku/calibre-web#readme) | [已有多分组验收](4.0.0-development.md#自建书架与稍后读) |
| 012 | 缺少入口 | 由条件自动维护的书架 | 按标签、作者、阅读状态等规则保存动态集合，进出书自动归类。 | [BookLore](https://github.com/booklore-app/booklore#readme)、[TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme) | [双端已验，保存、修订与自动进出分组](4.0.0-development.md#按条件找书并保存智能分组) |
| 013 | 缺少入口 | 隐藏指定书架 | 可将某些收藏分类隐藏在普通浏览之外；与单机存储解决的需求不同。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [双端已验收，隐藏与恢复](4.0.0-development.md#隐藏分组手动排列与随机选书) |
| 014 | 缺少入口 | 手动排列作品 | 现有列表有预设排序；可用拖动方式固定自己的阅读顺序。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme) | [双端已验收，拖动及跨页排列](4.0.0-development.md#隐藏分组手动排列与随机选书) |
| 015 | 缺少入口 | 跨系列阅读清单 | 把多部作品的卷册排成一个具体阅读次序，并可导入 ComicRack 清单。 | [Komga](https://github.com/gotson/komga#readme)、[专项文档](https://komga.org/docs/guides/readlists/) | [双端清单与跨系列续读已验证](4.0.0-development.md#跨系列漫画阅读清单) |
| 016 | 可深化 | 书库高级检索 | 现有书名、作者、目录查找可继续使用；可补精确短语、排除词等组合查询。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme)、[Kavita](https://github.com/Kareadita/Kavita#readme) | [双端已验，精确短语、排除词与字段组合](4.0.0-development.md#按条件找书并保存智能分组) |
| 017 | 可深化 | 搜索结果批量收藏 | 现有逐书收藏、下载自动收藏；可直接多选搜索结果加入指定书架。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [双端已验，选版本及重复提交](4.0.0-development.md#从搜索结果批量收藏) |
| 018 | 可深化 | 集中查看收藏更新及失败项 | 已有按已读集合计算的未读数和单书预览；可把不同作品的新章按作品聚合，失败项可集中处理。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [已有收件箱与失败重试验收](4.0.0-development.md#从书架直接处理追更) |
| 019 | 可深化 | 对指定收藏自动下载新章 | 已支持启动检查和选择下载；还可按用户选择的收藏自动下载新增章节。 | [Free Manga Downloader 2](https://github.com/dazedcat19/FMD2#readme) | [双端逐本开启、连续新增与离线读回已验](4.0.0-development.md#自动下载收藏漫画的新章) |
| 020 | 缺少入口 | 追更时发出作品通知 | 下载进程状态与作品更新是不同事件；新章到达时可从带封面的通知直达作品。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [共享事件契约](api/favorite-notifications.md)；[Web 收藏检查与 Chrome 通知读回](../tests/test_favorite_notifications_web.py)，API 35 上实点 Chrome 系统通知直达原章 |
| 021 | 可深化 | 作品换源时带走阅读记录 | 由读者选择原作和目标版本，漫画逐话核对已读与续读位置，小说按章节地址接读。首次下载只取得同名另一话时保留原位置。 | [Mihon](https://mihon.app/docs/guides/source-migration)、[TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme) | [Chrome 小说换源后首次下载续读](../tests/test_novel_source_position.py) · [漫画逐话核对并迁入已读](../tests/test_manga_source_migration_web.py) · [API 35 首次下载与本地回读](../android/verification/021-source-migration/README.md) |
| 022 | 可深化 | 合并不同来源的漫画目录 | 现有卷话排序、同源身份归并已有实现；同作品多源的独占章节仍缺统一目录和冲突选择。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme)、[Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [Web 详情已验证关联版本、独占章与同名章选源、过期刷新、按章 ID 打开与返回](../tests/test_manga_merged_catalog_web.py) |
| 023 | 缺少入口 | 与第三方追番服务同步 | 把阅读进度与 AniList、MAL 等外部账户关联，按服务能力回写或接收进度。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme)、[Mangayomi](https://github.com/kodjodevf/mangayomi#readme)、[Suwayomi-Server](https://github.com/Suwayomi/Suwayomi-Server#readme)、[专项文档](https://mihon.app/docs/guides/tracking) | 已退出 · 个人书库范围 |
| 024 | 可深化 | 人工编辑漫画资料和封面 | 小说元数据已有修正预览；漫画还能允许用户改简介、封面、个人显示名。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme)、[Komga](https://github.com/gotson/komga#readme) | [双端已验，改名、更换封面与恢复](4.0.0-development.md#为漫画改名和更换封面) |
| 025 | 可深化 | 定时并按条件检查追更 | 已有启动检查；可设置时间、追哪些收藏夹、是否略过积压未读的书，控制流量与时间。 | [VeneraX](https://github.com/Kyosee/VeneraX#readme)、[TachiyomiJ2K](https://github.com/Jays2Kings/tachiyomiJ2K#readme)、[专项文档](https://mihon.app/docs/faq/updates/smart) | [Web、Android 已验](api/favorite-check-schedule.md) |
| 026 | 缺少入口 | 独立的稍后阅读队列 | 发现有兴趣的作品时先放入候读，避免“想看看”与“持续追更”混成一个收藏状态。 | [VeneraX](https://github.com/Kyosee/VeneraX#readme) | [已有稍后读验收](4.0.0-development.md#自建书架与稍后读) |
| 027 | 缺少入口 | 从指定范围随机选书 | 在选定收藏夹中随机抽一本，帮助从积压书单中决定今天读什么。 | [VeneraX](https://github.com/Kyosee/VeneraX#readme) | [双端已验收，按分组和筛选范围抽选](4.0.0-development.md#隐藏分组手动排列与随机选书) |

### 漫画阅读与图像

本地核查入口包括[Web 漫画阅读](../templates/manga_reader.html)、[原生漫画阅读](../android/app/src/main/java/com/webnovel/mobile/MangaScreens.kt)、[原生设置](../android/app/src/main/java/com/webnovel/mobile/ReaderPrefs.kt)、[手势](../android/app/src/main/java/com/webnovel/mobile/ReaderTapGestures.kt)。

| 编号 | 起点 | 用户能做什么 | 当前差距与适用条件 | 参考实现 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 028 | 单端缺口 | Android 漫画双页并读 | Web 已经支持双页；平板和横屏手机还需要原生对页显示。阅读顺序和奇数末页应有验收。 | [OpenComic](https://github.com/ollm/OpenComic#readme) | [已测宽屏双页与方向](4.0.0-development.md#本地漫画与双页阅读验收) |
| 029 | 缺少入口 | 漫画逐格导读 | 手机自动定位并依次放大画格；比整页缩放更适合密集分镜。Panels 此功能属于 Premium。 | [Panels](https://guides.panels.app/read-content/panels-view)、[OpenComic](https://github.com/ollm/OpenComic#readme) | [实图识别与方向](api/guided-panels.md) · [Chrome 逐格、回退及原页进度](../tests/test_manga_guided_web.py) · [Android 断网手机与宽屏](../android/verification/029-guided-panels/README.md) |
| 030 | 双端已验 | 对白气泡导航及朗读 | 可按气泡跳转、提取文字并听读。Seeneva 的文字识别有语言与画风限制。 | [Seeneva](https://github.com/seeneva/seeneva-reader-android#readme) | [原页气泡导航、双端本机有序朗读和阅读进度读回](api/manga-dialogue.md#实图与回归) |
| 031 | 缺少入口 | 漫画画内翻译 | 可让识别后的译文显示在原图位置。VeneraX 将这项能力标作实验功能。 | [VeneraX](https://github.com/Kyosee/VeneraX#readme) | 待核验 |
| 032 | 可深化 | 移动放大镜阅读小字 | 已有双指整页缩放；可单独放大局部并保留整页构图。 | [OpenComic](https://github.com/ollm/OpenComic#readme)、[NeeView](https://github.com/neelabo/NeeView#readme) | [双端已验收，按住图幅放大局部](4.0.0-development.md#漫画局部放大镜) |
| 033 | 缺少入口 | 识别条漫后切换阅读模式 | 已有横向和纵向阅读；可根据作品自动选择条漫排版。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme) | [双端自动识别、手动覆盖及双页落点已验](4.0.0-development.md#漫画单手操作和自动条漫排版) |
| 034 | 可深化 | 双页原稿与跨页插画处理 | Web 能两页同屏；制作电子书时还可识别跨页图并保留正确拼接关系。 | [Kindle Comic Converter](https://github.com/ciromattia/kcc#readme) | [整图跨页识别](4.0.0-development.md#识别扫描跨页并导出标记版)、[CBZ 相邻半页拼接、拆开和标记版导出已验](4.0.0-development.md#读者指定两张半页拼接) |
| 035 | 可深化 | 用户自定义翻页热区与快捷键 | 已有固定的小中央唤栏区和预设翻页方式；用户可另设操作区与按键。默认仍须避免误触。 | [OpenComic](https://github.com/ollm/OpenComic#readme) | [双端已验收自定义热区、仅滑动及按键冲突](4.0.0-development.md#自定义漫画翻页热区与快捷键) |
| 036 | 缺少入口 | 手柄操作阅读器 | 用方向键或摇杆翻页、返回，方便支架和平板阅读。 | [OpenComic](https://github.com/ollm/OpenComic#readme) | [双端阅读与返回已验，使用模拟手柄输入](4.0.0-development.md#用手柄读漫画和小说) |
| 037 | 缺少入口 | 自动卷动或放映 | 读者可启停自动滚动或按间隔翻页，适合免手持阅读。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme)、[NeeView](https://github.com/neelabo/NeeView#readme) | [双端已验收，连续滚动与定时翻页](4.0.0-development.md#漫画免手持阅读) |
| 038 | 可深化 | 精细图像显示设置 | 已有夜间、亮度等设置；漫画可补对比度、反相、饱和度，提升低对比扫描件可读性。 | [OpenComic](https://github.com/ollm/OpenComic#readme) | [双端已验收，调节、恢复与放大镜取色](4.0.0-development.md#调整漫画图像显示) |
| 039 | 缺少入口 | 按漫画页面颜色适配背景 | 翻页时可依据图像边缘或页面颜色调整留白背景。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme) | [双端翻页、换章、固定色恢复与像素验收](4.0.0-development.md#根据漫画页面调整留白) |
| 040 | 缺少入口 | 低清扫描页增强 | 提供去网纹、超分或去压缩瑕疵，可按页比较效果。 | [OpenComic](https://github.com/ollm/OpenComic#readme) | [Web 与 Android 去网纹、逐页对比及恢复已验](api/manga-scan-enhancement.md) |
| 041 | 缺少入口 | 黑白漫画着色 | 允许选择对黑白页着色显示，保留原图供切换。 | [OpenComic](https://github.com/ollm/OpenComic#readme) | [Web 三种色阶、私人阅读、还原及原件完整性](../tests/test_manga_image_settings_web.py) · [Android API 24/35 已验普通与离线阅读、透明像素及逐作品恢复](../android/verification/041-manga-pigment/device-run.txt) |
| 042 | 可深化 | 可调的预读页数 | 已有可见页优先、缓存上限和后台预取；增加用户可控的预读深度。 | [TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme) | [双端已核对可见原图与实际请求数](4.0.0-development.md#按页数控制漫画预读) |
| 043 | 可深化 | 日漫从右向左翻页 | Web 有左右点击区域，Android 能横翻；还可按右开本设置手势方向、起始页与对页的排列。 | [Yomikiru](https://github.com/mienaiyami/yomikiru#readme) | [已测按书调整方向](4.0.0-development.md#本地漫画与双页阅读验收) |
| 044 | 缺少入口 | 墨水屏阅读时主动全刷 | 按设备提供清残影的全屏刷新。清除残影发生在阅读时。VeneraX 标为实验性。 | [VeneraX](https://github.com/Kyosee/VeneraX#readme) | 待核验 |

### 小说阅读、无障碍与学习

本地核查入口包括[Web 小说阅读](../templates/reader.html)、[原生小说阅读](../android/app/src/main/java/com/webnovel/mobile/ReaderScreens.kt)、[阅读偏好](../android/app/src/main/java/com/webnovel/mobile/ReaderPrefs.kt)、[小说索引和接口](../server/novel_api.py)。

| 编号 | 起点 | 用户能做什么 | 当前差距与适用条件 | 参考实现 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 045 | 缺少入口 | 多个位置书签 | 当前能续读一个位置；可保存多个漫画页或小说段落并主动跳回。 | [Readest](https://github.com/Readest/readest#readme)、[Yomikiru](https://github.com/mienaiyami/yomikiru#readme)、[OpenComic](https://github.com/ollm/OpenComic#readme) | [已测小说段落和漫画页书签](4.0.0-development.md#收藏漫画中的一页) |
| 046 | 缺少入口 | 带批注的划线 | 保存具体文本选区、颜色和个人想法，按书或章节查回。 | [Readest](https://github.com/Readest/readest#readme)、[Anx Reader](https://github.com/Anxcye/anx-reader#readme)、[Foliate](https://github.com/johnfactotum/foliate#readme) | [Android 与 Web 实测跨段划线、改版回定位及并发编辑](4.0.0-development.md#划线批注与回原文) |
| 047 | 缺少入口 | 导出笔记与摘录卡片 | 可集中导出 Markdown 等格式，或生成适合分享的图卡。 | [Anx Reader](https://github.com/Anxcye/anx-reader#readme)、[BookFusion](https://www.bookfusion.com/features) | [双端已验证 Markdown、分页图卡与个人想法选择](4.0.0-development.md#导出笔记与摘录图卡) |
| 048 | 可深化 | 搜正文并定位命中段落 | 已有目录标题查找；还可检索一本书或当前书架的正文，直接打开上下文。 | [Readest](https://github.com/Readest/readest#readme)、[Reader 自部署版](https://github.com/hectorqin/reader#readme) | [Web 与 Android 已验跨书查找已读原句、跳读边界、版本核对与原段高亮](api/read-text-search.md) |
| 049 | 可深化 | 高级小说排版 | 已有字号、行距、主题；可增加段距、页边距、字重及对齐。 | [Anx Reader](https://github.com/Anxcye/anx-reader#readme)、[KOReader](https://github.com/koreader/koreader#readme) | Web 和 Android 已支持四项设置。[验收](4.0.0-development.md#小说正文排版) |
| 050 | 缺少入口 | 阅读标尺与逐段聚焦 | 可突出当前一行或一段，弱化周围文字。 | [Readest](https://github.com/Readest/readest#readme) | [双端已验收，含 Android 磁盘阅读入口](4.0.0-development.md#小说行标尺与段落聚焦) |
| 051 | 缺少入口 | 小说语音朗读与睡眠定时 | 可选择声音、语速，定时停读，方便睡前或通勤继续听。 | [Anx Reader](https://github.com/Anxcye/anx-reader#readme)、[Foliate](https://github.com/johnfactotum/foliate#readme)、[LNReader](https://github.com/LNReader/lnreader/releases) | [双端已验证本机朗读、恢复与定时停止](4.0.0-development.md#听读小说和定时停止) |
| 052 | 缺少入口 | 有声旁白与文本同步 | 配对有声文件或 EPUB 媒体叠加层，播放时高亮对应文字。 | [Readest](https://github.com/Readest/readest#readme) | [出版 EPUB 旁白](api/epub-narration.md)；[普通小说手动 / WebVTT 配对音轨，Chrome 和 Android 模拟器已实测](api/novel-audio-pair.md) |
| 053 | 缺少入口 | 阅读中查词与离线词典 | 长按词语查释义，可加载本地词典包，断网也能使用。 | [KOReader](https://github.com/koreader/koreader#readme)、[Readest](https://github.com/Readest/readest#readme) | [Chrome 长按选词、离线查词与中断恢复](../tests/test_offline_dictionary_web.py) · [Android 导入 StarDict 后从本地正文查词](../android/app/src/androidTest/java/com/webnovel/mobile/ReaderDictionaryDeviceTest.kt)，已在手机与平板宽度模拟器验证 |
| 054 | 缺少入口 | 原文与译文对照 | 支持书籍级翻译并并列显示原文。 | [Anx Reader](https://github.com/Anxcye/anx-reader#readme) | 待核验 |
| 055 | 缺少入口 | 两本书或两个版本对读 | 用户自己指定两个文档并排查看，例如连载版和修订版。 | [Readest](https://github.com/Readest/readest#readme) | [Web 与 Android 已验同名版本对读、独立段落、宽窄屏与冲突恢复](api/parallel-reading.md) |
| 056 | 缺少入口 | 小说繁简显示转换 | 在阅读时切换文本字形，适合混用两种字形的来源。 | [Anx Reader](https://github.com/Anxcye/anx-reader#readme) | [双端字形切换、正文查找与原文定位已验](4.0.0-development.md#小说阅读字形与原文定位) |
| 057 | 缺少入口 | 保留出版社排版和可返回的脚注 | 现有正文以纯文本为主；富文本书可保留原样式、脚注和正文锚点。 | [Reader 自部署版](https://github.com/hectorqin/reader#readme)、[Readest](https://github.com/Readest/readest#readme) | [Web 与 Android 已测出版版式、隐藏脚注与精确返回](api/publication-reading.md) |
| 058 | 缺少入口 | 东亚竖排电子书 | 制作日文连载 EPUB 时采用竖排，并保留数字的纵中横排版。 | [nepub](https://github.com/ttk1/nepub#readme) | Web、Android 导出已测。Foliate 实际翻章并验证日文竖排和短数字纵中横。[验收](4.0.0-development.md#东亚竖排-epub) |
| 059 | 缺少入口 | 无剧透前情回顾 | 长篇断读后，只用当前进度以内内容生成回顾。跳读场景还需以用户实际读过的章节限定输入。 | [Reader 自部署版](https://github.com/hectorqin/reader#readme) | [双端跳读、回读与离线范围已验证](4.0.0-development.md#小说续读前的前情回顾) |
| 060 | 缺少入口 | 读书思维导图 | 从书中内容生成结构图，作为学习或长篇梳理视图。 | [Anx Reader](https://github.com/Anxcye/anx-reader#readme) | [已验原文关联与精确返回](api/reading-mind-map.md) · [Web 宽窄屏](../tests/test_novel_mind_map_web.py) · [Android 手机及平板](../android/verification/060-novel-mind-map/device-run.txt) |
| 061 | 缺少入口 | 给摘录加标签并按主题整理 | 一条笔记可与其他书的摘录共享主题，读者能按问题重组材料。 | [Readwise Reader](https://docs.readwise.io/reader/docs/faqs/highlights-tags-notes) | [双端已验收跨书标签与返回原段](4.0.0-development.md#按主题整理多本书的摘录) |

### 导入、清洗、下载与输出

本地核查入口包括[阅读版导出](../engine/reader_export.py)、[净化规则](../engine/cleaner.py)、[恢复条件](../engine/text_recovery.py)、[漫画下载](../engine/manga/downloader.py)、[Android 对外入口](../android/app/src/main/AndroidManifest.xml)、[本地离线库](../android/app/src/main/java/com/webnovel/mobile/OfflineStore.kt)。

| 编号 | 起点 | 用户能做什么 | 当前差距与适用条件 | 参考实现 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 062 | 缺少入口 | 外部电子书入库 | 从本地文件导入 EPUB、TXT 等书，解析其目录后纳入收藏和续读。当前本地小说入口面向引擎缓存。 | [阅读（Kilge 分支）](https://github.com/Kilge/legado#readme)、[Anx Reader](https://github.com/Anxcye/anx-reader#readme)、[Readest](https://github.com/Readest/readest#readme) | 已测 TXT、EPUB；仍需按原项复核格式范围 |
| 063 | 缺少入口 | 外部漫画压缩包直接阅读 | 可将现成 CBZ、CBR 等文件作为书打开，保留分页并记忆进度。现有漫画 ZIP 用于向外导出。 | [Aidoku](https://github.com/Aidoku/Aidoku#readme)、[OpenComic](https://github.com/ollm/OpenComic#readme) | CBZ 与单卷 CBR 已验（Chrome、Android 15）[范围与证据](api/local-cbr.md) |
| 064 | 缺少入口 | 把已有文件夹接入书库 | 指定已有媒体目录，程序持续索引新增文件或让用户审核后入库，免逐本导入。 | [BookLore](https://github.com/booklore-app/booklore#readme) | [Android API 35 已验系统目录授权、五种格式逐项入库、增改重扫、撤权与冷启动读回](../android/app/src/androidTest/java/com/webnovel/mobile/MediaFoldersDeviceTest.kt)（2b6d807c） |
| 065 | 缺少入口 | 从局域网或对象存储按需读 | 用 SMB、WebDAV、S3 等直接浏览远端私有文件，打开时取当前书或页面。 | [OpenComic](https://github.com/ollm/OpenComic#readme) | [WebDAV 双端选书、离线续读已验](api/private-dav.md)，SMB、S3 与逐页取流待实现 |
| 066 | 可深化 | 可导入的正文替换规则 | 同源作品可复用有序的正文规则，本地书可单独配置。 | [阅读（Kilge 分支）](https://github.com/Kilge/legado#readme) | [双端验证规则导入导出、逐章核对与原文恢复](4.0.0-development.md#按书源处理正文广告) |
| 067 | 缺少入口 | 给不同 TXT 指定分章规则 | 导入用户自己的纯文本后，能调整标题匹配规则重新生成目录。中文数字、番外和卷名是关键用例。 | [阅读（Kilge 分支）](https://github.com/Kilge/legado#readme)、[Reader 自部署版](https://github.com/hectorqin/reader#readme) | [双端已验收，按原文行号预览并应用](4.0.0-development.md#按原文行号重新划分本地-txt) |
| 068 | 可深化 | 导出带结构目录的小说 EPUB | 已有普通及阅读版 TXT；EPUB 可给每章独立文档与导航，降低第三方猜测标题的依赖。 | [wenku8-downloader](https://github.com/Messiahhh/wenku8-downloader#readme)、[FanFicFare](https://github.com/JimmXinu/FanFicFare#readme)、[LNReader](https://github.com/LNReader/lnreader/releases) | [已有 EPUBCheck 及第三方阅读验证](4.0.0-development.md) |
| 069 | 缺少入口 | 导出含完整插图的轻小说 | 把封面、章节插图一起离线打包，并校验引用、解码和文件清单。 | [wenku8-downloader](https://github.com/Messiahhh/wenku8-downloader#readme)、[FanFicFare](https://github.com/JimmXinu/FanFicFare#readme) | [本地 EPUB 封面、插图与清单已验收](4.0.0-development.md#图文小说导出的封面与插图)；[在线小说正文采图、按章补采、双端断网回读和 EPUB 成品已验收](../android/verification/069-online-illustrations/README.md) |
| 070 | 缺少入口 | 就地更新已经导出的电子书 | 在现有 EPUB 补入新增或修订章节；源内下载的断点续传解决的是另一个环节。 | [nepub](https://github.com/ttk1/nepub#readme)、[FanFicFare](https://github.com/JimmXinu/FanFicFare#readme) | [Chrome 可写文件、Android 应用管理的 EPUB 已验证；其他提供方可另存](4.0.0-development.md#更新手头的-epub) |
| 071 | 缺少入口 | 在导出书中保留修订记录 | 打开交付给外部阅读器的 EPUB 也能查到历次更新。 | [FanFicFare](https://github.com/JimmXinu/FanFicFare#readme) | [双端已核对成品目录中的修订记录](4.0.0-development.md#更新手头的-epub) |
| 072 | 可深化 | 按卷、按目标格式组合导出 | 现有导出以 TXT、漫画 ZIP 为主；一本书可同时生成多个输出、分别按卷交付。部分格式依赖 calibre。 | [Lightnovel Crawler](https://github.com/lncrawl/lightnovel-crawler#readme)、[Free Manga Downloader 2](https://github.com/dazedcat19/FMD2#readme) | [漫画 Web 已按卷导出 CBZ 和 EPUB](../tests/test_manga_volume_export.py)，[小说 Web 已按卷导出 TXT 和 EPUB](../tests/test_novel_volume_export.py)，均经 Chrome 成品读回。[Android 详情原生选卷、选格式并通过 SAF 保存](../android/app/src/androidTest/java/com/webnovel/mobile/VolumeExportDeviceTest.kt)。API 35 模拟器在 320dp、200% 字号读回两卷四件组合包，核对重名章、缺正文、缺页与预览过期 |
| 073 | 缺少入口 | 墨水屏专用漫画输出 | 按设备分辨率、彩色墨水屏特性和目标格式转换，改善缩放与网纹。 | [Kindle Comic Converter](https://github.com/ciromattia/kcc#readme) | [双端导出并用独立阅读器核对](4.0.0-development.md#为墨水屏导出漫画) |
| 074 | 缺少入口 | 写入可交换的漫画元数据 | 把作者、卷册、系列资料写入漫画文件，让其他书库能读取。 | [ComicTagger](https://github.com/comictagger/comictagger#readme)、[Komga](https://github.com/gotson/komga#readme) | [双端导出整册、单卷与单话，已用独立解析器校验](4.0.0-development.md#导出带书目信息的漫画) |
| 075 | 可深化 | 识别内容相同的文件及重复内页 | 现有身份匹配与完整性检查侧重缺失及错章；可用文件和页面哈希列出重复候选，再预览图像、核对匹配位置。不同 ID 有时确实共用页面。 | [Komga](https://github.com/gotson/komga#readme)、[专项文档](https://komga.org/docs/guides/duplicate-pages/) | [双端整书与跨作品内页核对已验](4.0.0-development.md#跨作品核对整书与漫画内页) |
| 076 | 可深化 | 多链接批量建任务 | 目前可对一部作品批选章节和管理多条任务；可一次拖入多部作品链接并确认队列。 | [Free Manga Downloader 2](https://github.com/dazedcat19/FMD2#readme) | [Web 多链接入队及重试](../tests/test_download_links_web.py) · [Android 宽窄屏实测入队，读回小说和漫画图片](../android/app/src/androidTest/java/com/webnovel/mobile/DownloadLinksEngineDeviceTest.kt) |
| 077 | 缺少入口 | 制作订阅源的离线电子期刊 | 把多个新闻或文章源按规则编排成电子书，离线读一期。 | [calibre](https://manual.calibre-ebook.com/news.html) | [双端制作、系统保存与断网翻章已验证](4.0.0-development.md#把多个订阅编成一期离线电子书) |
| 078 | 可深化 | 导入其他阅读器的收藏与备份 | 已有本产品配置和进度备份；外部收藏可带来源匹配、增量导入及失败报告。兼容范围依导入格式而定。 | [HakuNeko](https://hakuneko.download/docs/interface/)、[Suwayomi-Server](https://github.com/Suwayomi/Suwayomi-Server#readme) | [Web 与 Android 已实测 Mihon 备份，保留跳读、分组和续读页](api/mihon-import.md) |
| 079 | 可深化 | 多轮清洗版本比较与回退 | 目前有原文存档和条件恢复；可在一轮批处理前建立检查点，之后比较不同版本并按批次回退。 | [calibre](https://manual.calibre-ebook.com/news.html)、[专项文档](https://manual.calibre-ebook.com/edit.html#checkpoints) | [共享、Web 与 Android 已测多批版本比较、逐章冲突和恢复重试](4.0.0-development.md#清洗批次检查点) |
| 080 | 可深化 | 读者自选漫画缓存目录 | 已有缓存上限和清理；可让用户选择存储位置，并明确旧缓存如何迁移。 | [VeneraX](https://github.com/Kyosee/VeneraX#readme) | [Android 已验自选本机目录、迁移、授权丢失回退与离线续读](../android/verification/080-manga-cache-location/README.md) · [桌面 APFS 与 exFAT 迁移、重启及掉盘恢复](api/desktop-manga-cache.md)，Android 可移除存储卡待硬件验证 |

### 多设备、服务与阅读生活

本地核查入口包括[实例与存储边界](../docs/architecture.md)、[Web 访问控制](../app.py)、[手机备份范围](../android/app/src/main/java/com/webnovel/mobile/Backup.kt)、[存储接口](../server/storage_api.py)、[本机引擎服务](../android/app/src/main/java/com/webnovel/mobile/LocalServerService.kt)。

| 编号 | 起点 | 用户能做什么 | 当前差距与适用条件 | 参考实现 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 081 | 可深化 | 本人设备间备份进度、书签与笔记 | 独立书库手动交换个人加密文件，可逐条处理离线冲突、删除与回读，跨版本单独确认接读位置。 | [Readest](https://github.com/Readest/readest#readme)、[Anx Reader](https://github.com/Anxcye/anx-reader#readme)、[BookFusion](https://www.bookfusion.com/features) | [Android 与桌面已验](api/private-reading-backups.md) |
| 082 | 可深化 | 离线书文件随设备迁移 | 当前配置备份明确排除正文和漫画图片；可同步书文件，在另一设备上按需下载。 | [Anx Reader](https://github.com/Anxcye/anx-reader#readme)、[Readest](https://github.com/Readest/readest#readme) | [单书包、本人 WebDAV 双端按需取回与断网读回已验](../android/verification/082-private-books/README.md) |
| 083 | 可深化 | 定时自动生成备份 | 现有手动备份恢复；用户还可设置备份计划，在误操作之前找到恢复点。参考项目的备份内容与本产品需分别界定。 | [Suwayomi-Server](https://github.com/Suwayomi/Suwayomi-Server#readme) | [Android 已验](api/android-automatic-backups.md) · [桌面已验](api/automatic-backups.md) |
| 084 | 缺少入口 | 接入外部 OPDS 书目 | 用户可在阅读器内浏览公共或家庭 OPDS 书库，按需下载。 | [KOReader](https://github.com/koreader/koreader#readme)、[Reader 自部署版](https://github.com/hectorqin/reader#readme)、[Thorium Reader](https://github.com/edrlab/thorium-reader#readme) | 公共书目已在两端接入，Android 模拟器实取 EPUB 和 CBZ。局域网私有书目及认证待接入。[验收](4.0.0-development.md#公共书目取书) |
| 085 | 缺少入口 | 将个人书库发布为 OPDS | 库主选定版本，兼容阅读器可获取其中的本地内容。 | [Komga](https://github.com/gotson/komga#readme)、[Calibre-Web](https://github.com/janeczku/calibre-web#readme)、[Reader 自部署版](https://github.com/hectorqin/reader#readme) | 已退出 · 个人书库范围 |
| 086 | 缺少入口 | 从本人自建书库读取漫画 | 使用机主自己配置的服务地址和凭据，读取自己可访问的书与进度。 | [Aidoku](https://github.com/Aidoku/Aidoku#readme) | [Web 与 Android 已验收 Komga 连接、离线副本及原账号回传](4.0.0-development.md#连接-komga-家庭漫画书库) |
| 087 | 缺少入口 | 把书发送到电子阅读器 | 在书目上直接发送到指定邮箱或电纸书，无须手动搬文件。 | [BookLore](https://github.com/booklore-app/booklore#readme)、[Calibre-Web](https://github.com/janeczku/calibre-web#readme) | [双端回环 SMTP 实收已验](api/reader-mail.md) |
| 088 | 缺少入口 | 与专用阅读设备互通阅读状态 | 在 Kobo 或 KOReader 设备间同步进度，具体协议和注释支持视实现。 | [Komga](https://github.com/gotson/komga#readme)、[Kavita](https://github.com/Kareadita/Kavita#readme)、[Readest](https://github.com/Readest/readest#readme)、[专项文档](https://wiki.kavitareader.com/guides/features/kobo-sync/) | 待核验 |
| 089 | 缺少入口 | 家庭成员独立书架与访问范围 | 不同账号各有进度，可按库、年龄或标签授权；当前 Web 的访问认证与个人档案不同。 | [Komga](https://github.com/gotson/komga#readme)、[Kavita](https://github.com/Kareadita/Kavita#readme)、[Calibre-Web](https://github.com/janeczku/calibre-web#readme) | 已退出 · 个人书库范围 |
| 090 | 缺少入口 | 接入现有身份提供方 | 自托管用户可用 OIDC 等方式登录，统一管理家庭或组织账号。 | [BookLore](https://github.com/booklore-app/booklore#readme)、[Kavita](https://github.com/Kareadita/Kavita#readme) | 已退出 · 个人书库范围 |
| 091 | 双端已验 | 外部书目服务补齐元数据 | 按标识或标题从目录服务拉取封面、简介等并允许校订。 | [BookLore](https://github.com/booklore-app/booklore#readme)、[Calibre-Web](https://github.com/janeczku/calibre-web#readme) | [逐版核对、按字段采用与撤销，已验 Web 和 Android 正常入口](api/catalog-match.md#验收) |
| 092 | 缺少入口 | 真实阅读时长与习惯统计 | 按日、周或年查看时长和热力图；当前收藏未读数可保留独立含义。 | [Anx Reader](https://github.com/Anxcye/anx-reader#readme) | [双端前台、离线与日历已验证](4.0.0-development.md#实际阅读时长与每日目标) |
| 093 | 缺少入口 | 每日阅读目标与连续记录 | 设置每日阅读时长或年度读书目标，查看达标天数。 | [Apple 图书](https://support.apple.com/zh-cn/guide/iphone/iph6013e96f4/27/ios/27) | [双端每日分钟目标与历史连续记录已验证](4.0.0-development.md#实际阅读时长与每日目标) |
| 094 | 缺少入口 | 将摘录接入个人知识库 | 把读书笔记同步到 Obsidian 或 Notion，后续可按出处回查。 | [BookFusion](https://www.bookfusion.com/features) | [Web 与 Android 已验授权 Markdown 目录、增量同步、手工修改保护与原文回链](api/excerpt-vault.md) |
| 095 | 缺少入口 | 与好友分享读书想法 | 按用户选择分享读物、阅读想法与评论，社区范围和隐私开关可单独设计。 | [微信读书](https://cdn.weread.qq.com/app/weread_user_agreement_android.html) | 已退出 · 个人书库范围 |
| 096 | 缺少入口 | 把阅读库接入个人 AI 工具 | 通过标准接口向用户自己的助手开放授权范围内的书库检索和笔记。 | [Reader 自部署版](https://github.com/hectorqin/reader#readme) | [本人本机 MCP 逐版及逐条笔记授权](api/assistant-mcp.md) |
| 097 | 缺少入口 | 自托管用户用量配额 | 为不同用户设置资源配额，避免家庭成员的大任务挤占共享服务。 | [Lightnovel Crawler](https://github.com/lncrawl/lightnovel-crawler#readme) | 已退出 · 个人书库范围 |
| 098 | 可深化 | 离开页面后接收下载完成邮件 | 已有任务状态与手机前台服务；长任务结束可另发邮件，满足电脑自托管用户离站后的通知需求。 | [Lightnovel Crawler](https://github.com/lncrawl/lightnovel-crawler#readme) | [自托管 Web 已验小说与漫画离站投递、失败重试及重启去重](api/task-mail.md) |

### 交互与个性化

本地核查入口包括[Android 主题](../android/app/src/main/java/com/webnovel/mobile/WnTheme.kt)、[原生首页](../android/app/src/main/java/com/webnovel/mobile/MainActivity.kt)、[Android 桌面入口声明](../android/app/src/main/AndroidManifest.xml)、[Web 漫画详情](../templates/manga_detail.html)、[Web 操作范围](../static/js/manga_local_manager.js)。

| 编号 | 起点 | 用户能做什么 | 当前差距与适用条件 | 参考实现 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 099 | 可深化 | 封面或个人调色板驱动的界面 | 现有固定主题可覆盖常用场景；可选择随作品封面改变详情配色，并保留固定主题选项。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [双端同名版本、固定配色与离线回退已验证](4.0.0-development.md#作品详情跟随本地封面配色) |
| 100 | 缺少入口 | 宽幅封面的完整展示 | 宽幅海报可切换到全景视图，避免只看到竖向裁切的一部分。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [双端已验收，漫画宽封面完整展示](4.0.0-development.md#漫画宽封面全景) |
| 101 | 可深化 | 长按作品就地操作 | 当前可从详情页收藏或取消；从发现、搜索等列表长按即可直接更改收藏。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [双端搜索、分类和订阅列表的就地操作已验收](4.0.0-development.md#在作品列表中收藏与加入稍后读) |
| 102 | 可深化 | 显示跨作品后台操作的整体进度 | 已有单任务状态、下载列表和源自检；还可用同一进度提示展示书架刷新或恢复备份到了哪一步。 | [Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [Web 书库检查和恢复进度](../tests/test_background_operations.py) · [Android 下载页与配置恢复](../android/app/src/androidTest/java/com/webnovel/mobile/BackgroundOperationsDeviceTest.kt)，进度保留在本次服务运行期间 |
| 103 | 缺少入口 | 应用内并行打开多本作品 | 多标签或多窗口保存各自的位置，方便在不同书之间查阅；Web 浏览器自身可开标签。 | [OpenComic](https://github.com/ollm/OpenComic#readme) | [Web 已验同名异版、目录重排、稀疏原页与冷启动](../tests/test_work_tabs_web.py) · [Android 已验手机、平板、无痕隔离与进程冷启动](../android/verification/103-reading-pages/device-run.txt) |
| 104 | 缺少入口 | 应用锁 | 可单独锁住阅读应用，避免共用设备时打开即可查看私人书架。 | [VeneraX](https://github.com/Kyosee/VeneraX#readme) | [Android 已验系统 PIN 和指纹、最近任务保护及深链接恢复](../android/tools/verify_app_lock.py) |
| 105 | 缺少入口 | 手机桌面阅读小组件 | 从桌面直接看到最近阅读、追更结果或本地漫画，点作品即可阅读。 | [VeneraX](https://github.com/Kyosee/VeneraX#readme) | [系统桌面已添加，离线点击、同名版本及卡片尺寸已验](4.0.0-development.md#android-桌面续读小组件) |
| 106 | 缺少入口 | 长按应用图标直达最近章节 | 系统快捷方式能从启动器打开上次读的章节或指定功能。 | [TachiyomiJ2K](https://github.com/Jays2Kings/tachiyomiJ2K#readme)、[VeneraX](https://github.com/Kyosee/VeneraX#readme) | [Android 桌面的最近阅读与搜小说已验收](4.0.0-development.md#从-android-桌面继续阅读) |
| 107 | 可深化 | 单手可达的操作栏布局 | 已有手势、小中央热区和自动隐藏；可调工具栏占用和位置，让拇指更容易触达。 | [TachiyomiJ2K](https://github.com/Jays2Kings/tachiyomiJ2K#readme)、[Komikku（Android）](https://github.com/komikku-app/komikku#readme) | [双端漫画单手布局已验](4.0.0-development.md#漫画单手操作和自动条漫排版) |
| 108 | 可深化 | 书库移除后的限时撤销 | 用户取消单部漫画的收藏后，可从提示条撤销。 | [TachiyomiJ2K](https://github.com/Jays2Kings/tachiyomiJ2K#readme) | [双端验证恢复收藏、追更订阅及独立倒计时](4.0.0-development.md#取消漫画收藏后撤销) |
| 109 | 缺少入口 | 临时无痕阅读 | 用户临时阅读时可暂停写入历史，不干扰常规章节的已读记录。 | [Kotatsu](https://github.com/KotatsuApp/Kotatsu#readme) | [Web 并行普通阅读与临时阅读](../tests/test_private_reading_web.py) · [Android 已验旧进度、跳读记录和离线书库](../android/app/src/androidTest/java/com/webnovel/mobile/PrivateReadingDeviceTest.kt) |
| 110 | 可深化 | 纯键盘完成阅读与标注 | Web 已有部分翻页和导航；还可逐段移动焦点、划线、打标签和写批注，免鼠标。 | [Readwise Reader](https://docs.readwise.io/reader/docs/faqs/highlights-tags-notes) | [Web 纯键盘选文、标签与批注已验证](4.0.0-development.md#用键盘阅读正文和标注) |

## 第二轮实操问题 · 第 111 至 122 项

这一轮从读者的时间、视线和阅读记录出发。核查路径包含[小说 Web 阅读器](../templates/reader.html)、[Android 小说阅读器](../android/app/src/main/java/com/webnovel/mobile/ReaderScreens.kt)、[Android 漫画阅读器](../android/app/src/main/java/com/webnovel/mobile/MangaScreens.kt)、[图片请求优先级](../engine/manga/downloader.py)、[本地媒体管理](../static/js/manga_local_manager.js)和[电子书导出](../engine/reader_export.py)。表中“缺少”和“可深化”记录新一轮开发前的起点。各项的测试场景是本项目的设计，竞品链接用于核实参照功能。

| 编号 | 起点 | 读者遇到的场景 | 可交付、可验收的改进 | 一手参照 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 111 | 缺少 | 读到第 30 章，想翻回第 12 章确认一个人名，又想回原段 | 临时翻阅时显示另一章；关闭后保留原文、原屏和续读记录。用户明确点“从这章开始读”才切章。已进入本轮两端小说候选版。 | [Kindle Page Flip](https://kdp.amazon.com/en_US/help/topic/GNY87A6WM6EK6YEE) · [Kobo Nia 翻书预览](https://cdn.kobo.com/downloads/magento/userguides/KoboNia/Kobo_Nia_User_Guides_%28all_languages%29_June_16_2020_Final/Kobo-Nia-User-Guide-EN-%28English%29.pdf) | 已有临时翻阅；逐端回归见阶段记录 |
| 112 | 缺少 | 连续跳过三处脚注或检索结果，想按原路返回 | 为本次打开的书保留最近跳转列表，可后退、前进；关闭作品清理临时记录。区别于 045 的长期书签。用 A→B→C→B→A 检验。 | [Libby 最近位置](https://help.libbyapp.com/en-us/6285.htm) | [本次阅读的后退、前进与跳转列表已验收](4.0.0-development.md#回到跳转前的段落) |
| 113 | 缺少 | 想决定睡前要不要读完本章 | 章内按剩余内容估算分钟，可调阅读速度。中文按可读字、拉丁文按词校准，稀疏样本标明估算；切后台不积累阅读时间。 | [calibre 页眉页脚](https://manual.calibre-ebook.com/viewer.html#customizing-the-look-and-feel-of-your-reading-experience) · [wallabag 阅读速度](https://doc.wallabag.org/user/configuration/settings/) | [两端章内估时、调速与前台校准已验收](4.0.0-development.md#本章剩余时间与书架短章筛选) |
| 114 | 缺少 | 等车只剩五分钟，想从已下载小说中挑一章读 | 在候选章节中按预计用时筛选，只显示此刻能离线打开的内容。用 2、5、20 分钟的样书验证过滤边界；已有阅读时长统计与这种事前筛选各自验收。 | [wallabag 时长筛选](https://doc.wallabag.org/user/filters/) | [两端短章筛选、稳定开章及 Android 离线入口已验收](4.0.0-development.md#本章剩余时间与书架短章筛选) |
| 115 | 可深化 | 拖动进度条时只有数字，难以找回做过记号的地方 | 在阅读时间线上标出章界和已存的书签；拖动预览标记名，松手确认位置。大字号下相邻标记合并，覆盖一个章节含多个标记。 | [Libby 阅读时间线](https://help.libbyapp.com/en-us/6063.htm) | [双端标记预览和实际跳转已验证](4.0.0-development.md#拖动阅读进度时预览书签) |
| 116 | 缺少 | 手机空间不足，想回收已读但保留收藏版和最近几话 | 为指定作品制定缓存保留策略；执行前列出具体章和预计空间，本地导入的唯一原件不参与。先覆盖排除作品与离线重读，供用户选择开启。 | [Mihon 下载清理修正](https://mihon.app/changelogs/v0.21.1) | [Chrome 和 Android 已验收部分回收及离线重读](4.0.0-development.md#只回收选中的已读缓存) |
| 117 | 可深化 | 跳读之后想从第 14 话开始补漏，在第 18 话末直接进入第 31 话 | 给漫画连续阅读增加“下一条未读”选项，顺序沿卷、单章和分组，显式点章仍打开所选章。用已读 1–13、19–30 的目录验证跳转、回退与末项。 | [Mihon 跳过已读及过滤章节](https://mihon.app/docs/guides/reader-settings) | [双端已验，含跳读、显式选章及本地缺页](4.0.0-development.md#在漫画章末继续补读漏章) |
| 118 | 可深化 | 书架能看到最近一章，想回顾一本书何时加入、重读或写过批注 | 每本书可按时间回看自己的活动；新产生的事件分别标明时间。对历史库仅展示已有记录，避免推断阅读日期。Libby 的对应页面还包含其借阅业务。 | [Libby 单书 Reading Journey](https://help.libbyapp.com/en-us/6228.htm) | [Chrome 和 Android 模拟器已核对单书活动、重读和离线重试](4.0.0-development.md#查看一本书的阅读活动) |
| 119 | 缺少 | 每次导入某个来源的书，都要手动加上同一组标签 | 按来源、标题等条件给新入库作品赋予可编辑标签，规则修改能先预览受影响的书。与 012 动态书架分别验收，作品移出动态架后人工标签仍可保留。 | [wallabag 自动标签](https://doc.wallabag.org/user/configuration/tagging_rules/) | [双端已验证规则、选择回填及手工标签保留](4.0.0-development.md#导入时自动添加个人标签) |
| 120 | 可深化 | 导出显示成功，第三方打开才发现目录死链或图片缺失 | 在阅读版导出预览上增加逐项结构校验，列出断链所在章节及资源，让用户从报告定位原章。这一项是读者能操作的入口，开发过程运行 EPUBCheck 另行记录。 | [Sigil 报告与验证](https://github.com/Sigil-Ebook/Sigil/blob/master/README.md) | [双端预览、成品检查与章节定位已验](4.0.0-development.md#导出前定位-epub-问题) |
| 121 | 可深化 | 整书后台下载中突然想读第 60 话，当前页能打开但后面的任务仍按旧顺序等待 | 已有交互请求优先级和下一话预取；再比较跳章时调整待下载范围后的首个完整可读章耗时，同时统计之前已传的字节和排队任务公平性。先用可回放图片测量。 | [Kindle 渐进下载](https://kdp.amazon.com/en_US/help/topic/GNY87A6WM6EK6YEE) | [双端跳章、已传字节及排队顺序已验](4.0.0-development.md#下载跟随正在阅读的章节) |
| 122 | 缺少 | 想把勘误精确指向某一段。换了字号，“第几屏”就失效 | 阅读器复制本地可解析的章段引用；调字号后能打开同一段。跨版本遇到多个匹配时显示上下文供选择。区别于个人书签，引用可以进入勘误单。 | [calibre 段落引用](https://manual.calibre-ebook.com/viewer.html#reference-mode) | [双端段落引用与跨版本定位已验收](4.0.0-development.md#在勘误中引用小说段落) |

**迭代取舍。** 第 111 项直接复用现有本地章节，验证成本低，优先做成双端体验。接下来优先把 018（追更失败逐书处理）、048（正文检索定位）与 112 一起验收；它们分别减少反复检查、盲翻目录、查完丢进度的次数。116 涉及文件移除，须先有逐项预览和唯一原件保护。113、114 可用通勤读者的小规模样本校准后再推广。121 以可重复的下载耗时差决定是否调整队列。每个方向单独记录收益，项目数和功能数不作为用户体验胜出的证据。

## 第三轮 · 把设备借给家人、通勤听书、重新下载旧书

核查 Android 书架、阅读器、引擎进度文件与文件导入入口。下面列的是新任务；普通朗读、家庭账号、漫画手柄翻页和云同步已经分别计入前两轮。

| 编号 | 入表状态 | 用户想做什么 | 本项目的差距与验收方法 | 一手依据 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 123 | 缺少 | 把手机借给别人，只展示选中的几本书 | 本地选择可看的书，以简化书架进入；测试搜索、历史和系统返回路径，确认私人书名与封面不会出现。用于同一设备临时借阅，使用机主自己的书目。 | [ReadEra 儿童模式](https://readera.org/) | 已退出 · 个人书库范围 |
| 124 | 缺少 | 让朗读器读对人名和多音字 | 给某本书添加发音替换，试读一句，核对屏幕、搜索和导出都保留原字。这个操作与改写正文的清洗规则用途不同。 | [Librera 发音规则](https://librera.mobi/faq/tts-replacements/) · [FBReader Premium 朗读](https://fbreader.org/android/reading-aloud) | [双端已验收按书发音与保留原文](4.0.0-development.md#给本书设置朗读发音) |
| 125 | 缺少 | 把手机放回口袋，用耳机控制听读 | 实现朗读后验证蓝牙播放和暂停、来电中断、重新连接后恢复同一句；尤其关注锁屏之后的行为。 | [Moon+ Reader Pro 耳机与蓝牙按键](https://moondownload.com/faq.html) | [已接入 Android 耳机按键、锁屏媒体会话与同句续听](../android/app/src/androidTest/java/com/webnovel/mobile/PocketSpeechDeviceTest.kt)，实体蓝牙与真实来电待验 |
| 126 | 缺少 | 只在阅读时使用自己习惯的角色译名 | 允许给某本译作设置显示名称，关闭后显示原文；复核正文检索、书签摘录和原书导出的含义。 | [Moon+ Reader Pro 名称替换](https://moondownload.com/faq.html) | [双端显示名、原文书签与导出已验](4.0.0-development.md#小说阅读时使用个人译名) |
| 127 | 缺少 | 把已有的有声书带入同一书架 | 从本地导入 MP3/M4B，记住音频播放时间；有内嵌章节的样本需能按章切换。已有 EPUB 旁白对齐属于另一项能力。 | [PocketBook Reader 可播放的有声格式](https://pocketbook.ch/en-ch/app) | [共享与 Web 本地导入、章标跳转及续听](api/audiobooks.md) · [Android 文件选择与实际播放验收](../android/app/src/androidTest/java/com/webnovel/mobile/AudiobookDeviceTest.kt) |
| 128 | 缺少 | 打开本人已获授权的本地电子书 | 当前导入器能识别加密正文。待评估可离线使用的授权阅读组件、本地许可和到期提示；验收仅覆盖无需新增账号或借还服务的文件。 | [PocketBook Reader 支持的授权格式](https://pocketbook.ch/en-ch/app) | 待核验 |
| 129 | 可深化 | 移走文件，几个月后重新下载，仍能回到旧进度 | 本地导入按内容摘要识别同一文件。原有代码会在第 501 本小说和第 201 部漫画的写入时淘汰一批旧记录。候选版已修正，另外还需验证内容改版或多设备副本时如何让用户认领旧位置。 | [ReadEra 的重下载续读](https://readera.org/) · [进度持久化回归](../tests/test_progress_atomic_update.py) | [已测两书库转移、Chrome 续读、Android 手机与平板布局的离线续读和未读数](4.0.0-development.md#找回另一份文件中的续读位置) |

**本轮取舍。** 第 129 项已经影响日常书架，优先保住旧数据，并为大书库提供书名查找。第 124、125 项需要先有能保存、暂停和恢复播放位置的朗读器。第 123 项涉及多个可达入口，直到真机验证通过才能把它作为限制访问的访客书架交付。复杂图书另用出版项目的真实样书验收，重点看脚注返程、装饰图的朗读语义和插图位置。[EPUB 3 Samples](https://idpf.github.io/epub3-samples/30/samples.html) · [图片描述指南](https://www.accessiblepublishing.ca/a-guide-to-image-description/) · [Standard Ebooks 尾注结构](https://standardebooks.org/manual/1.9.1/single-page)

## 第四轮对照：一本已经能打开的书，还能丢失哪些阅读能力

带图 EPUB 已能从书架进入，导入器会读取目录和阅读顺序。核对导入、导出与阅读界面后，又发现下面四个读者任务。第 130 与 122 项可以独立验收，前者按出版物标出的纸书页码进入，后者引用任一段落。参考产品的行为依据官方手册，尚未进行同机耗时或读屏操作对比。[本地导入器](../engine/epub_import.py) · [阅读版导出器](../engine/epub_export.py)

| 编号 | 入表状态 | 用户任务 | 可验收的改进 | 功能依据 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 130 | 缺少入口 | 对方在看纸书，告诉我翻到第 42 页 | 识别出版方的 page-list，能用原标号跳到段落并返回。改变字号后定位相同。无纸书页码的书隐藏入口。 | [Thorium Desktop 阅读导航](https://support.thoriumreader.com/hc/en-us/articles/26749951794460-Reading-Desktop) | [双端已验，含原书页码、字号变化与返程](4.0.0-development.md#按纸书页码和书内导航跳转) |
| 131 | 可深化 | 目录有几百项，想直接跳过前言到正文，或回查插图表 | 在现有目录旁展示书中实际声明的 landmarks，按目标锚点打开。普通小说目录和导航都指向同一正文时只显示一次。 | [Thorium 的 landmarks](https://support.thoriumreader.com/hc/en-us/articles/26749951794460-Reading-Desktop) | [双端已验，含正文捷径和重复目录项](4.0.0-development.md#按纸书页码和书内导航跳转) |
| 132 | 缺少入口 | 开书前想知道出版者有无提供辅助阅读说明 | 详情展示出版物声明的无障碍摘要和特性，区分出版方声明和本机已验证的能力。无声明时显示“未提供信息”。 | [EDRLab 对无障碍元数据的支持](https://www.edrlab.org/software/thorium-reader/) | [双端已验，含出版者声明、缺省与旧书](4.0.0-development.md#开书前查看出版者无障碍信息) |
| 133 | 缺少入口 | 听正文时跳过每页页码，查资料时仍要读出脚注 | 文字和图注继续保存在书里，根据读者选择决定是否朗读页码、脚注和图像描述。测试同一章在两套偏好下都能从原段续听。依赖第 051 项。 | [EasyReader 朗读与导航选项](https://yourdolphin.com/EasyReader-App/Features) | [Web 和 Android 模拟器已测分角色朗读、同段恢复和本机语音](api/publication-reading.md) |

4.0.0 先把图片、跨页、书内导航目标和稳定的阅读位置保存好。上述四项供后续排期，朗读偏好需在基础听读可用后验收。第 028、043、063 项已有部分验收结果，其中两端均可按书调整翻页方向，导入时可识别同一张原图中的未标记跨页，并导出标记版副本。单卷 CBR 已完成双端离线回读验收。第 034 项已补验本地 CBZ 的相邻半页选择、左右排列、拆分和导出读回。[双端开发与验收记录](4.0.0-development.md)

## 第五轮对照：读者暂时放下了一本书

这轮沿“保存一本书以后会发生什么”查找参考。范围包括阅读计划与记录工具。核对本仓库的小说进度、漫画收藏、历史列表、EPUB 导入和双端书架后，补录下表六个任务。表中验收情境是为本项目设计的方案，右栏链接指向参考产品已公开的行为。[小说进度](../engine/app_utils.py) · [漫画收藏与阅读记录](../server/manga_api.py) · [书架](../templates/library.html)

| 编号 | 入表状态 | 用户任务 | 可验收的改进与范围 | 一手依据 | 4.0.0 验收 |
|---|---|---|---|---|---|
| 134 | 缺少入口 | 一章有两万字，每天只想读一小段 | 在原目录之外给自己的 EPUB 生成每日阅读份额，保存到段落锚点。调字号、暂停计划、导出原文件后，原章名和顺序仍可核对。与 114 的按时长选整章可分别验收。Serial Reader 自有书导入在 FAQ 中标为测试功能。 | [Serial Reader 自有书与每日分期](https://www.serialreader.org/faqs/) | [双端每日份额、原文落点与原件导出已验](4.0.0-development.md#把自己的-epub-分成每天一段) |
| 135 | 缺少入口 | 积压了十期，想从漏掉的第一期重新安排日程 | 将下一次推送移到第一份未读内容，重排未来日期。用跳过两期且回读过一期的记录验证，已读集合和原始书目更新日期各自保留。依赖 134 的个人计划。 | [Serial Reader 重新安排连载](https://www.serialreader.org/blog/v3-update-goodreads-rewind/) | [双端重排及逐书提醒已验](4.0.0-development.md#从第一份漏读内容重排日程) |
| 136 | 缺少入口 | 朋友读到第 30 章，我刚到第 12 章，也想一起交流 | 用阅读位置控制共读留言显隐。重排目录和跳读时按章身份核对；给不同版本用同一百分比解锁会提前暴露内容。先做离线分享样机，再决定多人服务。 | [StoryGraph 共读发布记录](https://roadmap.thestorygraph.com/changelog/buddy-reads-) · [开发者对进度与显隐的说明](https://roadmap.thestorygraph.com/requests-ideas/posts/buddy-read-progress) | 已退出 · 个人书库范围 |
| 137 | 缺少入口 | 暂停或弃读一本书，想保留之前实际读到的内容 | 单独保存阅读意愿。用户可把暂停书移出当前在读列表，继续查找它、翻看旧章或恢复阅读。验收时检查进度、已读集合与本地文件，避免把暂停误作取消收藏或删除下载。 | [Hardcover 暂停作品仍可记录进度](https://hardcover.app/blog/hardcover-report-for-october-2026) · [StoryGraph 已读页数与弃读状态](https://apps.apple.com/us/app/storygraph-reading-tracker/id1570489264) | [双端已验收，暂停、弃读、回读和恢复](4.0.0-development.md#暂停弃读与恢复阅读) |
| 138 | 可深化 | 同一作品同时有单行本和合订本，想记住我持有哪一版 | 现有本地文件可各自拥有身份，缺少可见的作品与版本关系。由用户关联版本、标明持有版本并指定阅读副本；换封面和切换副本后仍保留两套不同的页码。适合漫画卷与单话合收的场景。 | [Hardcover 持有版本与版本关注](https://hardcover.app/blog/hardcover-report-for-november-2026) | [双端已验收，含独立进度和冷启动](4.0.0-development.md#单行本与合订本的版本管理) |
| 139 | 缺少入口 | 浏览作品时希望提前知道是否含自己想避开的题材 | 书目卡按个人选择提示，并标明依据来自出版者、读者还是个人备注；无资料的作品显示信息未知。分类、搜索、详情分别验收，记录偏好不必向外部服务提交阅读史。 | [StoryGraph 内容偏好与提示](https://roadmap.thestorygraph.com/changelog/disliked-topics-and-content-types-in-recommendations) | [双端已验收](4.0.0-development.md#按版本查看题材提示) · [书架检索](../tests/test_shelf_catalog.py) |

优先级最高的是 137。它直接服务已有几十部收藏的读者，且可复用作品身份和阅读记录。138 能改善本项目处理卷、单话和本地副本的体验，但需要先让用户看清版本间的关系。134–135 适合在段落定位可复用后实现。136 需要共读参与者和跨版本定位，139 需要可信的内容描述来源，两项先保留为探索任务。

## 三个值得做样机的组合功能

以下是结合本项目书库、抓取、离线阅读和清洗能力提出的设计推论。每个样机都有一项能直接判定成败的任务，单独列出，不重复计入 139 项。

| 读者的原话 | 现有能力如何组合 | 首轮验收与投入顺序 |
|---|---|---|
| “我记得那句话，但忘了是哪本书，也不想搜出后续剧透。” | 从本地正文查找人名或句子，同时允许只查实际读过的章节。结果附书名、章名和上下文，打开临时翻阅，退出回到原屏。当前漫画有逐章已读集合；小说需要先完善历史记录，旧书只知道一个续读位置，不能据此反推前面全读过。 | 优先验证中文、不换行的长段落、重复引文，以及两个同名角色；在设定的“已读”范围外返回零条摘录。先做当前书，再测 100 本书下的耗时和索引大小。 |
| “十分钟后要上地铁，我的书究竟够不够离线读两站？” | 用户选择可用空间与阅读时长。按现有阅读顺序选连续可读内容，把缺文件的章节、未完成的下载与完整章节分别列出；读到一半或跳过的章有自己的位置。 | 候选样机。给定 100 MB 上限、一个缺中间页的漫画章和一个完整的本地小说章；断网后打开所有标为可读的内容，再核对实际传输字节。估时和磁盘占用分别列示。 |
| “更新后出现两话名字相同，我想弄清哪份内容和进度该保留。” | 将章节身份、标题、页数、重复页摘要和已有阅读位置放在同一个校对页面。用户可从两份章节分别抽页预览，在统一阅读顺序下确认处理范围。 | 优先跟随 075 的重复页复核。用同名不同图、同图异名、仅共用扉页、合卷拆章四组样本；预览阶段零删除，取消后目录、页和已读集合逐项一致。 |

同时保留本项目已经有价值的行为。单章点选优先于历史续读，卷排在单话之前，本地目录遵循实际缓存，跳读按章节集合计数。这些行为都应成为新交互的回归样例。市场资料能证明某种操作已存在；是否更快、更易用，要用同一部书、同一设备和同一任务对照测试。

## 首轮项目索引

各项目至少为明细表中的一项提供公开依据。来源覆盖如下。

| 参考类型 | 数量 | 产品与一手资料 |
|---|---:|---|
| 漫画客户端 | 14 | [Mihon](https://mihon.app/docs/guides/source-migration)、[TachiyomiSY](https://github.com/jobobby04/TachiyomiSY#readme)、[Komikku（Android）](https://github.com/komikku-app/komikku#readme)、[Venera](https://github.com/venera-app/venera#readme)、[VeneraX](https://github.com/Kyosee/VeneraX#readme)、[Aidoku](https://github.com/Aidoku/Aidoku#readme)、[Mangayomi](https://github.com/kodjodevf/mangayomi#readme)、[OpenComic](https://github.com/ollm/OpenComic#readme)、[NeeView](https://github.com/neelabo/NeeView#readme)、[Seeneva](https://github.com/seeneva/seeneva-reader-android#readme)、[Yomikiru](https://github.com/mienaiyami/yomikiru#readme)、[Panels](https://guides.panels.app/read-content/panels-view)、[Kotatsu](https://github.com/KotatsuApp/Kotatsu#readme)、[TachiyomiJ2K](https://github.com/Jays2Kings/tachiyomiJ2K#readme) |
| 小说与综合阅读 | 12 | [Readest](https://github.com/Readest/readest#readme)、[Anx Reader](https://github.com/Anxcye/anx-reader#readme)、[KOReader](https://github.com/koreader/koreader#readme)、[Foliate](https://github.com/johnfactotum/foliate#readme)、[LNReader](https://github.com/LNReader/lnreader/releases)、[阅读（Kilge 分支）](https://github.com/Kilge/legado#readme)、[微信读书](https://cdn.weread.qq.com/app/weread_user_agreement_android.html)、[Apple 图书](https://support.apple.com/zh-cn/guide/iphone/iph6013e96f4/27/ios/27)、[BookFusion](https://www.bookfusion.com/features)、[Readwise Reader](https://docs.readwise.io/reader/docs/faqs/highlights-tags-notes)、[Thorium Reader](https://github.com/edrlab/thorium-reader#readme)、[Shosetsu](https://shosetsu.app/help/guides/getting-started.html) |
| 自托管与书库 | 6 | [Suwayomi-Server](https://github.com/Suwayomi/Suwayomi-Server#readme)、[Komga](https://github.com/gotson/komga#readme)、[Kavita](https://github.com/Kareadita/Kavita#readme)、[BookLore](https://github.com/booklore-app/booklore#readme)、[Calibre-Web](https://github.com/janeczku/calibre-web#readme)、[Reader 自部署版](https://github.com/hectorqin/reader#readme) |
| 采集、整理与转换 | 10 | [calibre](https://manual.calibre-ebook.com/news.html)、[Free Manga Downloader 2](https://github.com/dazedcat19/FMD2#readme)、[HakuNeko](https://hakuneko.download/docs/interface/)、[Lightnovel Crawler](https://github.com/lncrawl/lightnovel-crawler#readme)、[WebToEpub](https://github.com/dteviot/WebToEpub#readme)、[FanFicFare](https://github.com/JimmXinu/FanFicFare#readme)、[wenku8-downloader](https://github.com/Messiahhh/wenku8-downloader#readme)、[nepub](https://github.com/ttk1/nepub#readme)、[Kindle Comic Converter](https://github.com/ciromattia/kcc#readme)、[ComicTagger](https://github.com/comictagger/comictagger#readme) |

BookLore 的上游现已指向后继项目 BookOrbit，本表取 BookLore 已记录的能力。阅读（Legado）使用 Kilge 分支的公开说明。Kotatsu、Tachiyomi 衍生项目和其他历史实现均作为交互设计样本，列名不表示维护、兼容性或来源在线状态。Panels 的逐格功能有订阅条件，VeneraX 的翻译与墨水屏运行时适配有实验标记。商业服务的其他功能套餐应在选型时另核。[BookLore 说明](https://github.com/booklore-app/booklore#readme) · [Panels 手册](https://guides.panels.app/read-content/panels-view) · [VeneraX 功能状态](https://github.com/Kyosee/VeneraX#readme)

## 已有能力与待测事项

- 多源搜索、分类筛选、下载恢复、已缓存入口只看本地、在线优先复用本地图片、卷优先排序、按已读集合计数、中央唤栏和页码进度均已纳入基线。报告列出的“智能书架”“内容去重”“可调预读”等，是在这些功能上增加具体操作。[现有流程与实现](iteration-backlog.md)
- 用户最在意的千章目录冷启动、真实来源成功率、VPN 下吞吐、内存峰值和大字号下的误触率需要实测。建议用同一设备、同一目录、同一网络记录首个可点击内容的 P50/P95、失败次数和可恢复性，再判断哪种实现更好。此次研究未重跑多产品同场测试，既有 iQOO 记录只用作优先级依据。[既有设备验证范围](iteration-backlog.md)
- 外部项目声称支持某格式，不能单独证明中文章节、旧档迁移或复杂图文排版可靠。诸如“自动认出错误第 41 话并安全删除”“一定能被某个第三方阅读器识别”“任意源都能换过去”均需单独验收。


**开发进展**　原表保留调研时与 3.0.0 的对照。4.0.0 工作树已在 Web 和 Android 小说阅读器中提供单书正文查找、多段落书签及备注。漫画页级定位的验证见下节。小说跨书查找仍需覆盖实际已读范围。[开发验收](4.0.0-development.md#在小说里找回原句)

### 页书签保存了什么

Kavita 的图像书签会保存一份页面副本，可在书签库集中查看、按作品下载，也会增加存储占用。此前需求表中的“跳回原页”只覆盖位置定位。读者想引用一幅画时，还可能希望在清理下载后继续保留这张图。[Kavita 书签](https://wiki.kavitareader.com/guides/features/bookmarks/) · [Kavita 媒体存储说明](https://wiki.kavitareader.com/guides/admin-settings/media/)

ComicInfo 2.0 的每个 Page 可同时给出图像序号、跨页标志和文本书签。4.0.0 开发版已读取封面、跨页标志与页上的 Bookmark。双端提供只读文件页标。Chrome 实际打开过右开合订本上的两个命名页标，Android 在导入后从首章跳到附录。个人书签独立保存，普通阅读不会复制原图。文件自带的页标、读者添加的位置和主动保存的图片副本各有不同的删除与导出需求。[ComicInfo 2.0 规范](https://anansi-project.github.io/docs/comicinfo/schemas/v2.0) · [本项目 CBZ 元数据解析](../engine/manga/local_cbz.py)


### 单书转移的核对范围

KOReader 将进度、书签和高亮等随书数据存入旁文件。用户可以选择随书保存，也可按散列识别书籍。这给换机验收带来两种必须分开的情形。同一份文件改名后可以识别；两本同名书可能属于不同版本。[KOReader 用户指南，Book metadata storage](https://koreader.rocks/user_guide/) · [本项目的导入身份](../engine/local_books.py)

4.0.0 的单书转移包已覆盖作品文件、章内位置、书签、跳读集合及清洗例外；小说可选择附带清洗前的原文。两端在导入前比较版本和个人记录。已有的同名异版各自保留，重导相同文件可合并记录。已验证空书库、冲突和写入中断时的行为。[两端入口与测试](4.0.0-development.md#随一本书转移下载和阅读记录)


### 自建书架里的同一本书

BookWyrm 允许一本书同时放进多个自建架，单独记录一项当前阅读状态。Open Library 的清单允许选定整部作品或具体版本。两者分别回答“我把它收在哪儿”和“我想留下的是哪一版”。该比较细化项目 011、137、138。[BookWyrm 书架与阅读状态](https://docs.joinbookwyrm.com/shelves.html) · [Open Library 书单指南](https://openlibrary.org/help/faq/reading-log)

本项目可用一部同时有电子合卷和连载单话的漫画做验收。先放入“想重读”和“旅行离线”两个分组，只下载合卷，读到第 12 页后移出“旅行离线”。再次打开“想重读”应保留该版本和页码。删除分组后，原始文件、单话已读集合和收藏更新仍可独立核对。若无法据现有来源标识确定两版是否属于同一作品，应让读者选择关联对象。当前开发版可在两个分组分别保留本地与在线目录，已验证移出、撤销和删除分组。跨来源的用户手动关联、按条件自动归组仍留在后续清单。[分组验收](4.0.0-development.md#自建书架与稍后读)
