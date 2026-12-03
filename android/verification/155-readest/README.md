# 155 · EPUB 可定位批注交换

Web 从作品详情的「更多工具 → 导出划线笔记」进入。Android 从详情的「更多工具 → 导出阅读笔记」或阅读器的「书签/查找 → 本书笔记」进入「Readest 批注交换」。选择划线后保存 JSON，或选择 Readest 文件、核对逐条预览并确认导入。私人想法默认关闭，导出时需主动勾选。文件在设备和用户选择的位置之间流转。

## 兼容范围

固定使用 Readest 0.12.26 的 `readest-annotations` JSON v1，适用于本地保有原件的 EPUB。每个文件支持 1–200 条。参见 [Readest 的序列化和原文定位实现](https://github.com/readest/readest/blob/4ab251d45805db86a74c546f6a293fa0fe7dd131/apps/readest-app/src/services/annotation/providers/readest.ts) 和 [作品指纹算法](https://github.com/readest/readest/blob/4ab251d45805db86a74c546f6a293fa0fe7dd131/apps/readest-app/src/utils/md5.ts)。

| 字段 | 处理 |
| --- | --- |
| `$format, version, book.format, book.hash` | 核对格式和 EPUB 抽样 MD5。两端每次操作前还核对本地原件与导入时的整本 SHA-256。 |
| `book.title, book.author, book.metaHash, exportedAt` | 接受作品说明及导出时间。书名不能授权跨版本写入。 |
| `id, cfi, text` | 保留本机划线 ID、整本 SHA-256 和前后文摘要于 Readest 接受的字符串 ID 中。CFI 使用书脊、原始 XHTML 节点与 UTF-16 偏移；本机存原文段落和 Unicode 码点偏移。原文位置和引文均须核对。 |
| `type, style, color` | 接受高亮 annotation/highlight。黄色、绿色、蓝色直接对应，玫红对应 Readest 的 red。 |
| `note` | 导出默认空字符串。导入文件带有想法时会提示；已有划线上的私人想法不会被空值清除。颜色或想法发生冲突时保留本机记录。 |
| `createdAt, updatedAt` | 导出本机已知的创建时间，旧条目缺失时填 0。本机未单独记录编辑时间。导入提示保留本机时间。 |
| `progress, location` | Readest 导出的阅读进度只在预览中提示，导入批注不会改变阅读进度。 |

位置失效时，按引文和可用的前后文证据重新定位。若 Readest 自建划线只有外部 ID 和抽样指纹，预览会说明需人工核对版本。多个候选、版本不符、已有批注冲突、未知条目字段或不支持的样式都会逐条说明；不支持的文件级字段会拒绝整份文件。本机标签在导出时提示。书签、手绘、下划线、XPointer 和跨插图选区不在此配置内。

确认时重新检查文件、原文和已有划线，预览过期会要求重查。一批新增划线在同一事务中保存。原 EPUB 保持原样。

## 两次离线往返

专用 Android API 35 模拟器 `Reader155Exchange`、独立测试包 `com.webnovel.mobile.exchangeqa`、断网。Web 使用独立临时书库和真实 Chrome。自作的 [河口勘测 EPUB](../../app/src/androidTest/assets/exchange155/estuary.epub) 由 [draw_book.py](draw_book.py) 确定性生成，SHA-256 为 `dc5eee755e5ff7a84548757a72909237a9d109352a70e6b52db9044dc72b2d90`。使用 [Readest 官方 arm64 APK](https://github.com/readest/readest/releases/tag/v0.12.26)，APK SHA-256 为 `0f96183468d4704b4598e71e1d51944c6baf027b822669da89b38f7f788dc458`。

两轮分别从空的 Readest 书库打开原 EPUB。通过 Book Menu → Import Annotations 选入对应文件，Readest 两次均报告「Imported 2 annotations」。通过 Export Annotations → JSON (Readest) → Export 和 Android 系统保存面板取得以下回传文件。回传文件增加了 Readest 作品元数据、当前位置及进度；逐条对比验证两处 CFI、ID、引文、样式、颜色均保留。

| 发送端 | 正式入口生成的文件 | Readest 实际回传文件 | 本机复验 |
| --- | --- | --- | --- |
| Chrome | [Web 导出](web-export.json) | [Readest 回传 Web](../../app/src/androidTest/assets/exchange155/readest-return.json) | 文件选择、已有两条跳过、空批注库确认新增两条，从阅读笔记「回到原文」核对实际浏览器高亮范围。 |
| Android | [Android 导出](android-export.json) | [Readest 回传 Android](../../app/src/androidTest/assets/exchange155/android-readest-return.json) | 系统保存与打开文件面板；已有两条跳过并保留原私人想法，空批注库确认新增两条，从「回到原文」核对两章四个实际着色片段。 |

West quay 的选区跨行内斜体和两个段落，前面有非 BMP 字符。East quay 的两个段落标签紧邻，外部原件范围在句号后没有换行，本机阅读器仍按两段着色。截图可对照 [Readest 批注面板](readest-import.png)、[Chrome 原文](chrome-highlight.png) 和 [Android 原文](android-highlight.png)。

## 定向复验

- [服务与 Chrome 测试](../../../tests/test_readest_exchange.py) 核对重复、陈旧位置、唯一上下文、重复引文、同名不同完整指纹、外部字段、确认过期、默认隐私和显式附带想法。
- [Android 入口测试](../../app/src/androidTest/java/com/webnovel/mobile/ReadestExchangeUiTest.kt) 仅在上述专用模拟器和独立包名运行。测试包内含实际回传 JSON，恢复阅读页时通过返回键进入书架。
- 运行 `python -m pytest -q tests/test_readest_exchange.py tests/test_epub_import.py tests/test_novel_annotation_export.py tests/test_novel_annotations.py tests/test_annotation_export_web.py`。Android 仪器化类为 `com.webnovel.mobile.ReadestExchangeUiTest`。

2026-12-03 实测结果：上述 Python/Chrome 定向组 46 项通过，API 35 原生往返 1 项通过（24.299 秒）。请求字段检查覆盖两个新增端点，未解析请求体 0 个；客户端与服务端响应契约检查发现问题 0 个。
