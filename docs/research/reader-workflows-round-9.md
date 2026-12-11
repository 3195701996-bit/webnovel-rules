# 第九轮：个人书库新增开发目标 167–171

2026-12-02，开发基线 `feature/reader-4.0.0@fcf5a3c0`。本轮新增 5 项，状态均为**已登记、待排期**；下文是验收设计，不是测试通过记录。不改 4.0.0 原 130 项验收范围，不要求自动同步或新设账号。

[开发主计划](../4.0.0-development.md) · [历轮总表](../competitor-feature-gaps.md) · [上一轮 154–166](reader-workflows-round-8.md) · [本轮查询与局限](github-reader-round-9.md) · [614 个仓库名录](github-reader-round-9.tsv)

16 组检索取回 624 条命中，按数字 ID 得 614 个仓库，与前两张表比对后新增 519 条线索。搜索表中的固定提交取文是初筛，下文另外定向读了上游实现；补读项目不计作额外搜索命中。证据只证明所引路径，不代表跑过上游软件。没有同设备跑分或准确率比较。

## A · 目前缺少的读者操作

### 167 · 按出版者给的画格顺序阅读，并切换书内对白语言　P2

**依据。** [ACBF-Viewer 的页内读取代码](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF-Viewer/blob/a77484ab45cba6da29efa974b180cdf95a79b48e/src/acbfdocument.py#L300-L340)按 XML 顺序取 `frame` 的多边形顶点，并按 `text-layer` 的 `lang` 选 `text-area`。本项目 [#029](../api/guided-panels.md) 从像素推断行与格，[#030](../api/manga-dialogue.md) 从图中识字；#031 生成翻译、#144 选择发布译组，都不是选用同一文件自带的另一种文字。这里的交付物是**读入已有数据**，不要求制作分镜。

**验收。** 在 Web 与 Android 离线导入同一份自制 ACBF 漫画包：让出版者指定的三格次序故意不同于从上到下的顺序，第二页附两层语言。双端逐格核对画面及顺序，页内切换语言后应保留原页、原格，显示所选层的原句；不调用 OCR、翻译服务或外部资源。缺语言层时保留原图并说明；单页分镜无效时可退回整页，不能导致整书打不开。不得改写原包。

### 168 · 从连载音频订阅选一集，保存后断网续听　P2

**依据。** Audiobookshelf 从发布者的 enclosure URL [创建分集下载](https://github.com/advplyr/audiobookshelf/blob/69fa8d08d402f74ede43e1df5a48667a715b1371/server/objects/PodcastEpisodeDownload.js#L107)，并在[分集记录](https://github.com/advplyr/audiobookshelf/blob/69fa8d08d402f74ede43e1df5a48667a715b1371/server/models/PodcastEpisode.js#L61)关联附件、音频文件与可选 GUID。本项目 [RSS 解析](../../engine/rss.py)的条目保存标题、正文、链接等字段；[#127](../api/audiobooks.md) 从已选本地 MP3/M4B 入架。#159 补文章全文、#157 生成新音频，与保存出版者提供的录音均不同。

**验收。** 两端订阅同一测试源，含纯文字、受支持音频附件、失效附件各一期。只打开订阅列表时音频请求数为零；选中一集才显示预计大小并取件，未知大小也受用户预算限制。下载完成后断网、杀进程重开，能按原分集和原时刻续听；刷新同一 GUID 不生成第二集，音频被替换时提示差异、保留原副本与听读进度供选择。失败仅影响该附件，旧摘要仍可读；阅读摘要不能把一集标作已听完。只针对读者有权获取的媒体，不上传私人订阅地址。

## B · 已有相关功能，但少一个具体步骤或输出

### 169 · 打开 DAISY 2.02 有声书，按篇、章、节跳到原录音　P2

**依据。** Thorium 的 [NCC 转目录代码](https://github.com/edrlab/thorium-reader/blob/4bcbaf504474cef81feaf462521f2cbd3e525490/src/r2-xxx-js/r2-shared-js/parser/daisy-convert-ncc-to-opf-ncx.ts#L290-L338)读标题层级和指向 SMIL 的链接，构造有次序与嵌套关系的导航节点。本项目 [#052](../api/epub-narration.md) 已能按 EPUB 的正文锚点播放 SMIL 片段，[#127](../api/audiobooks.md) 能读单文件音轨章标；前者依赖 EPUB 的出版结构，后者没有 `ncc.html` 层级目录。新增的是**导入现成讲话书并依目录听**，不是合成语音或自动对齐。</n
**验收。** 导入自有、无 DRM 的 DAISY 2.02 ZIP：用无逐句正文、含三级标题、两段同名小节和跨音轨的样本。Web 键盘与 Android 读屏分别从章下选中第二个同名小节，以实际播放片段而非文件名验证命中；退出重开仍是该节点和听到的时刻。损坏一个 SMIL 片段应点名不可播放的节点，其他章节仍可听；包外引用不加载。两端保留原件，不声称支持 DAISY 的所有版本。

### 170 · 恢复收听时按停顿时间回听，不退过当前章首　P2，建议本轮先做

**依据。** BookPlayer 的[回听实现](https://github.com/TortugaPower/BookPlayer/blob/50b7e7d1b8cb53113f976234428faed41c1c1783/Shared/Player/PlayerManager.swift#L1549-L1576)按离上次播放的时间计算回退量，并以停顿时长和本章已播时长为上限；[上游回归](https://github.com/TortugaPower/BookPlayer/blob/50b7e7d1b8cb53113f976234428faed41c1c1783/BookPlayerTests/PlayerManagerCharacterizationTests.swift#L475)覆盖靠近章首恢复。我们已有[书级播放时刻、章标、倍速、并发修订保护](../api/audiobooks.md)和 [Android 定位/保存](../../android/app/src/main/java/com/webnovel/mobile/AudiobookPlayer.kt)，但“去上次停点”与“从上一句话附近重新听起”不是同一体验。不做句边界识别承诺。

**验收。** Web、Android 用同一带章标的 M4B 固定时钟对照：短暂停和长暂停分别恢复，后者回退不小于前者，两者均不超过用户设定上限或本章开头；裸 MP3 不早于文件起点。默认保持原有精确续听；启用后也只在用户播放时生效，打开书或手动拖到指定时间再播放不擅自挪动。连续点播放、重连和过期会话不得叠加回退。比较实际解码时刻，而不只断言按钮文字。

## C · 已有可证明的局部优势，仍需让结果可带走

### 171 · 在没有出版者分镜的漫画上校正画格，把校订导成可交换副本　P3，依赖 167

**依据。** 对无 `frame` 的页，[ACBF-Viewer 的该读取函数](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF-Viewer/blob/a77484ab45cba6da29efa974b180cdf95a79b48e/src/acbfdocument.py#L300-L340)没有框可返回；这不代表该项目所有入口都缺自动识别。本项目 [#029](../api/guided-panels.md) 已能从没有分镜元数据的图推断画格，且有 [Android 断网实图、整页回退和原页进度记录](../../android/verification/029-guided-panels/README.md)。这是对**无标记图起步**这一步的局部优势。相反，[ACBF-Editor 的保存实现](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF-Editor/blob/b1941df35ab79b155eebf8b1d9c56171049c2d3e/src/frames_editor.py#L1501-L1529)按编辑器列表顺序写回坐标；本项目的推断结果目前不能按这一方式校正并带给别的阅读器。#167 是消费已有分镜，#074 是书目元数据，均不能验收这份**可交换的个人校订副本**。

**验收。** 同一无分镜 CBZ 中特意放一处误合并与一处错序。由读者从识别结果拆格、调序，导出新 ACBF 副本；桌面 Web 产出的副本至少在一个独立 ACBF 阅读器和 Android 端逐格对照，Android 产生的校订重导回 Web 也能读出相同顺序。原图、原书归档摘要、页书签不变；已有出版者分镜时不得默默覆盖，版次不对应时提示重新绑定。先验证无损往返，再考虑批量编辑。

## 哪些方向不再分配新编号

| 方向 | 处理与原因 |
|---|---|
| OPDS 检索、分页、逐页取图 | [#084 原验收](../4.0.0-development.md#公共书目取书)已覆盖检索和分页。[原有 PSE 补验](../source-and-project-audit.md#从远程书库选文章和跨系列书单补充的验收)仍是无整包链接、直接跳末页、断网缺页三种；可对照 [Komga 的逐页模板与总页数](https://github.com/gotson/komga/blob/7d089308e120b39adcb6aca1a50f19bb41494a76/komga/src/main/kotlin/org/gotson/komga/interfaces/api/opds/v1/OpdsController.kt#L752)。不是宣称 PSE 已通过。 |
| fork 的 OCR、画内翻译、私库连接与设备进度 | [Yakuyomi 与 docho 的对照](github-reader-round-9.md#fork-核对上游是谁差多少)分别作 #030/#031、#086/#088 的兼容性线索。品牌、提供商或提交数不同，不产生新目标。 |
| 跨版漫画页码手动校准、单文件便携阅读归档 | 未取得足够证据把前者与 #021/#129 的迁移验收、后者与 #082 的单书转移明确拉开。不编号，不把“没验证到”写成“别人都没有”。 |

**排期建议。** 这五项不替换上一轮 P1。若只给本轮一个小迭代，先选 #170：两端已有播放器，同一 M4B 就能验证收益与回归。格式方向先做 #167 只读样本，再评估 #171 的编辑与互操作；#168 与 #169 可独立排期。只有双端实际操作与产物验收后，才能更新相应状态。