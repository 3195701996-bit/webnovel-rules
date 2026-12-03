# EPUB 成品的插图说明检查

在作品详情的「导出电子书」中选择 EPUB，生成预览后点「检查 EPUB 成品」。Web 和 Android 会检查这次导出的 XHTML。结构错误会阻止保存。插图告警和待人工核对的说明分别列出，可以点开出问题的原章节；遇到目录或正文变动，需要重新预览。

- 没有可读说明、或说明只有「插图」「图片」等通用词时，报告会给出告警。
- 有具体说明时，可以对照原图核对文字是否准确。明确标为装饰的空说明、隐藏的装饰内容可跳过。[W3C 装饰图说明](https://www.w3.org/WAI/tutorials/images/decorative/)
- 无法解析的文档会降低检查覆盖范围。此项检查覆盖插图的文字说明；键盘操作、阅读顺序、颜色对比和全书的无障碍符合性仍须另行评价。

## 交叉验证

同一份自制《港口测绘手记》含一张仅有通用说明的潮位图、一张有具体说明的图、一张装饰纹样。Chrome 和断网 Android 均可从告警进入「港口水位」并读到对应正文。Android 使用嵌入引擎和原生书籍详情。

| 成品样本 | 本项目 | Ace by DAISY 1.4.6 |
| --- | --- | --- |
| 潮位图的文字为「插图」 | 通用说明告警，可回原章 | 该图通过 image-alt 规则 |
| 从同一成品中移除潮位图的 alt 属性 | 缺少说明告警 | 第一章出现 image-alt 问题 |
| 岸线图有具体说明，纹样使用空 alt | 岸线说明待核对，纹样跳过 | 两章均无图片告警 |

首次运行 Ace 还在目录和包元数据中发现七项问题。修正后，导出的阅读版标记目录角色、书籍语言、实际使用的文字／图像阅读方式和目录功能；未知的潜在危害按 unknown 写入。对同一三章成品复跑 Ace，报告为零项；只移除潮位图 alt 后，报告为一项，定位到第一章的 image-alt。此结果仅对应样书和本次自动检查。[Ace by DAISY](https://github.com/daisy/ace) · [DAISY 阅读方式说明](https://kb.daisy.org/publishing/docs/metadata/schema.org/accessModeSufficient.html) · [潜在危害声明](https://kb.daisy.org/publishing/docs/metadata/schema.org/accessibilityHazard.html)

两端共用[样书生成器](../../android/app/src/androidTest/assets/epub_accessibility/harbor.py)。可复跑[共享引擎及 Chrome 检查](../../tests/test_epub_image_audit.py)和[Android 离线回章检查](../../android/app/src/androidTest/java/com/webnovel/mobile/EpubImageAuditDeviceTest.kt)。
