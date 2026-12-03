# 普通小说配对本地音轨

在 Web 的小说阅读器选择「朗读 → 配对本地音轨」，或在 Android 的本章「目录」选择「配对本地音轨」。选择已入架的录音，也可预览并确认导入新的 MP3 或 M4B。播放定位后，选择一个原文段落，依次取当前起点、终点，记下本段并保存。时刻也可以直接按毫秒输入。再次从原章打开可播放、跳段、修改或撤销。出版 EPUB 的「同步旁白」继续使用出版方的 SMIL 时间表。

两端使用同源页 `/novel-audio-pair?key=书键&chapter_url=稳定地址`，可以带阅读器显示的 `revision` 校验进入时的正文。章节重排后按 URL 在同一版次重新定位。下载到本机的书源章节、导入的 TXT 和 EPUB 都可配对。当前仅支持整段正文，每章可选一条音轨，多个章节可以引用同一条。音频文件及 Range 播放由有声书书架提供。[音轨与导入契约](audiobooks.md)

## 章节配对接口

三种请求均使用 `/api/books/<key>/audio-pair?chapter_url=<编码后的完整地址>`。时间为相对音轨开头的整数毫秒，区间包含起点，排除终点。

| 方法 | 请求与结果 |
| --- | --- |
| GET | 返回 `edition, book_name, chapter_url, index, name, revision, paragraphs, version, pair, status`。章序从 1 开始，正文段序从 0 开始，沿用阅读器去除章名后的原文序号，跳过插图。 |
| PUT | JSON 提交 `edition, revision, version, track_id`，以及 `cues` 或 `vtt`。每个 cue 含 `paragraph, text, start_ms, end_ms`。逐字核对段落，每段至多一次，时间有序且区间不重叠。成功返回更新后的 GET 结构。 |
| DELETE | JSON 提交 `edition, version`，返回撤销后的结构及新版本。已改变的正文也能撤销旧配对。音轨继续保留在书架。 |

`version` 是不透明的编辑凭据，首次为空串，保存或撤销都会更新。并发编辑、过期的正文修订、消失或重复的章节地址均返回 409。已保存的 `pair` 含原来的 `edition, revision, track_id, cues`。客户端仅在 `status=ready` 时播放它。其余状态为 `unpaired`、`text_conflict`、`missing_track`。旧时标发生冲突后，需要对照当前原文重新标时。配对保存在该版次目录的 SQLite 文件，音轨按 #127 的内容摘要引用。

## 导入 WebVTT

可选择 UTF-8 文件或粘贴 WebVTT。支持毫秒、可选小时、NOTE 注释、可选片段标识和时间行上的显示设置。片段正文须对应一整段原文。文本重复时使用 `p:段号` 指明阅读器中的位置（从 1 开始），服务端仍会核对文字。不匹配、重叠、超过音轨时长会整批拒绝。[WebVTT 文件格式](https://www.w3.org/TR/webvtt1/)

```vtt
WEBVTT

00:00.500 --> 00:02.500
潮汐退去。

p:3
00:03.000 --> 00:07.000
同文。
```

## 验证

- Chrome 从普通 TXT 阅读器进入，实际导入 MP3，取播放器时刻、保存标时、导入 VTT，重开后播放跳到第三段。第二段和第三段原文相同，只有指定段落高亮。服务测试另核对 M4B 换轨、文件缺失、章节重排、原文变化和并发保存。[独立回归](../../tests/test_novel_audio_pair.py)
- Android 模拟器从原生书架进入 TXT 阅读器，在目录打开配对页，通过系统文件选择器选取 MP3，确认入架。实际播放时核对媒体时钟推进和两段高亮，再返回原章、重开和撤销配对。[Android 设备测试](../../android/app/src/androidTest/java/com/webnovel/mobile/NovelAudioPairDeviceTest.kt)

已有录音缺少时标时，桌面可生成逐段草稿，再在桌面或 Android 上试听、校正及确认。[操作与验收](audio-alignment.md)
