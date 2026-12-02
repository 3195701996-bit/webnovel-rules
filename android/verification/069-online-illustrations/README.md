# 在线小说正文插图的下载、补采与离线导出

2026-12-02，版本 4.0.0（180），验收提交 `1717ab0e`。使用 Chrome 158.0.8127.91（1180 × 770）和独立 Android API 35 ARM64 模拟器。两端分别下载同一套自制 HTML、PNG；书名末尾的随机编号用于隔离每次运行的书库。用例会把测试书源的请求送到临时 HTTP 服务，再通过应用的正常搜索、目录、正文和图片处理流程入库。[样本书源](../../app/src/androidTest/assets/online_illustrations/plates.py)

## 两端实际操作

1. Chrome 在来源作品详情点「下载本书」。Android 从小说搜索结果点「查看详情 → 下载到书库」，再回书架的「已缓存」打开作品完整目录。第一章有两个相对地址，分别为 `../art/red/plate.png` 和 `../art/blue/plate.png`，第二张使用延迟加载属性。首次下载蓝图的请求返回 503，首章保存一图、待补一图，第二章纯文字已下载。
2. 恢复蓝图后，在「更多工具 → 补采章节插图」选择目录章号 1，再点「补采本章」。显示「本章已保存 2 处插图，待补 0 处」。Chrome 侧记录到这次只请求了蓝图；正文外配图、广告、图标、无标识图片的请求数均为零。
3. 关闭样本书源监听，Android 再关闭 Wi-Fi 和移动数据。两端打开已下载章节，读到「先看西岸。」、红灯、「再看东岸。」、蓝灯、「记录完毕。」。Chrome 对已绘制的图像取样，Android 对阅读器图像控件的截图取样，红灯为 RGB(211, 51, 61)，蓝灯为 RGB(29, 114, 189)。断开书源后直到导出完成，两端均未再尝试访问样本书源。[Chrome 阅读截图](chrome.png) · [Android 阅读截图](android.png)
4. 在「更多工具 → 导出电子书」选择 EPUB，生成预览并点「保存阅读版」。预览为「正文插图 2 处 · 图像文件 2 个」。Chrome 使用浏览器下载，Android 使用系统文件选择器保存到“下载”。重新打开两份成品，第一章的两处图片均夹在原来的文字之间，指向两张不同的 120 × 80 PNG。[Chrome 导出文件](chrome.epub) · [Android 导出文件](android.epub)

## 旧库和纯文字书

- 旧缓存的文字仍与源站一致时，可补入原文中的两个图片位置。测试逐字节保留了原有章节标题、空行和 CRLF。当本地缓存带有额外批注时，应用提示来源与本地版本不同，正文和目录逐字节保持原样。
- 全书均为纯文字时，下载和再次补采均有完整正文。导出预览统计为零处插图、零个图像文件，EPUB 中也没有图片资源。
- 损坏单张已缓存图再补采，仅重新取得该图。恢复下载的旧任务再次保存进度后，补好的两图仍在目录中。青空文库格式样章里的外字沿用文字替代，带插图标识的图片按相对地址保留。[旧库、损坏资源、无图作品及 Chrome 测试](../../../tests/test_online_illustrations.py)
- 原有本地 EPUB 封面和插图也单独回归。Android 通过系统入口导入 EPUB，生成预览，保存阅读版并检查封面和图片。[本地 EPUB 回归](../../app/src/androidTest/java/com/webnovel/mobile/TextPurifyUiTest.kt)

## 复验

- 安装项目 Python 依赖、Playwright 和 Google Chrome 后，从仓库根目录运行 `python -m pytest -o addopts='' -q -rs tests/test_online_illustrations.py tests/test_epub_import.py`。检查摘要中 Chrome 用例已执行。本次连同受影响的下载、续传、书源解析和旧书更新共通过 94 项（26.60 秒）。
- 在专用 API 35 模拟器安装 Debug APK 和对应的 Android 测试 APK。测试要求 Debug 应用 ID 后缀为 `.inboxqa`。在 Android 模块使用 Gradle 初始化脚本为 Debug 设置 `androidComponents.finalizeDsl { it.buildTypes.getByName('debug').applicationIdSuffix = '.inboxqa' }`，构建 `:app:assembleDebug :app:assembleDebugAndroidTest`。安装两份 APK 后运行下列指令。最终两项通过（46.568 秒）。[Android 在线下载与导出测试](../../app/src/androidTest/java/com/webnovel/mobile/OnlineIllustrationsDeviceTest.kt)

```sh
adb -s "$SERIAL" shell am instrument -w -e class \
  'com.webnovel.mobile.OnlineIllustrationsDeviceTest,com.webnovel.mobile.TextPurifyUiTest#importedEpubCoverAppearsInPreviewAndSavedPackage' \
  com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner
```

- 在本目录运行 `java -jar "$EPUBCHECK_JAR" --failonwarnings chrome.epub`，对 `android.epub` 重复。可用 `unzip -p chrome.epub EPUB/chapter-1.xhtml` 查看交替排列的段落和图片引用。两份成品均通过 EPUBCheck 5.3.0，零错误、零警告。两端测试书源各自编码 PNG，图片压缩后的文件长度相差 1 字节。逐张解码核对，两端红图的 9,600 个像素全部一致，蓝图的 9,600 个像素也全部一致。每份 EPUB 的图片路径与该份 PNG 的 SHA-256 相符。
