# 窄屏双栏 PDF 阅读验收

从书架选择个人 PDF，打开后默认显示原页。点击「双栏阅读」，每步依次显示左上、左下、右上、右下。右下的下一步进入次页左上。遇到跨栏图时点「查看整页」，再点「返回原栏」。若想继续逐页翻，在整页预览中选择「整页翻页」。

第 062 项的文件选择、按内容去重和原件保存路径现在也接受 PDF。显示位置沿用漫画固定版面阅读器的原页定位，整页及栏位均对同一张原页做等比取景。Android 使用系统 PdfRenderer，桌面使用 pypdfium2。每次只渲染所读原页。支持无需输入密码的本地 PDF，上限 128 MiB、4,096 页，显示图最长边 1,800 像素。双栏模式适用于左右等宽、从左向右的排版。复杂杂志的自动栏序与文字重排在本项范围之外。

## 端到端证据

自制样本为两张 400 × 600 点的矢量 PDF 原页。每页四个区域的底色和文字可区分，两页使用不同的配色。水深折线从左栏延伸到右栏，在中缝也有测点。[测试原件](../../app/src/androidTest/assets/pdf151/two-columns.pdf)

| 场景 | 窄屏 Chrome | Android 竖屏 |
|---|---|---|
| 从书架打开 | Chrome 158，360 × 760 CSS 像素。经文件选择器导入，再点「打开作品」。 | Android 15 / API 35 专用模拟器，720 × 1,400 像素、360 dp 宽。经书架和系统文件选择器导入。 |
| 前进、后退 | 点击走过全部八栏，再用左方向键跨页退回第一页右上。逐步取屏幕像素核对，首尾按键禁用。 | 八栏依序前进，点「上一步」跨页返回，每步核对界面和屏幕像素，首尾按键禁用。 |
| 跨栏图 | 临时整页显示测线左右边缘和三个金色测点，点「返回原栏」回第一页右上。 | 在同一原页和同一栏位执行相同操作，对完整图表取色。 |
| 再次打开 | 退回「已下载」，从书卡「阅读」重开，回到第一页右上。 | 飞行模式下删除文件选择器的测试副本。从书架重开、重建 Activity，均显示已导入原件的第一页右上。 |

[Web 整页](web-whole.png) · [Web 返回右上栏](web-column.png) · [Android 整页](android-whole.png) · [Android 返回右上栏](android-column.png)

## 可重放的定向测试

- `tests/test_pdf_columns.py` 包含文件选择、错误文件拒绝、重复导入、原件字节、越界页码和真实 Chrome 画面核对。与本地书导入、CBZ 拼接、CBR 和漫画分镜视口回归合跑，27 项通过。[Web 与共享测试](../../../tests/test_pdf_columns.py)
- `com.webnovel.mobile.PdfColumnDeviceTest#openFromPickerFollowColumnsInspectChartAndReopen` 使用专用包名和模拟器名，系统报告飞行模式开启、默认网络为空。安装调试包和测试包后，从系统文件选择器完成操作。测试包来自干净的功能提交 `48639c8a`。最终运行耗时 5.747 秒，结果为 `OK (1 test)`。[原生测试](../../app/src/androidTest/java/com/webnovel/mobile/PdfColumnDeviceTest.kt)
- `manga_catalog.test.js`、请求契约和响应契约核对通过。另跑的 `audit_frontend_remaining.test.js` 在漫画图片加载回调报 `reserveShown is not defined`。加入 #151 前的独立基线复现了相同报错。
