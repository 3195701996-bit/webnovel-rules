# 播放 EPUB 自带的同步旁白

每段旁白由书内的 SMIL 时间表指定，关联本地音轨、起止时间与原书句段。相邻两句可以取自同一音轨的不同区间，也可以换曲。出版排版与旁白共用版次和正文锚点，重复标题或同一文档被拆成多个阅读章节时仍可定位。[EPUB 3.3 媒体叠加规范](https://www.w3.org/TR/epub-33/#sec-media-overlays)

| 请求 | 结果 |
| --- | --- |
| `GET /api/books/<key>/narration?document=<id>` | 传入出版排版返回的 `document`。返回按出版者顺序排列的 `cues`、原件摘要 `edition`、略过的无效片段数量 `skipped`，以及相邻出版文档的章节地址。 |
| `GET` 或 `HEAD /api/books/<key>/narration/audio/<track>` | 本书清单中的原始音轨。支持单段字节范围、后缀范围、ETag 和 If-Range。 |

每段提供 `id`、`anchor`、`text`、`src`、`begin`、`end` 和 `chapter_url`。起止时间采用秒；缺省结束时间返回 null，播放到该音轨末尾。空锚点表示整个当前文档。无旁白的有效文档返回空列表。缺失或同名的句段、外部地址、受保护音轨以及无效时刻会略过。原件发生变化时须重新打开该版本。

服务测试将两条不同频率的 PCM 音轨装入 EPUB，核对实际返回字节、区间边界、跨音轨顺序、句段与章节。[旁白与音频传输回归](../../tests/test_epub_narration.py)

另从书库导入了 IDPF 发布的《白鲸》媒体叠加样书。第 1、2 章共 40 个片段，逐一核对了起止时刻和出版正文中实际存在的句段锚点。Chrome 从本机书库按字节区间读取原始 AAC 音轨，分别从 24.5 秒和 885 秒起播。此项核对的是出版物、时间表与浏览器解码；读者操作见各端专项验收。[IDPF 样书源文件](https://github.com/IDPF/epub3-samples/tree/main/30/moby-dick-mo)
