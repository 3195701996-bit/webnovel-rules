# 读书思维导图

在本地小说中选择章节，查看这些章节的代表段落，以及同一主题在哪些章节出现。每个段落都保留原文位置。可以指定最多八个关键词，也可以使用自动主题。自动主题取自所选章节的划线标签、书名号内的词、正文中明确标记的定义或名称。主题按涉及的章节数排序。导图引用的是原句，适合用来复习、对照和回到上下文。

## 选择和生成

- `GET /api/books/<key>/mind-map/chapters?page=1&q=...` 按本书目录顺序返回稳定的章节 URL、书内序号及章名。每页 50 项，可以按标题筛选。翻目录只读书目。响应里的 `edition` 标识本地收藏的具体版本。
- `POST /api/books/<key>/mind-map` 接收 `edition`、`chapters` 和可选的 `topics`。一次选取 1 至 24 章，结果按当前目录顺序排列。指定关键词时保留没有命中的主题及空连接列表，便于调整选择。自动模式优先使用当前正文版本的个人标签。
- `chapters[].passages` 返回段落的稳定 ID、原句、主题及原文位置。`topics[].passages` 引用同一批节点，能从主题查看跨章联系。一章包含开头、中段、结尾以及可识别的小节标题。每个主题在每章最多引用两个段落。缺少正文、章节标识不唯一或只有插图时，原因见 `unavailable`，其他所选章节仍可生成。

## 回到原段

使用 `POST /api/books/<key>/locations/resolve`，提交节点的 `anchor` 及 `read: true`。服务端核对版本、章节 URL、正文修订和 Unicode 码点位置，再交回当前目录序号和原句。目录重排后仍能定位。若当前版本或原文已变化，会返回 HTTP 409，读者可以重新生成。浏览和生成导图本身不写入阅读进度。

## 已验证的路径

通过应用导入 IDPF《白鲸》EPUB 后，从 144 项目录中选择前三章正文，以 `sea`、`whale` 生成导图。18 个原句节点均存在于对应章节的出版者 XHTML 中，18 次回原文都指向原来选中的段落。两个主题分别关联了 4 个、5 个节点。[IDPF 样书](https://github.com/IDPF/epub3-samples/tree/main/30/moby-dick-mo)

1,207 项目录用例覆盖了跨页选章、缺少下载、缓存文件名冲突和失效的图片占位。其他用例检查了同名版本、目录重排、正文改动、笔记主题和中英混排关键词的词界。[接口回归](../../tests/test_reading_mind_map.py)

Chrome 在 320 与 1180 像素窗口中打开了图中的原句，返回后仍保留所选章节和展开的主题。Android API 35 通过详情和阅读笔记两个入口生成导图，从跨章主题进入原段后，逐字符核对了高亮选区；在手机和平板窗口各通过 3 项仪器测试，另复验 1 项既有笔记定位操作。[Web 操作回归](../../tests/test_novel_mind_map_web.py) · [Android 设备结果](../../android/verification/060-novel-mind-map/device-run.txt) · [手机主题连接截图](../../android/verification/060-novel-mind-map/phone-topic-connections.png)
