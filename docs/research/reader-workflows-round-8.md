# 第八轮：个人书库新增开发目标 154–166

2026-12-02。基线为 `feature/reader-4.0.0@fcf5a3c0`，不是已发布的 3.0.0。以下 13 项均为**已登记、待排期**，不是已实现功能，不自动成为 4.0.0 发布门。各项独立计数，优先级是本次建议。回归只使用自有或获准使用的内容、隔离书库和专用设备。

[全部查询及覆盖边界](github-reader-round-8.md) · [项目名录](github-reader-round-8.tsv) · [逐仓 README 功能线索](github-reader-round-8-features.tsv) · [原 001–153 项](../competitor-feature-gaps.md) · [4.0.0 当前主计划](../4.0.0-development.md)

## 如何得出这些目标

- 先检索小说/漫画阅读器、采集与离线书库，也纳入解决特定子任务的工具。PDF.js、Ace、Anki、restic 是**功能参照**，不是整款阅读器的替代品。首批 75 个查询与既有索引合并得到 9,857 条仓库线索；对新增且初筛为直接或周边的 3,395 个仓库逐仓尝试取根 README，取到 3,302 份，1,965 份有可回查的功能行。关键词未命中不代表上游没有功能，检索也不是 GitHub 全量。
- [封顶查询补集](github-reader-round-8-supplement.md)另查 40 个分片，[补集名录](github-reader-round-8-supplement.tsv)与首表按小写仓库全名合并后共 **16,649 条仓库线索**。补集新进 6,792 条，读取 6,279 份 README；加上首批，本轮对不重叠的新增仓库实际取得 **9,581** 份 README，**3,128** 份有匹配到的功能行。它们包括周边和未判定项目，不是 3,128 款已验证竞品。历史名称变更、fork、关键词/星数阈值及分页残差限制覆盖。
- 下文引用 **22 个上游仓库**在固定提交中的源码、测试或作者说明，并与本地入口和验收对照。A 类是本地未查到该操作；B 类是同一任务已有入口，但与参照相比缺一个明确步骤或输出；C 类只比较指定操作路径，给出本项目多提供的保护和仍不足之处。没有做竞品同机跑分，不以星数或语言覆盖判定优劣。
- 排除重复：#007 的 OPML、#082 的 WebDAV、#120 的缺章占位、#141 的旧章复查、#150 的读屏位置、#151 的 PDF 按栏阅读和 #152 的生词复习不重新编号。#065 S3、#140 Android 备读、#144 译本偏好、#146 合订本覆盖的分支工作也不算新增。恢复已退出的社交/访客/多账号功能不在本轮范围。

## A · 目前缺少的读者操作（4 项）

### 154 · 在 PDF 里搜到一句话，并回到对应原页　P1

[PDF.js 逐页命中](https://github.com/mozilla/pdf.js/blob/b46b47f39f9dcad22ee54a3b03413525fc1f7e8a/web/pdf_find_controller.js#L461)；[Bookworm 正文检索](https://github.com/blindpandas/bookworm/blob/ec58abd8aad2a23e65e10df6ddf8355cec375bfb/readme.md#L9)。本地 [#151](../../android/verification/151-pdf-columns/README.md) 可离线读原页和栏位，验的是画面像素；#048 搜小说正文也不能替 PDF 字符层定位。

**交付/验收：** Web 与 Android 从已下载 PDF 查找、逐条高亮、复制命中文字，再返回原栏。用同词分布在双栏不同页、旋转页和纯扫描页的样书，两端对照页号、矩形和复制文本；无文字层提示“此页不可检索”，不把扫描空结果说成已搜完，也不隐式上传做 OCR。

### 155 · 把批注作为可重新定位的文件交换　P2

[Thorium 注释集导出](https://github.com/edrlab/thorium-reader/blob/4bcbaf504474cef81feaf462521f2cbd3e525490/src/renderer/common/redux/sagas/readiumAnnotation/export.ts#L85)、[Hypothesis 的引文/位置选择器](https://github.com/hypothesis/client/blob/1c9d82c8beed244d42cb2f685ae17fdf4824ad70/src/annotator/anchoring/html.ts#L36)、[Readest 的真书回导测试](https://github.com/readest/readest/blob/4ab251d45805db86a74c546f6a293fa0fe7dd131/apps/readest-app/src/__tests__/services/readest-annotation-import-real-book.test.ts#L52)分别提供文件、定位及回读参照。本地 [#047/#094](../api/excerpt-vault.md) 有引文、范围、修订及 Markdown 回链；可阅读的笔记文件不等于另一个阅读器能把高亮贴回原文。

**交付/验收：** 首先固定一个真实外部阅读器及其接受的注释文件配置，记录支持字段；不把所有 JSON/JSON-LD 称作互通。两端选择同一 EPUB 导出两条跨段批注，经该阅读器导入、再导回本机，不增重复；旧位置失效时以引文和上下文尝试定位，双匹配、版本错配或不支持的字段必须列出，不默默贴错或丢弃。私人想法默认不导出。

### 156 · 区分 EPUB 结构合格与无障碍问题　P2

[DAISY Ace](https://github.com/daisy/ace/blob/dfa87b528f598a034f98e8a3126bf4b5bf9203bf/README.md#L15) 对 EPUB 做自动无障碍检查，并[明确保留人工评价](https://github.com/daisy/ace/blob/dfa87b528f598a034f98e8a3126bf4b5bf9203bf/README.md#L17)。本地 [成品结构检查](../../engine/epub_export_integrity.py) 与 [#132 出版者声明](../4.0.0-development.md#开书前查看出版者无障碍信息) 已有；缺的是读者可定位、可复查的成品审计。

**交付/验收：** 在本地导出报告分别显示结构错误、无障碍告警、待人工判断，并能打开对应章。使用一份结构合法、但信息图缺替代文本的 EPUB 和含正确装饰图标记的对照本；桌面用 Ace 交叉核对，Android 可查看同版报告并回章。不能把空的装饰图描述全报错，也不能把零自动告警标为无障碍认证。

### 157 · 把选定章节做成播放器可用的离线有声副本　P3

[epub_to_audiobook 按章输出 MP3 与章名](https://github.com/p0n1/epub_to_audiobook/blob/88177b678f55b92e63147bc6029ba9b3340c25a1/README.md#L34)，[abogen 可生成配套字幕](https://github.com/denizsafak/abogen/blob/bf31e2460ad8e4116dee333944a6efd41910d2d5/README.md#L201)。本地 [#051 屏内朗读](../4.0.0-development.md#听读小说和定时停止)、[#127 导入已有录音](../api/audiobooks.md) 都不等于把自有文字导出成另一播放器能读的音频。

**交付/验收：** 优先桌面使用本机可授权的声音，选两章输出带章序与标题的音频文件；在独立播放器和 Android 离线书架实际播放。中途取消不留下名为“完成”的半章；重试不重复生成完整章节。无可用本地合成器明确提示；本阶段不默认将整书发给在线语音服务。字幕是后续可选项，不作为首版达标条件。

## B · 已经能做，但操作或输出不如参照完整（6 项）

### 158 · 恢复备份前列出会改什么，并能隔离试恢复　P1

[restic 的 dry-run 与 verify](https://github.com/restic/restic/blob/9a2accfdde2fcfa9a831d560677868bf3761e7e4/cmd/restic/cmd_restore.go#L89) 是两个操作。我们的 [#083](../api/automatic-backups.md) 会生成校验清单、确认覆盖并在中断时回滚；“包有效”仍不能回答“今天的哪条书签会被替换”。

**交付/验收：** 先只读对照恢复点和当前库，分别列新增、替换、保留本地编辑和不在备份内的内容；另将配置恢复到隔离书库并从正常入口读回。用一份旧备份加一条后来改过的批注，Web、Android 各走预演、取消、确认。预演前后生产库摘要相同；包损坏不落盘，确认前本地发生变化需重新预览。禁止在用户真实库做定期试恢复。

### 159 · RSS 只有摘要时，按订阅自选补取全文　P2

[Miniflux 正文抽取](https://github.com/miniflux/v2/blob/59394d2bc641162619e0f1ea0846cd1b4ed14c79/internal/reader/scraper/scraper.go#L21)支持规则与正文识别回退，[FreshRSS 的订阅级选择器](https://github.com/FreshRSS/FreshRSS/blob/99cc2a95f0f3b34dc41fa61bd816c078f5f9335c/app/views/helpers/feed/update.phtml#L801)可按源设置。我们的 [#007/#077](../4.0.0-development.md#把多个订阅编成一期离线电子书) 可取订阅自带正文、编离线期刊；#008 是手动收藏单页。

**交付/验收：** 用户只给一个允许读取的公共订阅开全文模式。样本含摘要文、已有全文、原文不可读各一篇：只对需要的条目取正文，展示来自原站或订阅摘要，失败留摘要、未读状态不动。两端断网重开后能读缓存，EPUB 期刊与屏幕来源一致。遵守现有网络边界和频率限制，不绕过登录、付费或站点访问限制。

### 160 · 多选书目批量改字段，可逐字段撤销　P2

[calibre 批量元数据编辑](https://github.com/kovidgoyal/calibre/blob/18e12308ec2f4125cd075ccc3181e062e3ebafe2/src/calibre/gui2/dialogs/metadata_bulk.py#L1658)。现有 [#091](../api/catalog-match.md) 可逐本采纳外部书目字段并保留后续人工修改；#119 批量回填仅覆盖标签。缺的是已选书目的批处理，不是再次增加单书编辑页。

**交付/验收：** Web 与 Android 对混合书架只选 3 个版本，预览适用的作者、系列等字段，新值、跳过原因和影响范围逐书可见。执行后另一窗口改其中一本；撤销只恢复仍等于批次写入值的字段。未选版本、原件和续读位置在执行、撤销及中断后不变。

### 161 · 生词原句按书选出，直接导入 Anki　P2

[Koodo 的 Anki 词汇入口](https://github.com/koodo-reader/koodo-reader/blob/ca0b18cfe49bf35a30c041083015728af548a493/README.md#L63)是作者声明；[Anki 文本导入契约](https://github.com/ankitects/anki-manual/blob/5e42c2c4bfc6ef3af87a995920137c8d4ca6771e/src/importing/text-files.md#L20)是一手互操作依据。本地 [#152 的卡片与复习](../../engine/vocabulary.py)已有稳定身份、原句、版本与到期时间，但词卡留在本应用。

**交付/验收：** 两端按版本选择词卡，输出离线 UTF-8 文件，约定首字段身份、词、原句和出处，不要求云账号。用同词异句、中文标点、制表符各一例，在真正的 Anki 测试牌组导入两次；三例仍对应三张，没有错版合并或重复卡。本机进度和 Anki 已有复习日程均不因重导被重置。不宣称双方已双向同步。

### 162 · 真实扫描跨页可拆为可逆的左右阅读顺序　P2

[KCC 分页判定](https://github.com/ciromattia/kcc/blob/257b700eafa20f10fba6e8ca96b37c5dfcd903d4/kindlecomicconverter/image.py#L229)在制书时处理宽图。现有 [跨页标记与相邻半页拼接](../../engine/manga/half_spreads.py)处理“两个原页拼成一页”或展示整张图；两者不等于窄屏把一张扫描原页拆成两个阅读落点。

**交付/验收：** 在本地 CBZ 指定一张宽图的中缝与左/右开顺序。Web 与 Android 依次读两半、设右半书签、旋转并重开；整图预览返回原半。另存派生 CBZ 后核对左右顺序和像素，取消拆分后原文件摘要、原页书签和普通宽幅插画都不变。

### 163 · 没有时标的自有录音，先生成对齐草案再校正　P3

[syncabook 自动对齐正文与既有录音](https://github.com/r4victor/syncabook/blob/29af4bef4693c51fe28f58dade224ea655aa891f/README.md#L7)。本地 [#052](../api/novel-audio-pair.md) 可播放出版者旁白、导入 WebVTT 或手动标段；需要读者自己逐段找时间。与 157“造新音频”不同，此项必须使用**已有录音**。

**交付/验收：** 先在桌面离线生成段落时标草案，Android 也能试听、修正并保存。用有重复句、漏读句和长静音的录音：低置信片段标“待核对”，未确认不写正式配对；确认后双端能从所选段起播，误配可撤销，原录音摘要不变。先对同一样本记录手工耗时、需修正段数和边界误差，再决定是否上线自动建议。

## C · 有证据的局部优势，继续提高上限（3 项）

### 164 · 在给定空间内备好能从头读到尾的漫画　P1

[Mihon 的该缓存查询](https://github.com/mihonapp/mihon/blob/dbc9af0098bba6f0437e558ffac589f652867bf0/app/src/main/java/eu/kanade/tachiyomi/data/download/DownloadCache.kt#L168)以章节目录名是否命中返回布尔值；不据此断言 Mihon 其他路径不能修复缺页。本项目 [#140](reader-workflows-round-7.md#r140) 已核对末页与缺单页补取，能更具体地证明样本可离线读完，但备读量仍按话数，不按可用空间。将[旧表中未编号的 100 MB 样机](../competitor-feature-gaps.md#三个值得做样机的组合功能)收编为正式目标，**不重复计算为全新创意**。

**交付/验收：** #140 双端集成后，对完整一话、缺一页一话、体积未知一话设用户字节上限和磁盘保留量。分别展示已占、待取、未知与连续可读范围；未知体积流式计量，不能悄悄超预算；只取缺页，不自动删除唯一副本。断网后从两端读到每个标“完整”的末页，对比普通按话数备读的实际字节、完整话数和重复请求。

### 165 · Markdown 摘录发生两侧修改时，只合并认可的字段　P2

[KOReader 的内置 Markdown 导出路径](https://github.com/koreader/koreader/blob/fea6c1f716f7bc8ddb556ccbf738c3d44953c93b/plugins/exporter.koplugin/target/markdown.lua#L108)以写模式生成输出。本项目 [#094](../api/excerpt-vault.md) 的持续投递已逐条绑定修订、保护块外字节，并在本地块被改时停下；这是对**更新同一份私人笔记**更强的保护，不是对 KOReader 其他插件的评价。现在遇到冲突还缺少直接在两种改法间取舍的入口。

**交付/验收：** 给出上次成功、本机批注、目录文件三份对照，区分私人想法、标签和只读引文；允许逐字段保留或合并。Web 与 Android 文档树分别验证：两侧修改不同字段可合并，同一字段冲突须人工选，块外 BOM/换行/手写段落逐字节一致，中途断写重试不产生第二条笔记。没有可靠共同基线时只允许另存，不猜测覆盖。

### 166 · 旧章修订保留版本，能回看、选择并恢复某一版　P2

[FanFicFare 的旧章复用](https://github.com/JimmXinu/FanFicFare/blob/639a1fefbd9fbd9c04b109715f9e360620fe9369/fanficfare/adapters/base_adapter.py#L521)和[继续下载时的异常章](https://github.com/JimmXinu/FanFicFare/blob/639a1fefbd9fbd9c04b109715f9e360620fe9369/fanficfare/adapters/base_adapter.py#L573)是制书流程；本项目 [#141 的实际操作](../../android/verification/141-recent-chapters/README.md)除查出变化外，还验证了**先看差异不改缓存、主动重取后两端书签找回原句**。这条读者操作链比所引下载分支多，不是对 FanFicFare 全部能力的评价。当前缺口是第三次修订后还能明确选回第一次的正文。

**交付/验收：** 对同一章节连续发布 A→B→C；两端在离线状态打开 A/B 差异，主动恢复 A，仅此章变更。当前进度、原 B 版批注的出处和未能唯一重定位的状态均可解释；重复下载相同内容不增加新版本。分别显示来源修订、#079 用户清洗批次、#070/071 导出文件修订，三类历史不混写。提供按书保留数量/占用预览，不能无提示淘汰用户钉住的版本。

## 排期、比较口径和不立项清单

1. **P1 建议顺序：158 → 154 → 164。** 先保护现有书库，再做能复用现有 PDF 原页的检索；164 等 #140 双端集成后开始。只要一端没有取到预期结果，就在该端单列“待验”。
2. **P2**：155/161 处理资料带走，159/160 处理日常整理，162 处理漫画版式，165/166 涉及冲突与历史。优先复用现有版本身份和幂等写入，不新建用户账号服务。**P3** 的 157/163 先做小样机，评估许可证、本机声音/算力与安装包成本；不要求为了展示功能在手机内嵌大型模型。
3. 在干净的测试库、相同文件、可重复的断网/并发/重启条件下做任务对照。记录两端版本、实际输出、失败与回滚；计耗时需同机重复并标样本。无法同场运行上游时，仅报告实现路径差异，不能写“更快/更准”。
4. **已对照但不另立项：** [Calibre-Web-Automated 的目录监听/轮询](https://github.com/crocodilestick/Calibre-Web-Automated/blob/4fc2c4459965efb1b8ff43ea7849c2f47a755d9c/README.md#L110)用于补 #064 的目录变更验收；[Koodo 的存储后端](https://github.com/koodo-reader/koodo-reader/blob/ca0b18cfe49bf35a30c041083015728af548a493/README.md#L57)沿用 #065/#082；[epublifier 的网页编书](https://github.com/maoserr/epublifier/blob/d562fc9dccad2a593ed637fcf8e70d3be952fa40/README.md#L4)沿用 #147/#148；[KoHighlights 的跨书摘录导出](https://github.com/noembryo/KoHighlights/blob/d8c8cd749f8042a5465b198e6d87e94f55b919f9/README.md#L53)属于 #047/#061 的扩展验收，不能又把“导出笔记”算一项。
