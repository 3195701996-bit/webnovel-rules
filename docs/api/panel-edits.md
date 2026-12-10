# 本地漫画分镜校订

在 Web 的本地 CBZ 阅读器打开「阅读设置 → 校正本页分镜」。Android 从「操作栏布局」进入。选中画格后，原页预览会标出其位置。可以沿上下或左右拆分、调节分割比例，或把选中的格子提前、推后一位。保存本页后可继续校正其他页。「导出全书校订副本」生成带 ACBF 的 CBZ，在书库中重新打开这份副本即可按校订顺序逐格阅读。

每页可保存 1 至 64 个矩形画格。没有识别到分界时以整页起步。已有出版者分镜的书会给出提示。原书已有 ACBF 对白但没有分镜时，保留对白、注释和原文档的图片绑定，仅向能唯一对应的页追加校订。书内页标随原图保留，原版上的个人书签仍指向原版。

## 接口

- `GET /api/manga/local_cbz/<comic_id>/chapter/<chapter_id>/panel-edit/<page>?direction=ltr` 按从 1 开始的原页页码读取宽高、顺序及版本凭据。每格为按 EXIF 旋正后的整数像素边界，依次为左、上、右、下。阅读方向接受 `ltr` 和 `rtl`，影响初次识别的顺序。
- 同一地址的 `PUT` 接收 `revision` 和 `frames`。版本凭据关联原书摘要、章节、原图摘要、页码和当前顺序。另一窗口已保存了不同结果时返回 409，重新打开后可以核对。
- `GET /api/manga/local_cbz/<comic_id>/panel-edits.cbz` 校验导入归档及已校订的对应页，然后返回附件。Web 交给浏览器下载管理器，Android 通过系统文件选择器保存。

## 互读验证

2026 年 12 月 10 日，用同一份自制海港色块样书验收。第一行有两个相邻场景，中间没有白色分隔，自动识别为一格。先左右拆开，再调整为紫色在前、赭色在后，最后整页有五格。

| 副本及读端 | 实际检查 |
| --- | --- |
| Chrome 导出 → ACBF Viewer | 副本通过官方 ACBF 1.1 XSD。在独立 GTK 阅读窗口调用逐格缩放及前进操作，显示图像的五个中心像素依次为紫、赭、蓝绿、绿、粉。macOS 测试启动器指定了系统字体目录。 |
| Chrome 导出 → Android | API 35 的离线书库阅读器导入副本，在五个逐格画面采样，颜色和顺序逐一相符。 |
| Android 导出 → Chrome | 在 Android 原生阅读器拆格和调序，通过系统文件选择器保存，取回实际文件，从 Web 书库导入并逐格核对五个画面。 |
| 原件与书签 | 比对原书摘要、原始 ZIP 成员字节、归档注释、ComicInfo 页标及原书私人书签。另测单页、多页、重复保存、旧版次凭据、越界坐标、已有出版者分镜和保留原对白。 |

外部阅读器采用 [ACBF Viewer a77484a](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF-Viewer/tree/a77484ab45cba6da29efa974b180cdf95a79b48e)，格式校验采用 [ACBF 1.1 XSD](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF/blob/e033e004e2897fe20ad09cbd649a8ba1d6b38d09/XML%20Schema/acbf-1.1.xsd)。

常规回归见[引擎用例](../../tests/test_panel_edits.py)与[Chrome 用例](../../tests/test_panel_edits_web.py)。跨端复跑时，把 Chrome 用例生成的原件和下载副本分别命名为 `plain-panels.cbz` 与 `web-panels.cbz`，放入隔离测试包的 `files` 目录。在 Android 运行 [PanelExchangeDeviceTest](../../android/app/src/androidTest/java/com/webnovel/mobile/PanelExchangeDeviceTest.kt)，向 instrumentation 传入 `-e panelExchange 1`。将系统下载目录中新生成的 CBZ 的主机路径赋给 `PANEL_ANDROID_CBZ`，再运行 Chrome 用例即可验证反向互读。
