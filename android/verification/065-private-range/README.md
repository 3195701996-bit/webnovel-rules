# 065：WebDAV 与 S3 的逐页阅读

2026-12-11，基于 `a4c227db` 加本次 HTTP 提供器与设备测试改动，构建身份见 [receipt](build-receipt.json)。连同前一阶段实际 SMB，第 065 项所列整份取回、按需读页、正常双端入口与缓存续读已补齐；不代替全部 161 项的最终冻结复验。

| 检查 | 实际结果 |
| --- | --- |
| [协议、既有功能与 Chrome](regression.txt) | **105 通过、0 跳过、0 失败**。包括既有 S3 的 6 个外部服务用例，实际独立对象服务已启动。 |
| [HTTP 异常与真实服务专项](services-and-http.txt) | 25 通过。实际 WsgiDAV 4.3.3/cheroot 11.1.2、SeaweedFS 4.57，独立 boto3 1.42.69 填充样书。观察代理只转发和记录字节，不实现目录、条件读取、范围或签名协议。 |
| [WebDAV 首次](webdav-seed.txt) / [冷启动](webdav-cold.txt) | Android API 35 各 1 项通过。从私有目录进入原生详情和阅读器，红色首页翻到蓝色第二页。关闭代理和实际来源，强停整个测试包，新进程从最近阅读续读同一画册第二页。 |
| [S3 首次](s3-seed.txt) / [冷启动](s3-cold.txt) | 同一条件各 1 项通过。另核对图片端口返回字节与原 SHA-256，避免只证明图片内存缓存。 |
| Chrome | 两提供器各 360/1180 宽度。真实点击目录「逐页阅读」、章节、翻页、关闭来源、详情继续阅读。页图解码、实际页号、进度、无横向溢出、无脚本/控制台错误均核对。 |

索引读取少于 4 KiB。三张不同像素的 PNG 与 2 MiB 未选数据组成 CBZ；目标页读取量小于原页加 8 KiB。源文件更新后，未缓存页返回 409，旧缓存保持原字节；移除位置后已缓存页仍可读，未缓存页返回 404。不暂存原 CBZ。

[WebDAV 原生请求](webdav-native-requests.json)与[S3 原生请求](s3-native-requests.json)中各有 33 个范围请求、全部 206，总响应分别为 20,142 与 20,118 字节（含多次索引及页面读取），并非整份文件取回。范围、ETag 与 S3 签名字段均保留为不含凭据的证据。[浏览器/API 请求](http-requests/)另列。像素样本有意使用合成页，无私人漫画数据。

## 测试发现与修正

1. WsgiDAV 在 DAV:getetag 中只给不带引号的 opaque value。旧解析会丢弃它，导致无法选读。仅对 XML 属性补引号，真正 GET 仍要求 quoted If-Match 与精确强 ETag；弱标签不提升。
2. 回归首次 104 通过、1 失败，系独立夹具把权限检查指向不存在的桶。SeaweedFS 正确返回 NoSuchBucket，不能将其当拒绝访问。[失败记录](regression-before-reader-permission.txt)保留。将读取凭据限制在 reader-books 并建立实际 other-library 后，[权限独立复验](s3-permission-fixture-fixed.txt)通过，最终 105 项全部通过；未为通过测试改写产品错误映射。
3. 早期夹具启动曾因 CLI 入口和相邻端口重叠失败；修正独立工具启动与端口分配后再验。服务只绑定回环，关闭遥测，记录自身 PID，不启用系统服务。

## 复现与范围

测试工具放在独立 venv：WsgiDAV 4.3.3、cheroot 11.1.2、boto3 1.42.69。SeaweedFS 为官方 4.57 darwin_arm64 包，其归档 SHA-256：`4c0c2682a7202dc748209c160a783f95a630aea0626e5646d81696a1f7b1baa7`。产品运行不依赖这些工具。

指定 `WR_PRIVATE_RANGE_PYTHON` 为工具 venv Python、`WR_PRIVATE_RANGE_WEED` 为 weed 可执行文件后，执行 `pytest -o addopts= -q tests/test_private_comic_services.py tests/test_private_comic_http.py` 可重放本专项。SMB 的可选实际协议用例另需 `WR_RUN_SMB_TESTS=1` 和 `WR_SAMBA_BINARY`。既有 S3 整本测试使用已填充专用服务的 `S3_BOOKS_TEST_ORIGIN`；最终 105 项运行由 `Services` 启动并通过环境传入端点，结束即关闭。

Android 主机夹具为 [private_comic_device_fixture.py](../../../tests/private_comic_device_fixture.py)，`--provider webdav|s3`。设备两阶段使用 `PrivateSmbStreamDeviceTest` 的 `privateComic=seed|cold` 与 `privateComicProvider` 参数；中间强停测试包，不清数据。API 35 `ReaderPdf151` 和 `.inboxqa` 为唯一允许目标。四项完成后移除两 QA 包、撤销 48668/48669 转发、关闭本轮 AVD 和自建服务；未修改 iQOO 日常应用。

外部 NAS、Windows 域认证与其他 S3 厂商组合未由此轮证明。支持范围与失败条件见[契约](../../../docs/api/private-comic-stream.md)。

![WebDAV 窄屏离线第二页](private-webdav-offline-360.png)
![S3 原生新进程离线第二页](s3-cold-blue.png)
