# 从已授权的 WebDAV 目录选书

Web 与 Android 均从「浏览 → 私有文件 · WebDAV」进入。添加位置时填写名称、最终目录地址、账号和密码或应用专用密码。验证成功后打开一层目录，点击「取回」只下载所选文件，核对后点「加入书架」。TXT、EPUB 使用现有本地小说导入器，CBZ 使用本地漫画导入器。再次导入相同内容沿用原有书目和阅读进度，移除网络位置后仍能打开已入架的作品。

离线续读所需的文件保存在运行引擎的一端。Android 在手机本地打开原生作品详情和阅读器，Web 浏览器通过原来的书库服务打开本地副本。阅读进度保存在该书库。当前 WebDAV、个人 S3 和 [SMB](private-smb.md) 均支持整本取回。CBZ 可选择逐页阅读，先读索引、再取所选页面；[读取条件和缓存范围](private-comic-stream.md)。不回写远端阅读进度。

## 个人 S3 位置

两端「个人 S3 书库」入口已进入开发分支。填写服务端点、桶名称、对象键前缀、签名区域和本人访问密钥，可选填临时会话令牌。验证后只列出指定前缀下的一层目录，对分页结果继续浏览。TXT、EPUB 可整本取回后确认加入本地书架。CBZ 可选「逐页阅读」直接进入漫画阅读器，或取回整本作为本地原件。请求使用 SigV4，有强 ETag 时带版本条件。密钥和令牌沿用私有连接目录保护，不进入常规配置备份。单书转移包的远端写出仍只支持 WebDAV。

[S3 的分页、前缀、版本变化和断网读回回归](../../tests/test_private_s3.py)与本文件的 WebDAV 用例分开记录。S3 整本取回与逐页读取分开验收，后者见[实际服务和双端操作](../../android/verification/065-private-range/README.md)。

## 从另一台设备取回自己的单书包

两端都可以从「作品详情 → 转移这本书 → 保存到我的 WebDAV」选择本人已配置的位置。确认后，服务将预览对应的 `.wnbook` 写到该位置的根目录。包名含书名及版本标识。发送需要目录允许创建文件和移动文件。服务器先接收临时文件，然后用禁止覆盖的 MOVE 发布完整包；如果失败，会尝试移除本次创建的临时文件。远端不可达期间可能保留临时文件，该文件不会列入可取回的作品。[WebDAV MOVE 的覆盖语义](https://www.rfc-editor.org/rfc/rfc4918.html#section-9.9.3)

在接收端的私有文件目录内点一份转移包，才会下载这一份。取回后复用单书转移的文件校验与本机冲突预览。确认时再次核对版本，已有阅读位置优先。文件冲突可以取消并保留本机内容。只有主动写出或选取包时才传送作品。每台设备各自配置访问凭据。[两端实测、记录与适用范围](../../android/verification/082-private-books/README.md)

## 连接与凭据

- 使用 HTTPS 与 Basic 认证，验证证书信任链和主机名。仅数值回环 IP 可使用 HTTP，便于本机服务。客户端直接连接所填主机，对目录和文件的重定向都返回错误。
- 目录请求固定为一层的 `PROPFIND`，文件取回使用 `GET`。根目录与返回链接逐段按 UTF-8 校验，仅接受同源且紧邻当前目录的子项。路径段拒绝点段、分隔符、控制字符及字面量 `%`、`?`、`#`。目录最多 2,000 个子项、2 MiB XML，TXT、EPUB、CBZ 单文件最多 128 MiB；单书转移包沿用 8 GiB 上限，各导入器继续校验文件内容。
- 本机或已登录的站点所有者可管理位置。保存的地址、账号与密码只供引擎使用，位置列表仅返回名称和标识。凭据保存在引擎私有目录的 SQLite 文件，依赖系统文件权限保护，文件内容未加密。常规配置备份采用白名单，排除此目录。移除位置会删除凭据并撤销相关取回。
- 有强 ETag 时发出 `If-Match` 并核对响应版本。缺少强 ETag 时使用可核对的长度或完整分块传输，无法识别等长替换。下载失败、取消、版本或长度不符时，导入入口不会发布副本。

## 接口与取消

| 操作 | 请求 | 结果 |
| --- | --- | --- |
| 管理保存位置 | `GET/POST /api/private-files`，`DELETE /api/private-files/<id>` | 添加前验证根目录，返回第一层项目 |
| 写出预览版本 | `POST /api/private-files/<id>/save-book` | 查询参数复用单书导出的 kind、key、source、originals 和 revision，返回实际包名与字节数 |
| 浏览目录 | `POST /api/private-files/<id>/browse` | 传入相对根目录的路径段数组，返回名称、类型、可用的长度和强 ETag |
| 打开逐页画册 | `POST /api/private-files/<id>/read` | CBZ 路径、长度与强 ETag；返回私有漫画标识和章节目录，不暂存整本 |
| 选择单个文件 | `POST /api/private-files/<id>/select` | 根据路径、长度和强 ETag 建立一次性取回记录 |
| 取回、取消、入架 | `POST /api/private-files/transfers/<token>/fetch`、`/cancel`、`/import` | 完整取回后才可导入。单书包的 fetch 返回 review，import 须携带其 revision。重复确认返回同一入架结果 |

取消与入架串行裁决。入架前取消会撤销令牌并删除暂存文件，同一服务进程还会中断活动的下载连接。跨进程读取定期核对令牌，空闲网络读取超时为 8 秒。已经入架的作品由书架管理。取回记录有效期为 15 分钟，再次打开位置列表或建立取回时清理过期记录；最多同时保留八个未入架文件。

## 隔离验收

Chrome 从浏览入口进入合成的中文子目录，取消慢速文件，再取回所选 TXT。回环服务关闭后从详情打开第二章，通过书架继续阅读并核对进度。Android 15 隔离模拟器从「浏览」进入同一目录，接收端记录两次目录请求和一次带版本条件的文件请求；服务停止后从原生详情打开第二章并离开、续读。接口另验 EPUB 和 CBZ 原件逐字节一致、重复导入、截断、版本变化、跨源重定向与 TLS 证书信任。外部 NAS、个人账号、系统钥匙串集成和实体设备未验。

- Web 与共享引擎可运行 `pytest -q tests/test_private_dav.py`。[隔离用例](../../tests/test_private_dav.py)
- Android 使用仅含合成书籍的[回环 DAV 服务](../../tests/dav_fixture.py)。运行 `python tests/dav_fixture.py --stop-after-get --port-file <临时端口文件>`，将隔离模拟器的 48665 端口反向映射到文件记录的端口。设备用例只在名为 `ReaderDav065` 的 AVD 与 `.davqa` 测试应用上执行。选择器为 `com.webnovel.mobile.PrivateDavDeviceTest#browseSelectAndResumeInNativeReaderAfterServerStops`。[Android 回归](../../android/app/src/androidTest/java/com/webnovel/mobile/PrivateDavDeviceTest.kt)
