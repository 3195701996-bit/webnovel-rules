# 062：当前集成版逐格式入库与冷启动

2026-12-11，以 `5f23dba8` 的生产代码复验，后续仅新增本项测试和自制样本。Android 主包沿用本轮 RSS 修复时的独立 `.inboxqa` 构建，构建时父提交为 `420e4a3d` 且工作区含后来提交的 RSS 修复与用户计划文件；并非干净的正式发布包。[实际安装工件](candidate-artifacts.json)记录主包和测试包摘要，不混用历史 APK。

## 同一组原件

[样本摘要](samples.json)列出完整路径、字节数与 SHA-256：GB18030 TXT「测站手记」、EPUB 3「沿岸观测图记」、既有自制双栏 PDF。TXT 和 EPUB 均有「第一章 北岸」「第二章 南岸」；EPUB 第二章带一张 80×40 的岸标图。PDF 有两个物理页。

| 核对 | 实际结果 |
| --- | --- |
| [Chrome](web.txt) | 三种格式分别在 360 / 1180 CSS px 导入，6 项通过。真实文件输入、书架入口和目录选章；关闭 Chrome 全进程后用同一磁盘 profile 重启，再从原书架续读。TXT / EPUB 在第二章，PDF 在第二页且实际颜色匹配。自托管服务持续运行，不将此项称作服务器重启。无页面运行时异常或非本地请求，无横向溢出。Browser 插件未提供，使用已有 Chrome / Playwright。 |
| [Android 导入与阅读](android-seed.txt) | ReaderPdf151 API 35，系统文件选择器依次选取三种原件，正文目录顺序正确。TXT / EPUB 实际打开第二章，PDF 调至第二页并检查页图像素。1 项包含三格式的流程通过。 |
| [Android 离线新进程](android-cold.txt) | 强停测试包后在飞行模式、Wi-Fi 关闭时启动新进程，从已缓存书架依次进入三本书。按续读按钮回到原第二章／页；逐字节比对所有原件，EPUB 插图实际解码 80×40。1 项通过。 |
| [进程号](android-summary.txt) | 导入进程 3840，冷启动进程 4107；不是只重建 Activity。 |
| [其他格式和异常回归](python-related.txt) | 26 项通过：TXT 三种编码、并发导入与坏编码，EPUB 2/3 的目录、锚点、插图与拒绝坏包，PDF 原件、边界、进度和恢复。与上述 6 项分开统计。 |
| [不支持格式](unsupported.txt) | MOBI 返回 400，提示支持 TXT、EPUB、PDF，没有发布半本书。 |
| [仪器测试构建](build-test.txt) | 成功后才更新测试包；没有在新测试构建失败时安装旧产物。 |

本轮最初的测试夹具有四类错误，修正后重跑上述完整流程：进入根界面之前发送返回键、把详情的顶层 name 错当作 book.name、读取被 Chrome inspector 淘汰的上传响应体以及未先唤出沉浸工具栏。没有因此修改产品行为、放宽续读位置或跳过格式。截图已逐张核对文本和 PDF 实际画面。

第 062 项以[明确支持的格式](../../../docs/api/local-novel-import.md)记录范围，不能由「等书」推断 MOBI、AZW、DOCX 或所有加密文件均已支持。全项目回归和发布门仍另行保留。

## 复跑

Web 运行 `tests/test_local_formats_cold.py`；Android 只允许 `.inboxqa` 且 AVD 名为 ReaderPdf151。对同次构建先以 `-e formatsCold seed` 运行 `com.webnovel.mobile.LocalFormatColdDeviceTest`，确认通过后强停应用、关闭该模拟器外部网络，再以 `-e formatsCold verify` 运行同一测试。三种原件与样本书不应在两个阶段之间移除。完成后移除本轮生成的 `format062-*` DocumentsUI 文档与 QA 包，关闭自有模拟器；不操作日常手机数据。

![Android EPUB 离线续读](format062-epub-verify.png)

![Web 窄屏 EPUB 冷启动](web-epub-360-cold.png)

![Web PDF 第二页](web-pdf-1180-cold.png)
