# 把所选副本发送到阅读器邮箱

Web 和 Android 都在「设置 → 阅读器邮箱」保存接收地址。小说从「详情 → 更多工具 → 导出电子书」选择 TXT 或 EPUB，漫画从「更多操作 → 导出带书目信息的 CBZ」选择整册或完整下载的单章，再点「发送到阅读器」。确认页列出所选作品、格式、实际章数或页数、缺章、发件地址及阅读器邮箱。单个附件上限为 20 MiB。

发件服务器、TLS 方式和认证复用下载任务邮件设置。阅读器的收件地址单独保存，手动发送可以在下载通知关闭时使用。更换发件服务器或账号需要重新填写密码。已向中继提交但回执不明时可核对收件箱，明确拒收后可重新确认。确认绑定当前副本、收件人和发件设置，重复点击、刷新和并行提交不会再次发送同一已接收的副本。

SMTP 握手使用已建立连接的本地接口地址，按地址字面量发送 EHLO，不再为构造本机名称触发额外的反向 DNS 查询。IPv4 使用 `[地址]`，IPv6 使用 `[IPv6:地址]`，不带接口作用域后缀。[SMTP 地址与握手语义](https://www.rfc-editor.org/rfc/rfc5321.html#section-4.1.4)。这不跳过发件服务器的域名解析、TLS 证书验证或认证，也不承诺所有投递都在固定秒数内完成。

## 4.0.0 验收

Chrome 与 Android 15 隔离模拟器均使用回环 SMTP 和合成作品。Chrome 收到的 EPUB 通过 ZIP 校验、按 OPF 书脊读出两章正文，TXT 与本地文本一致，单章 CBZ 只含所选图页。Android 接收器核对了信封收件人并从附件中读出样书正文。覆盖确认前取消时零投递、明确拒收后重试、回执丢失、改址、内容变化与并发去重。外部邮件服务商、厂商转码和实体阅读器收书显示待实机核验。[浏览器及 SMTP 回归](../../tests/test_reader_mail.py) · [Android 接收器与小说入口](../../android/app/src/androidTest/java/com/webnovel/mobile/ReaderMailDeviceTest.kt) · [Android 漫画入口](../../android/app/src/androidTest/java/com/webnovel/mobile/MangaMetadataCbzExportUiTest.kt)

12 月 11 日全量回归发现 Chrome 确认投递时偶发等满 30 秒。线程记录定位到标准库构造 SMTP 客户端时的 `socket.getfqdn()`，未进入 SMTP 对话；该查询不受 SMTP socket 超时控制。修复后，把本机反向解析设为立即失败的隔离回归仍能完成本机 SMTP、TLS 与 STARTTLS 实际收件。相关 17 项通过，[失败、线程和结果](../../android/verification/087-smtp-greeting/README.md)保留。实体阅读器及厂商转换仍是第 087 项的独立补验点。
