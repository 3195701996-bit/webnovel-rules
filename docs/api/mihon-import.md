# 导入其他阅读器的漫画书库

在「从其他阅读器导入」选择 Mihon 或 Suwayomi 的压缩备份，预览每部作品的来源、分组、可确认的已读话数和续读位置。在预览中选择作品，并分别决定是否迁入收藏、分组、已读记录和续读位置。

## 身份与记录

- 目前解析 MangaDex、拷贝漫画、包子漫画与 nhentai 的部分标准作品和章节地址。名称匹配只用于识别相对地址的来源。带域名的地址需要与来源一致。未知来源、地址或重复作品会显示原因。
- 备份没有来源名称或名称无法识别时，两端可按备份来源编号手动指定上述来源。指定后重新预览并清空原选择，不联网、不写入。已识别来源不能改配，带域名的作品和章节仍检查站点身份。无法确认时保持「暂不指定」。更换文件会清除对应关系。
- 章节按源的章节标识匹配。若本地已有目录，导入只确认其中能唯一定位的章节。只有源地址能确定章节且备份明确标记为已读时，才会增加已读数。已有目录较旧时可以先刷新作品详情，再重新预览。
- 分组按 Mihon 备份中的分类顺序号对应名称。续读使用备份最后一条可唯一定位的阅读历史，以原章 ID 和原页码保存。本地有更新的续读位置时保留它，早先读过的章节仍能合并。备份缺失的下载文件需要用户另外取得。
- 此入口读取 gzip 封装的 Mihon protobuf，单文件最多 32 MiB，展开后最多 96 MiB。只使用作品、章节、分组、来源名称和历史字段。格式以 [Mihon 备份写入实现](https://github.com/mihonapp/mihon/blob/da5817e2342356bfbb457daa27af2dc96fe7c8d1/app/src/main/java/eu/kanade/tachiyomi/data/backup/create/BackupCreator.kt) 为据。

## 已核验的备份格式

| 生产者及样本 | 容器和内容 | 实际结果 |
| --- | --- | --- |
| Mihon 0.21.3 官方应用导出的 Harbour 样书 | `.tachibk`，gzip 内含 protobuf | 可预览收藏、分组、章节已读和续读位置。同一文件改名为 `.proto.gz` 后仍识别为同一书库。 |
| Suwayomi-Server 2.4.2373 官方 JAR 的实际导出 | `.tachibk`，包含扩展字段及两个作品 | 来源扩展未安装，导出的名称为空。手动指定 MangaDex 后，Web 与 Android 均导入所选作品、分组、两条已读记录和 Tide 3 第 2 页；跳过的 Tide 2 保持未读。 |
| 同一 Suwayomi 在分类恢复后直接导出的冲突样本 | 默认组与 Harbour Charts 使用同一分类序号 | 拒绝预览和导入，原库不变；提示在原阅读器重新排列分组后导出。通过原程序公开排序接口重新导出后可继续，不修改备份字节来绕过歧义。 |
| 项目独立编码的兼容样本 | gzip 内含两种来源的书目 | 可识别的作品逐项选择，另一来源的作品显示匹配失败原因。 |
| 未知测试容器、截断 gzip、无可识别书目的消息 | 改名为 `.tachibk` 后上传 | 预览和导入返回错误，原有书库文件保留。 |
| 其他应用版本或后续备份容器 | 待取得相应生产者实际导出的样本 | 未核验。 |

2026-12-11 核对时 Mihon 最新正式版仍为 0.21.3，其发行说明提醒后续将改变备份恢复格式。当前主树的流式写入仍保持该 protobuf 字段布局。本入口支持表中实际样本对应的格式，不宣称支持尚未发布的容器。[发行说明](https://github.com/mihonapp/mihon/releases/tag/v0.21.3) · [当前流式写入](https://github.com/mihonapp/mihon/blob/aa491cf632c628fa7a05335bc03f2efab4c9ccb1/app/src/main/java/eu/kanade/tachiyomi/data/backup/BackupStream.kt) · [回归与样本](../../tests/test_mihon_import.py)

## 接口

两个请求均以 multipart 表单的 `backup` 字段提交同一文件。

两者均可携带 JSON 对象 `source_map`，键为 `unmatched_sources` 中的字符串编号，值为 `source_options` 中的来源 ID。默认 `{}`；不能覆盖已识别来源。`revision` 绑定备份字节与规范化后的对应关系，确认时缺失或更改对应关系返回 409。原有路由和 `format: "Mihon"` 保留作为兼容协议名称，不表示已检测出生产者。

| 请求 | 结果 |
| --- | --- |
| `POST /api/imports/mihon/preview` | 返回备份摘要 `revision`、作品 `rows`、待确认来源 `unmatched_sources` 和可选来源 `source_options`。可导入行带 `id` 和 `version`。仅预览时不会写入用户书库。 |
| `POST /api/imports/mihon/apply` | 再传 `revision`、JSON 编码的 `selected` 数组（每项含 `id`、`version`）及 `options` 对象。`favorites`、`groups`、`read`、`resume` 必须均为布尔值。逐部返回 `imported`、`unchanged` 或 `failed`。 |

备份或所选章节匹配情况与预览不符时，服务返回 409，要求重新预览。个别作品写入失败时可以重试，已经迁入的收藏和已读记录按身份合并。服务回归使用独立 protobuf 编码的双来源样本，核对了跳读、分组名、零起始页码、跨版本冲突和重复提交。[服务回归](../../tests/test_mihon_import.py)

Android 模拟器通过系统文件选择器导入了独立编码样本和 Mihon 0.21.3 恢复后重新导出的备份。官方样本在本应用中产生了分组 Harbour Charts，保留跳读记录，并落到 Tide 3 第 2 页。Web 也通过书架入口导入同一份备份，核对保存的收藏和进度。[官方样本](../../tests/fixtures/mihon-0.21.3-harbour.tachibk) · [Web 书架操作](../../tests/test_mihon_import_web.py)

## Suwayomi 样本与可重复验收

使用[官方 2.4.2373 发布附件](https://github.com/Suwayomi/Suwayomi-Server/releases/tag/v2.4.2373)中的 JAR，SHA-256 为 `dd05d523cc785b7acf90c9feac0bc84c53d5fb3af5ab2a33653646e2076e5217`。只启动回环地址和临时数据目录，没有使用用户服务器或书库。来源缺名行为来自[正式版导出器](https://github.com/Suwayomi/Suwayomi-Server/blob/9f8cc818b5df6d0e7e10e0de415903635d2c04de/server/src/main/kotlin/suwayomi/tachidesk/manga/impl/backup/proto/handlers/BackupSourceHandler.kt)。

- [双作品实际导出](../../tests/fixtures/suwayomi-2.4.2373-harbour.tachibk)：先恢复 Mihon Harbour 样本，再恢复独立编码的三话样书，通过分类排序接口规范顺序，再调用 `/api/v1/backup/export` 取得。SHA-256 为 `7cb2985a48bfd1c92268956271706f6d437b42e1401dae4e3c12a1c4f4f75428`。包含生产者写入的服务器设置，但导入器只读上述书目字段，不应用服务器设置或执行扩展。
- [分组冲突实际导出](../../tests/fixtures/suwayomi-2.4.2373-conflicting-groups.tachibk)：只恢复 Mihon 样本后直接导出。SHA-256 为 `e76d341f3f56e87ca79be21b1066714fdd6ba55e4d9813b890d33c8dfa7a7467`。
- [可选真实生产者回归](../../tests/test_suwayomi_backup_integration.py)：设置 `WR_TEST_SUWAYOMI_JAR` 和 `WR_TEST_SUWAYOMI_JAVA`（Java 25 或更新）后执行。测试校验官方摘要、启动独立服务、恢复、导出、处理分类歧义、手动来源匹配并在产品端导入；结束必停服务。本轮 1 项通过。
- Web 使用 Chrome，在 320 / 1280 CSS px 验证改配、取消改配、重新勾选、重复导入及换文件重置。当前没有 Browser 插件，使用仓库已有 Playwright 回归；8 项通过，无页面脚本异常。
- Android API 35 的独立 `.inboxqa` 包通过系统文件选择器实取两个生产者样本，最终备份导入六项回归通过（18.443 秒）。更改来源后不能沿用旧选择；分组与已读记录落盘、目录重排后仍按章节 ID 命中续读位置。一次中间复跑因用例仍查旧提示语失败，更新为实际提示语后全部通过，记录保留。日常 3.0.0 书库未参与。[运行证据](../../android/verification/078-external-backups/README.md)
