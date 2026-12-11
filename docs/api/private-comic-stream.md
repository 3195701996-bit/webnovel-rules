# 从私有位置逐页读 CBZ

Web 与 Android 从「浏览」选择本人配置的 WebDAV、S3 或 SMB 位置，在 CBZ 文件旁点击「逐页阅读」。随后直接进入原有漫画详情与阅读器。卷排在单话前；点目录从所选章节首页开始，继续阅读回到保存的页。也可选择「取回整本」，保留原本地导入方式。TXT、EPUB 等仍沿各位置支持的整份取回方式处理。

## 文件版本与读取量

目录须提供长度和可核对的版本。画册上限 1 GiB，ZIP 索引单次读取上限 8 MiB，选中图像上限 48 MiB，另有每次操作的总读取预算。索引阶段只读 ZIP 目录与 ComicInfo，不为缩略图或跨页判断遍历所有图片。读页时验证 ZIP CRC 与实际图像。

WebDAV/S3 请求带 `Range` 和强 `If-Match`，要求 HTTP 206，精确核对 `Content-Range`、总长度、ETag 和响应字节数。S3 同时签入 Range 与版本条件。服务忽略 Range 而返回 200 时，不消费整份文件作为自动回退；读者可回到目录主动取回整本。源文件变化时拒绝未缓存页，不把新版页混入旧版。缺强 ETag、版本变化和服务不支持范围读取各有提示。[HTTP Range 与 Content-Range](https://www.rfc-editor.org/rfc/rfc9110.html#section-14) · [S3 GetObject 条件与范围](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html)

HTTP 每个范围请求最多 1 MiB，以减少每 64 KiB 一次 HTTP 往返；响应体按 64 KiB 读取，取消监视可关闭该请求的专用 socket。SMB 沿用同一版本句柄及 64 KiB 分段。读取失败或取消不发布半页。WsgiDAV 的目录 XML 会省略 ETag 的 HTTP 引号；仅对该属性补引号，HTTP 响应仍必须返回完全相符的强 ETag，弱标记不升级成强标记。

## 本地与在线的边界

私有画册使用 `private_cbz` 独立身份，目录保存于本机私有连接数据库，页图与历史沿既有漫画管线管理。完整目录和已缓存页不依赖来源在线。关闭来源后可读回已缓存页，未取过的页仍需要来源；这不等于整本已下载。

显式下载所选卷后，本地书库按已下载内容显示并离线阅读；在线入口保留完整目录。移除位置清除连接凭据，保留画册目录、缓存和历史，不假装剩余页也已可离线。连接凭据不出现在列表、不进入普通配置备份；新来源不会自动与不同连接的同名画册合并。

## 实际验收与限制

- [SMB 与既有阅读器](../../android/verification/065-private-smb/stream-reader/README.md)：实际签名、加密 Samba 4.25.2，Chrome 360/1180 与 Android API 35。另验所选卷下载、暂停实际服务后的取消、移除连接和旧缓存保全。
- [HTTP 位置](../../android/verification/065-private-range/README.md)：实际 WsgiDAV 4.3.3/cheroot 11.1.2 和 SeaweedFS 4.57，由独立 boto3 填入样书，不是自行仿造对象协议。两种宽度均通过正常目录、详情和阅读器。Android 两种提供器分别关闭来源、强停整个测试应用，新进程从最近阅读回到同一画册第二页，并核对引擎缓存摘要。
- 专用隔离目录、仅回环服务和 `.inboxqa` 模拟器；未读取私人 NAS 或修改日常手机。生产运行未新增 WsgiDAV、boto3 或 SeaweedFS 依赖。
- 已验证的服务版本与现有能力为支持范围，不承诺所有 NAS、SMB 域认证或 S3 厂商配置都相同。未支持的加密 ZIP、其他归档格式和缺少所需版本条件的来源不宣称逐页可读。
