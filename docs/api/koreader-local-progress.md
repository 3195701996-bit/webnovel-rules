# 与本人的 KOReader 交换 PDF 原页

书架设置中的「与 KOReader 交换 PDF 进度」适用于本人导入的固定版式 PDF。也可从「私人阅读备份」进入。使用同一浏览器、同一书库地址，通过本机 localhost 或 HTTPS 打开。

1. 在书架导入原 PDF，在 KOReader 打开设备上的同一原件，关闭本书以写入状态。
2. 选择包含 PDF 和相邻状态目录的文件夹。例如选择设备目录 A，其中有 Atlas.pdf 和 Atlas.sdr/metadata.pdf.lua。通过 USB 复制时保留 A 的目录名称。一个目录内有多本书时，可从菜单选书。
3. 核对设备路径、原件 SHA-256 和两端原页。「使用设备原页」会更新此浏览器中该版 PDF 的续读位置。原页相同时保留书架栏位，换页时从该页首栏开始。
4. 从书架回读后，可导出较小的页码。关闭设备上的书，备份原状态文件，把下载的 metadata.pdf.lua 放回对应的 .sdr 目录，再用 KOReader 开书。之后交换请重新复制设备上的最新文件。

## 版本与进度

设备目录只在浏览器中读取。浏览器用 PDF 全文 SHA-256 找到导入时的版本。只读接口 `GET /api/reading-device/pdf/<local_pdf_全文摘要>` 重新校验书库原件，返回书名、总页数及 KOReader 的抽样 MD5。状态中的路径、页数和抽样值均须匹配。书名仅供核对。成功交换后浏览器也记住设备路径对应的全文摘要。替换设备上的同名旧版时，请给新版使用单独目录。

KOReader 的 `last_page` 是从 1 起算的顶部 PDF 原页。连续滚动时，页脚完成度可能已到 100%，而顶部仍在第 3 页。导入读取 `last_page`。导出到不同页时，同时写入目标原页和「目标页 / 总页数」作为初始完成度。KOReader 再次阅读时自行更新页脚。状态沿用所选设备原文件，书签、批注、页面裁剪与缩放等原有字段随文件保留。页内滚动距离及书架的分栏位置仅供各自阅读器使用。[KOReader 分页状态](https://github.com/koreader/koreader/blob/v2026.07.1/frontend/apps/reader/modules/readerpaging.lua) · [状态目录](https://github.com/koreader/koreader/blob/v2026.07.1/frontend/docsettings.lua) · [抽样摘要](https://github.com/koreader/koreader/blob/v2026.07.1/frontend/util.lua)

导出会写入 `webnovel_pdf_sha256` 与 `webnovel_exchange_id` 两个额外的字符串字段。已实测 KOReader 重新保存后仍保留两者。浏览器按版记住上次选用的原页、交换标记和最近 32 个淘汰的文件摘要。两端分别翻到了不同的新页、标记过时，或发现已淘汰副本时，界面要求再次确认方向。预览后书架位置或所选文件发生变化，当前操作终止。文件修改时间不参与排序。首次配对、清除浏览器记录或遇到未见过的旧副本时，无法确定先后，需本人核对。经 USB 复制后，浏览器只能核对所选副本，放回设备前仍须确认书已关闭且设备没有更新的记录。

## 实测范围

- 官方 KOReader Android ARM64 v2026.07.1、独立 Android API 35 模拟器（飞行模式）与本机 Chrome。两份自制六页图册文件名均为 Atlas.pdf，内嵌书名相同。A、B 版本的图文、全文 SHA-256 及抽样 MD5 均不同。[KOReader 官方发布](https://github.com/koreader/koreader/releases/tag/v2026.07.1)
- 设备 A 第 3 页导入书架，书架回读到第 2 页并导出，KOReader 重开并自行保存第 2 页。第二轮书架回读到第 1 页，KOReader 冷启动接读后翻到第 3 页；同时书架单独翻到第 2 页。取消冲突保留书架第 2 页，确认采用设备位置后书架显示第 3 页。重放早先真实设备文件须重新确认。B 版状态在交换前后逐字节一致。
- B 首次生成的状态曾含 A 的抽样值，与 B 原件不符。该样本被拒绝；在隔离设备备份旧状态后，KOReader 冷启动重新生成了匹配 B 的文件。合成原件及设备实际写出的两种 B 状态保存在 tests/fixtures/koreader088。浏览器端到端回归见 tests/test_koreader_exchange.py，状态兼容回归见 tests/js/koreader_state.test.js。
- 本次支持书旁 .sdr 模式、UTF-8 数据表、128 MiB 以内的 PDF 与 8 MiB 以内的状态文件。KOReader 集中保存的状态需先切换到书旁模式并保存；含重新嵌入的批注等导致原 PDF 字节变化时，需核对新版本。EPUB、TXT 的流式位置、Kobo 原生数据库、Android 书库自身的原生 PDF 栏位，以及实体墨水屏和 USB/MTP 操作均未纳入本次验收。
