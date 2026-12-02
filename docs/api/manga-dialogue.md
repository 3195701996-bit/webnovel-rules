# 漫画对白气泡

Web 从漫画阅读器的「阅读设置 → 对白气泡」进入。Android 在漫画阅读器的操作栏工具中选择「对白气泡」，纯磁盘阅读器也有同一入口。工具默认放大第一处对白并显示识别文字，可选上一处、下一处、查看整页、从此朗读或停止。黄色框标出对应文字。返回后继续读原页。

识别使用当前已经解码的整页像素。长边等比缩到 2048 以内，像素来源和原页序号沿用阅读器。本页的对白序号只存在于弹窗内。关闭、取消、跳到其他对白或应用退到后台会终止当前朗读。连续朗读须等系统报告当前对白读完才移到下一处，最后一处结束后停在本页。

## 能力与边界

| 客户端 | 识别与语言 | 声音 |
| --- | --- | --- |
| Web | 当前阅读器将图像副本发给自己的引擎。桌面或自托管引擎需有可执行的 Tesseract 及所选语言数据。可选英文、简体中文、繁体中文、横排日文。 | Web Speech 只采用浏览器报告为本机且语言匹配的声音。 |
| Android 原生 | APK 随附 ML Kit 中文文字识别模型，读取当前位图；中文、英文横排。分组排序复用本地 Python，包括服务器停止的纯磁盘入口。 | 复用系统文字转语音和音频焦点。按当前文字选择已安装的本机中文或英文声音。 |

共享分组按相邻行的位置合并文字，以识别出的分镜顺序优先。同一行有多处时跟随作品左右方向。框取的是文字区域，旁白也可能被纳入。手写字、竖排、反白、低对比或斜字的识别率有限，原图随时可查。没有可读对白时显示整页。缺语言包、读取像素受限、服务繁忙或识别失败会提示并提供重试。系统缺声音时仍可逐处查看。[Tesseract 语言与输出](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html) · [ML Kit 随包模型](https://developers.google.com/ml-kit/vision/text-recognition/v2/android)

## Web 引擎接口

`POST /api/manga/dialogue?lang=en&direction=ltr`。正文为当前页 PNG 或 JPEG，最大 4 MiB，长边不超过 2048。语言值为 `en`、`zh`、`zh-Hant`、`ja`。方向为 `ltr`、`rtl`。成功响应 `{ok:true,items:[{x,y,w,h,text}]}`，矩形相对整页归一化，空列表表示无可读文字。无效图像或参数返回 400，超限返回 413，类型错误返回 415，识别程序不可用或超时返回 503。本接口只读，不产生阅读进度或书库文件。

## 实图与回归

两端用 David Revoy《Pepper&Carrot》英文第 1 话第 2 页核对原图。上方气泡为 “ha... perfect.”，中间气泡为 “NO! Don’t even think about it.”。验收依据作者逐页对白稿，标点允许随 OCR 有差异。外部样图仅用于本地验收，截图包含原作局部和定位框。[作者发布页与对白稿](https://www.peppercarrot.com/en/webcomic/ep01_Potion-of-Flight.html) · [署名与授权](https://www.peppercarrot.com/en/about/index.html)

常规回归自行生成带对白的页图。公开实图的 SHA-256 为 `7696832a48b3cd75a2c8faef7827e0abe69cce987b28aea6a60865955f0ed803`。本机有对应样图、Chrome 本地英文声音和 Tesseract 英文数据时，通过 `WR_DIALOGUE_QA_PAGE` 指向该图，可复查真实声音的 start/end 顺序。原生设备测试使用独立 QA 包和模拟器；公开图放其私有缓存的 `pepper-p2.jpg`。英文对白用系统回调核对，中文对白在纯磁盘阅读器核对，无需外部识别服务。[共享回归](../../tests/test_manga_dialogue.py) · [浏览器回归](../../tests/test_manga_dialogue_web.py) · [Android 设备回归](../../android/app/src/androidTest/java/com/webnovel/mobile/MangaDialogueDeviceTest.kt)

固定提交 `75e77bf0` 实测，Chrome 158 与 API 35、320 dp 的 Android 均从漫画阅读器打开原页，依次读出上方和中间气泡。Chrome 收到两对真实本机声音 start/end；Android 收到第一处开始、第二处开始及本页完成，第二处仅在第一处的系统完成回调中发起。两端均读回原图和同一原页进度。手机断开移动数据与 Wi-Fi，纯磁盘入口另验横排简体中文。Chrome 也验证了简体中文；繁体、横排日文可选，实际读音和效果取决于已安装的识别包与声音。

定向 Python 与真实浏览器 19 项通过，Android 设备 3 项通过，本地单元测试 313 项通过。两端声读验收使用英文声音，简体中文验收覆盖识别、导航和返回。
