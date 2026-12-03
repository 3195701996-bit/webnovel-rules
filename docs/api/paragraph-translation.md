# 单书段落原译对照（054）

Web 在小说阅读器的「阅读设置 → 原译对照」打开；Android 在原生小说阅读器的「目录 → 原译对照」打开。先选原文语言和译文语言，再开始翻译。章节选择器只列出本书已下载且地址唯一的章节。每组最多八段，左右两列逐段对应。「返回原文」回到进入对照前的章节和位置。

| 原文 | 译文 | 首次安装量 |
|---|---|---|
| 英语 | 简体中文 | 约 52 MB |
| 英语 | 法语 | 约 26 MB |
| 中文 | 英语 | 约 55 MB |
| 中文 | 法语 | 使用中英、英法两包，经英语中转，共约 80 MB |

## 模型、正文与位置

读者点「下载语言包并翻译」后，书库服务向 Mozilla 的模型分发地址请求固定文件。安装器核对字节数和 SHA-256 后原子发布到当前数据目录的 `translation-models/`。本机或站点所有者可安装。多个方向共用已安装的文件，重试会复用校验通过的部分。Android 的书库和语言包在应用私有目录内。Web 从本机或自己连接的书库读取章节和语言包，Android 从应用内回环服务读取。

两端使用同一个 Bergamot WebAssembly worker。原文与译文仅在阅读页面和 worker 内存中配对，离开后释放。普通模式只在当前浏览器来源下按书保存语言选择，无痕模式跳过此项。模型安装接口只接受方向标识。机器翻译可能误译，原段始终可查。[运行时与许可证](../../static/vendor/bergamot/NOTICE.md) · [固定模型清单](../../engine/translation_models.json)

每条对应关系按书、章节 URL、正文修订摘要、从零起算的原段号定位。插图保留段位并跳过推理。原书内容和进度沿用阅读器接口，对照内切章独立于原书进度。若原章节已修订，对照页提示回到原文重新定位。

## 复用与验收

其他阅读表面可以使用 `modelPairs(from, to)` 获取直接或中转语言包，创建 `LocalTranslator` 后调用 `prepare`、`translate`，退出时调用 `close`。结果数组与传入的文本数组顺序一致。漫画 OCR 的区域坐标、译文回填及开关属于 #031 的后续工作。[共享翻译接口](../../static/js/local_translation.js)

Web 真实模型测试可将 `WR_TRANSLATION_MODEL_DIR` 指向已安装语言包目录，运行 `tests/test_paragraph_translation.py`；英语原文用例需要英中和英法两包。Android 用例在安装相同语言包的测试设备上设置 instrumentation 参数 `-e translationModels installed`，运行 `NovelTranslationDeviceTest`。在空语言包目录的测试设备上，可传 `-e translationModels download` 走首次手动安装流程。[Web 交互用例](../../tests/test_paragraph_translation.py) · [Android 交互用例](../../android/app/src/androidTest/java/com/webnovel/mobile/NovelTranslationDeviceTest.kt)
