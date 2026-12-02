# Android 漫画逐格导读验收

应用提交 `6e790d672636ae682097c6df5d6023c3018c33c2` 包含 Android 导读实现 `95bece51` 和共享识别修订 `da47453b`。从已安装构建对应的 APK 读出 `dirty=clean`、4.0.0 / 180。设备为专用 Android 15 / API 35 arm64 模拟器 `ReaderPanels029`，应用使用 `.panels029qa` 后缀。验收期间关闭 Wi-Fi 和移动数据。

## 已验行为

| 场景 | 读回结果 |
| --- | --- |
| 三张实图与阅读方向 | 从原生阅读器的 Coil 解码结果生成缩略图，交给应用内的 HTTP 服务。Python 上方一格、下方三格，Mom 横排四格，第二格无边框。Compiling 返回空数组，显示整页。取屏幕画格缩成 64 × 64 像素，两种方向各读九个画面。左开九个画面各不相同，右开只在同一行反序。 |
| 逐格和跨页 | 合成彩页按蓝、红色中心像素验证右开顺序。触摸横扫、按钮与 Page Down 可以换格。从后一页返回前页会落到前页最后一格。原书第 1、3 页稀疏缓存的夹具只记录到这两次页图请求，同页换格只提交一次识别。 |
| 异步与进度 | 阻塞第 1 页识别，连翻到第 3 页后再释放旧响应，第 3 页仍显示整页。系统返回后，进度显示原第 3 页。另一次阻塞第 3 页的图像传输，在解码前返回，停留第 1 页，历史中没有第 3 页写入。 |
| 纯磁盘入口 | 读取本机目录的右开元数据，由同一识别函数处理当前位图，不依赖 HTTP 端点。返回整页后，读回磁盘游标为第 2 页。重开导读仍显示第 2 页，上一格能回到第 1 页最后一格。 |
| 窗口与操作 | 窄屏为 720 × 1500 像素、360 dpi（320 dp 宽），宽屏为 1800 × 1400 像素、280 dpi（约 1029 dp 宽）。两种窗口分别走过全部五个设备用例。宽屏实图启用双页并排底图，导读始终显示当前单格。单幅提示、翻格按钮和返回入口位于实际窗口内。 |

初版宽屏底部按钮超出可见窗口，最终提交按阅读器窗口限制原生弹窗。最终 APK 的窄屏与宽屏各通过 5 项，快捷键、单手工具栏和离线章节组合通过 10 项。JVM 309 项、共享识别 8 项通过，均无跳过。[设备用例和逐项结果](device-run.txt)

## 复验入口

在专用 `ReaderPanels029` 模拟器安装带 `.panels029qa` 后缀的 debug 和 androidTest APK。将 QA 三张样页放入该包私有的 `cache/panels029/{python,mom,compiling}.png`。用例在临时作品目录创建实际页图，结束时清理。原作文件由验收环境提供。测试名和样页来源见[原生设备用例](../../app/src/androidTest/java/com/webnovel/mobile/MangaPanelGuideDeviceTest.kt)和[共享接口说明](../../../docs/api/guided-panels.md)。

```sh
adb -s "$SERIAL" shell am instrument -w -r \
  -e class com.webnovel.mobile.MangaPanelGuideDeviceTest \
  com.webnovel.mobile.panels029qa.test/androidx.test.runner.AndroidJUnitRunner
```

若需要合成页截图，增加 `-e capture true`，从该包的 `cache/guide-rtl.png`、`cache/guide-full-page.png` 读取。确认仪器结果末尾为 `OK (5 tests)` 且五项分别返回状态 0。
