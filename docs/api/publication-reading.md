# 出版排版、脚注与朗读

导入 EPUB 后，Web 在小说阅读设置里提供「出版排版与脚注」，Android 在阅读器目录中提供同一入口。打开的是读者正在阅读的章节。普通阅读和出版排版共用已留存的原件，可以离线打开。阅读器保留正文中的注音、斜体、表格、插图和支持的字号、行距、对齐及响应式样式。

同一条脚注可以被多个段落引用。点注号后，从脚注返回会恢复实际点击的注号、键盘焦点和它在屏幕中的位置。目标在隐藏旁注里时，只展开通往目标的内容。原件丢失、版本变化或锚点重名会显示原因，保留当前页面供重试。实际范围见[共享 EPUB 用例](../../tests/test_publisher_layout.py)、[Chrome 操作用例](../../tests/test_publisher_layout_web.py)和[Android 设备用例](../../android/app/src/androidTest/java/com/webnovel/mobile/PublisherLayoutDeviceTest.kt)。

「朗读内容」可分别开启页码、脚注和插图说明。默认朗读正文。对于标注清楚的脚注引用，开启后会在引用处读出注释正文。没有页码标记的普通数字继续作为正文朗读。装饰图跳过。停读位置使用当前版本的原段，切换这些偏好可以从同一段重新听。

| 本地只读请求 | 返回内容 |
|---|---|
| `GET /api/books/<key>/publisher-layout?chapter_url=…` | 当前章节的出版文档、起始锚点和静态样式 |
| `GET /api/books/<key>/publisher-layout?document=…&anchor=…` | 同一原件的文档与目标，允许目录外脚注 |
| `GET /api/books/<key>/speech-segments?chapter_url=…&revision=…` | 按普通正文的可见段落索引返回文本片段，角色为 `text`、`page`、`note` 或 `image` |

正文清洗后若段落已与原件分离，朗读采用当前缓存文字，并保留缓存中有明确对应关系的插图说明。旧章节请求遇到正文版本变化会返回 409，供阅读器重新定位。在 Chrome 的窄屏和桌面布局分别测试了两组偏好下的原段恢复。桌面本机语音引擎还实际完成了三段朗读，按次核对发音请求的文字与结束事件，验证时将音量设为零。[段落映射](../../tests/test_novel_speech_segments.py) · [浏览器与系统语音](../../tests/test_speech_material_web.py)

Android 使用 API 35 隔离模拟器的本地语音引擎，在断网状态从旧段落位置开始朗读，播放过程中开关脚注，再暂停并重新打开插图段。设备测试同步核对原文、书签和上次停读的插图标记。[Android 朗读验收](../../android/app/src/androidTest/java/com/webnovel/mobile/NovelSpeechRolesDeviceTest.kt)
