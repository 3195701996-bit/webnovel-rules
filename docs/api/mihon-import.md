# 导入 Mihon 漫画书库

在「从其他阅读器导入」选择 Mihon 的压缩备份，预览每部作品的来源、分组、可确认的已读话数和续读位置。在预览中选择作品，并分别决定是否迁入收藏、分组、已读记录和续读位置。

## 身份与记录

- 目前解析 MangaDex、拷贝漫画、包子漫画与 nhentai 的部分标准作品和章节地址。名称匹配只用于识别相对地址的来源。带域名的地址需要与来源一致。未知来源、地址或重复作品会显示原因。
- 章节按源的章节标识匹配。若本地已有目录，导入只确认其中能唯一定位的章节。只有源地址能确定章节且备份明确标记为已读时，才会增加已读数。已有目录较旧时可以先刷新作品详情，再重新预览。
- 分组按 Mihon 备份中的分类顺序号对应名称。续读使用备份最后一条可唯一定位的阅读历史，以原章 ID 和原页码保存。本地有更新的续读位置时保留它，早先读过的章节仍能合并。备份缺失的下载文件需要用户另外取得。
- 此入口读取 gzip 封装的 Mihon protobuf，单文件最多 32 MiB，展开后最多 96 MiB。只使用作品、章节、分组、来源名称和历史字段。格式以 [Mihon 备份写入实现](https://github.com/mihonapp/mihon/blob/da5817e2342356bfbb457daa27af2dc96fe7c8d1/app/src/main/java/eu/kanade/tachiyomi/data/backup/create/BackupCreator.kt) 为据。

## 已核验的备份格式

| 生产者及样本 | 容器和内容 | 实际结果 |
| --- | --- | --- |
| Mihon 0.21.3 官方应用导出的 Harbour 样书 | `.tachibk`，gzip 内含 protobuf | 可预览收藏、分组、章节已读和续读位置。同一文件改名为 `.proto.gz` 后仍识别为同一书库。 |
| 项目独立编码的兼容样本 | gzip 内含两种来源的书目 | 可识别的作品逐项选择，另一来源的作品显示匹配失败原因。 |
| 未知测试容器、截断 gzip、无可识别书目的消息 | 改名为 `.tachibk` 后上传 | 预览和导入返回错误，原有书库文件保留。 |
| 其他应用版本或后续备份容器 | 待取得相应生产者实际导出的样本 | 未核验。 |

Mihon 的 0.21.3 发行说明已提醒旧备份格式将退出其后续恢复流程。本项目的样本证据只适用于表中所列格式。[Mihon 官方发行说明](https://github.com/mihonapp/mihon/releases/tag/v0.21.3) · [回归与样本](../../tests/test_mihon_import.py)

## 接口

两个请求均以 multipart 表单的 `backup` 字段提交同一文件。

| 请求 | 结果 |
| --- | --- |
| `POST /api/imports/mihon/preview` | 返回备份摘要 `revision` 与作品 `rows`。可导入行带 `id` 和 `version`。仅预览时不会写入用户书库。 |
| `POST /api/imports/mihon/apply` | 再传 `revision`、JSON 编码的 `selected` 数组（每项含 `id`、`version`）及 `options` 对象。`favorites`、`groups`、`read`、`resume` 必须均为布尔值。逐部返回 `imported`、`unchanged` 或 `failed`。 |

备份或所选章节匹配情况与预览不符时，服务返回 409，要求重新预览。个别作品写入失败时可以重试，已经迁入的收藏和已读记录按身份合并。服务回归使用独立 protobuf 编码的双来源样本，核对了跳读、分组名、零起始页码、跨版本冲突和重复提交。[服务回归](../../tests/test_mihon_import.py)

Android 模拟器通过系统文件选择器导入了独立编码样本和 Mihon 0.21.3 恢复后重新导出的备份。官方样本在本应用中产生了分组 Harbour Charts，保留跳读记录，并落到 Tide 3 第 2 页。Web 也通过书架入口导入同一份备份，核对保存的收藏和进度。[官方样本](../../tests/fixtures/mihon-0.21.3-harbour.tachibk) · [Web 书架操作](../../tests/test_mihon_import_web.py)
