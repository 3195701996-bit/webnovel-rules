# 展示截图

[项目首页](../../README.md) · [文档导航](../README.md)

下表展示 **3.0.0 已实现界面**，使用虚构书目“星海航行手记”等隔离演示数据，不含真实用户内容、账号、代理、阅读记录或设备标识。它们不是设计稿，也不代表外部源实时返回的数据。

| 文件 | 环境与内容 |
|---|---|
| [Android 浏览入口](v3-android-browse.png) | API36 专用模拟器；已发布3.0.0 APK；真实 BrowseScreen |
| [Android 小说详情](v3-android-novel.png) | 同一APK真实导航/本机引擎与演示缓存；目录120章、已下载80章 |
| [Web 桌面详情](v3-web-desktop.png) | Chrome / Playwright，1440×1000；真实隔离服务和演示缓存 |
| [Web 手机详情](v3-web-mobile.png) | 同一服务，390×844；章节查找、下载状态与整页布局 |

Android 使用显式开启的 DocumentationGalleryTest，先检查qemu身份；只在专用模拟器创建UUID演示书目，结束恢复并清理，不写用户真实书库，禁止在物理手机运行。通过真实导航打开页面后捕获已渲染的Compose根节点，避免把过渡帧当展示。Web 使用临时数据目录和任务自建服务，验证页面身份、控制台、章节精确查找及取消筛选后截图；没有部署用户电脑服务。

图片不修改业务界面，不使用真实漫画封面或用户截图。Android/网页状态条及界面数据是演示环境，不能据此推断真实性能、完整下载覆盖或全部来源可用性。

旧 [小说手机阅读截图](novel_read_mobile.png) 保留作历史参考，不作为3.0.0当前展示；设计概念图单独放在 [design/concepts](../../design/concepts/)。

## 4.0.0 开发版

| 截图 | 环境与内容 |
|---|---|
| [窄屏漫画阅读器](v4-manga-reader-390.png) | Chrome，390 像素宽。用自制校准图检查长书名、章末按钮与当前页进度条的布局。 |
| [小说逐段聚焦](v4-novel-paragraph-focus.png) | Chrome，1180 像素宽。打开自制海图测绘手册，选择长章节中的一个段落。 |
| [小说段落引用](v4-novel-paragraph-reference.png) | 桌面 Chrome 的勘误引用窗口，保存自制测绘样章中的一句原文。 |
| [桌面快捷方式](v4-android-reader-shortcuts.png) | Android API 36 系统桌面，长按独立测试包打开最近阅读或小说搜索。 |
| [按收藏自动下载新章](v4-favorite-auto-download.png) | 桌面 Chrome，1180 像素宽。自制测绘漫画的外业本已开启自动下载，等候首次检查记录目录。 |
| [漫画书目导出](v4-manga-metadata-cbz.png) | Chrome，320 像素宽。自制测绘漫画包含卷、单话与待补齐章节，可选择导出范围与阅读方向。 |
| [Android 桌面续读小组件](v4-android-reading-widget.png) | API 36 的 Pixel Launcher。默认 3×1 格显示自制测绘漫画的书名、章节和页码。 |
