# 更新已导出的 EPUB

作品详情的 EPUB 导出使用本地书库和读者选择的旧文件。预览和保存都接受原始 EPUB 文件字节，内容类型为 `application/epub+zip`，支持 128 MiB 以内的输入。两步使用同样的 `clean`、`omit_promotions`、`vertical` 查询参数，默认依次为 1、0、0。

| 操作 | 地址 | 结果 |
| --- | --- | --- |
| 核对文件 | POST `/api/books/<key>/epub/update/preview` | 返回 `ok`、`file_sha256`、`revision`、`changed`、`added`、`revised`、`removed`、`reordered`、`metadata_changed`、`history_count` |
| 生成更新版 | POST `/api/books/<key>/epub/update?revision=<revision>` | 返回完整 EPUB 和 `X-Export-Revision`，由客户端在读者确认后选择保存位置 |

新增、修订和移除各有一个有序数组，每项含原目录章名 `name` 及从 1 起算的位置 `index`。移除项的位置来自旧版。仅在前后两版共有章节的相对次序发生变化时标记 `reordered`。导出时同时核对本地作品标识、原始来源、作品网址及导入文件摘要。文件内以摘要保存来源版本和章节身份。即使中途插入章节或两章同名，仍沿用已有章节文件名，外部阅读器中直接指向该文件的链接可以保留。读者能从 EPUB 自带目录打开历次修订记录。

生成时重新核对输入文件、导出选项和本地内容。遇到换书、预览过期、受外部编辑的副本或重复更新会返回 409；无效文件返回 400；超出上传上限返回 413。服务器不写入用户选中的文件。客户端覆盖前还须重新核对文件摘要，存储提供方缺少安全写回能力时可保存成另一个文件。

带有旧版书籍标识、尚无逐章更新资料的导出，也可接续新增章节。程序用当前本地目录重建旧输出，核对所有包内成员的内容摘要，OPF 仅忽略导出时间。若有任一旧章节或元数据已变化，保留旧件，另行导出。[端到端变更与 EPUBCheck 测试](../../tests/test_epub_editions.py)
