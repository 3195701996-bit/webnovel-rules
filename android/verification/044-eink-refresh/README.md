# 044 · 漫画阅读中的墨水屏整屏刷新

Android 的「图像设置 → 墨水屏整屏刷新」使用设备级偏好，默认关闭。可选每次换章，或每翻 1–99 页。进入一本书、重新打开阅读器或更改策略时，首个实际显示的页位建立计数起点。每三页指从这个起点完成三次换页，向前、向后或跳页各算一次。横向双页以一次换屏计，逐格导读只在换到另一张原页时计数。

在线漫画、本机目录、跨书清单复用普通阅读器。纯离线文件阅读器单独接入。两者均在当前窗口取得焦点、阅读器处于前台且目标图已解码显示后计数。预取、坏图、滑块预览和同一页重新绘制均不计数。Web 漫画阅读器在「图像显示」说明浏览器无法请求硬件全刷。

## 厂商接口与发布边界

MobiScribe eNote SDK 2.0 文档给出了平台 `android.view.View` 的公开扩展 `invalidate(int)`。本项目 APK 要求 Android 7.0（API 24）及以上、arm64-v8a；厂商文档中的 Android 4.4 示例设备不在安装范围内。实际兼容性还取决于固件是否向普通应用暴露该接口。本次核对了厂商随 SDK 发布的签名包，GC16 波形值为 2，整屏标志为 32。应用在默认内置显示上检测公开方法及两个公开整数常量，在主线程对已附着、显示中且有焦点的窗口根视图提交两个标志的按位或。固件调用异常会停用本次阅读的全刷。该方法返回 `void`，没有面板刷新完成回执。[厂商接口说明](https://github.com/webpad/eNote-SDK/blob/c239692913ae2681331bcecb7f7b73173184b6e5/README.md#e-ink-refresh-library) · [厂商签名包](https://github.com/webpad/eNote-SDK/blob/c239692913ae2681331bcecb7f7b73173184b6e5/ntx_android_view_classes.jar)

签名包 SHA-256 为 `c35c095da4da2f7980347af8b89c37104674eecb9e1401db6887e92072e56072`。厂商公开仓库未列出允许再分发该 JAR 的许可证。本项目独立编写调用代码，仅在本机解析固件公开接口。APK 不含厂商 JAR、示例源码或特权权限。BOOX 文档另有基于其 SDK 的 GC 调用，本实现不据此宣称 BOOX 机型兼容。[MobiScribe SDK 目录](https://github.com/webpad/eNote-SDK/tree/c239692913ae2681331bcecb7f7b73173184b6e5) · [BOOX 接口说明](https://github.com/onyx-intl/OnyxAndroidDemo/blob/master/doc/EPD-Screen-Update.md)

## 验收与实机余项

- Web 选择器为 `tests/test_manga_eink_refresh_web.py`；既有图像设置回归在 `tests/test_manga_image_settings_web.py`。使用隔离书库、自绘漫画和桌面 Chrome，8 项通过，包括 320 像素宽视口。
- Android 选择器为 `com.webnovel.mobile.MangaEinkRefreshDeviceTest`。测试使用独立的 Android 15 AVD `ReaderEinkPolicy`，调试包后缀为 `.einkqa`。标准 Android 的能力检查使用真实平台类。策略用例使用自绘 JPEG、实际阅读器和记录调用的测试替身；签名用例单独检查传给公开方法的标志。6 项均通过，覆盖普通设备、公开签名、第三次实际翻页、坏页恢复、离线换章、逐格跨页和调用拒绝。
- 实体墨水屏的机型、固件和残影均未验。实机复核时应记录机型与固件，在同一组高对比度漫画页上分别选「每翻 3 页」与「每次换章」，观察第三次换页、前两次换页、章内翻页和换章后的面板表现，并核对关闭策略后的表现。
