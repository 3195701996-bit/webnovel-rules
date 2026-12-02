# 从已授权的 WebDAV 目录选书

Web 与 Android 均从「浏览 → 私有文件 · WebDAV」进入。添加位置时填写名称、最终目录地址、账号和密码或应用专用密码。验证成功后打开一层目录，点击「取回」只下载所选文件，核对后点「加入书架」。TXT、EPUB 使用现有本地小说导入器，CBZ 使用本地漫画导入器。再次导入相同内容沿用原有书目和阅读进度，移除网络位置后仍能打开已入架的作品。

离线续读所需的文件保存在运行引擎的一端。Android 在手机本地打开原生作品详情和阅读器，Web 浏览器通过原来的书库服务打开本地副本。阅读进度保存在该书库。当前支持整本取回，SMB、S3、逐页取流与回写远端阅读进度尚待实现。

## 连接与凭据

- 使用 HTTPS 与 Basic 认证，验证证书信任链和主机名。仅数值回环 IP 可使用 HTTP，便于本机服务。客户端直接连接所填主机，对目录和文件的重定向都返回错误。
- 目录请求固定为一层的 `PROPFIND`，文件取回使用 `GET`。根目录与返回链接逐段按 UTF-8 校验，仅接受同源且紧邻当前目录的子项。路径段拒绝点段、分隔符、控制字符及字面量 `%`、`?`、`#`。目录最多 2,000 个子项、2 MiB XML，每个选定文件最多 128 MiB，原有格式导入器继续校验文件内容。
- 本机或已登录的站点所有者可管理位置。保存的地址、账号与密码只供引擎使用，位置列表仅返回名称和标识。凭据保存在引擎私有目录的 SQLite 文件，依赖系统文件权限保护，文件内容未加密。常规配置备份采用白名单，排除此目录。移除位置会删除凭据并撤销相关取回。
- 有强 ETag 时发出 `If-Match` 并核对响应版本。缺少强 ETag 时使用可核对的长度或完整分块传输，无法识别等长替换。下载失败、取消、版本或长度不符时，导入入口不会发布副本。

## 接口与取消

| 操作 | 请求 | 结果 |
| --- | --- | --- |
| 管理保存位置 | `GET/POST /api/private-files`，`DELETE /api/private-files/<id>` | 添加前验证根目录，返回第一层项目 |
| 浏览目录 | `POST /api/private-files/<id>/browse` | 传入相对根目录的路径段数组，返回名称、类型、可用的长度和强 ETag |
| 选择单个文件 | `POST /api/private-files/<id>/select` | 根据路径、长度和强 ETag 建立一次性取回记录 |
| 取回、取消、入架 | `POST /api/private-files/transfers/<token>/fetch`、`/cancel`、`/import` | 完整取回后才可导入，重复确认返回同一入架结果 |

取消与入架串行裁决。入架前取消会撤销令牌并删除暂存文件，同一服务进程还会中断活动的下载连接。跨进程读取定期核对令牌，空闲网络读取超时为 8 秒。已经入架的作品由书架管理。取回记录有效期为 15 分钟，再次打开位置列表或建立取回时清理过期记录；最多同时保留八个未入架文件。

## 隔离验收

Chrome 从浏览入口进入合成的中文子目录，取消慢速文件，再取回所选 TXT。回环服务关闭后从详情打开第二章，通过书架继续阅读并核对进度。Android 15 隔离模拟器从「浏览」进入同一目录，接收端记录两次目录请求和一次带版本条件的文件请求；服务停止后从原生详情打开第二章并离开、续读。接口另验 EPUB 和 CBZ 原件逐字节一致、重复导入、截断、版本变化、跨源重定向与 TLS 证书信任。外部 NAS、个人账号、系统钥匙串集成和实体设备未验。

- Web 与共享引擎可运行 `pytest -q tests/test_private_dav.py`。[隔离用例](../../tests/test_private_dav.py)
- Android 使用仅含合成书籍的[回环 DAV 服务](../../tests/dav_fixture.py)。运行 `python tests/dav_fixture.py --stop-after-get --port-file <临时端口文件>`，将隔离模拟器的 48665 端口反向映射到文件记录的端口。设备用例只在名为 `ReaderDav065` 的 AVD 与 `.davqa` 测试应用上执行。选择器为 `com.webnovel.mobile.PrivateDavDeviceTest#browseSelectAndResumeInNativeReaderAfterServerStops`。[Android 回归](../../android/app/src/androidTest/java/com/webnovel/mobile/PrivateDavDeviceTest.kt)
