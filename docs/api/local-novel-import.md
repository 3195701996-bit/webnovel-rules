# 本地 TXT、EPUB 和 PDF 入库

Web 书架的文件入口与 Android 书架「已缓存 → 导入 TXT、EPUB 或 CBZ / CBR、PDF」均可选择本机文件。文本电子书导入器接受 TXT、EPUB、PDF；CBZ / CBR 属于独立的漫画导入流程。MOBI、AZW、DOCX 等不是这个入口当前支持的格式，不能只改扩展名后入库。

| 格式 | 目录与阅读方式 | 本轮核对 |
| --- | --- | --- |
| TXT | 解码后按分章规则生成目录，可另行预览并调整分章。 | UTF-8 BOM、UTF-16、GB18030 经共享接口回归；同一个 GB18030 原件经 Android 系统文件选择器和 Chrome 上传，中文与两章顺序一致。 |
| EPUB | 按出版物的目录和 spine 解析正文，内嵌图片留在本地。 | EPUB 2 NCX、EPUB 3 导航及锚点的共享回归；本轮 EPUB 3 图文样书在两端打开第二章，关闭客户端后续读。Android 断网读回 80×40 插图，Chrome 冷启动后显示同图。 |
| PDF | 保留原页与页码，不虚构小说章节；可整页、分栏或检索字符层。 | 两页样书逐字节保存，第二页实际颜色和文字在双端冷启动后读回。 |

原件按内容摘要识别。同一文件改名后重导不创建另一本书；内容不同的同名文件有独立身份。原始 TXT 编码、EPUB 压缩包和 PDF 原页不因阅读而改写。下载式源站更新不适用于这些本地文件。

导入先写入暂存目录，解析成功后才发布到书库。空正文、二进制 TXT、坏 EPUB、受保护或超限 PDF 有明确错误；失败不留下半本书。带本人许可的受保护 EPUB 交接是第 128 项的单独能力，并不表示这里可以直接解析受保护正文。

## 当前集成版复验

[第 062 项证据](../../android/verification/062-local-formats/README.md)在同一生产代码上验证三种格式。Web 采用 360 / 1180 CSS 像素宽度，每种格式均退出整个 Chrome 进程，再用同一磁盘 profile 启动，经书架续读。自托管服务在这两次客户端访问之间保持运行。Android API 35 从系统文件选择器导入全部三种格式后强制停止测试包，在飞行模式、Wi-Fi 关闭的新进程中打开原书架，TXT / EPUB 回到第二章，PDF 回到第二页。两个阶段核对原件字节不变。

```bash
venv/bin/python -m pytest -q tests/test_local_books.py tests/test_epub_import.py tests/test_pdf_columns.py tests/test_local_formats_cold.py
```

该记录覆盖明确列出的格式与样本，不宣称支持所有 EPUB/PDF 变体，也不替代最终版本全量回归。截图、两个 Android 进程号、实际构建与样本摘要均在证据目录内。
