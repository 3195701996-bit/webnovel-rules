# 065：SMB 私有目录整份取回

2026-12-11，开发基线 `6f86a2b9` 加本次 SMB 改动。代码和 APK 的摘要见 [构建记录](build-receipt.json)。本项目仍有逐页远端读取未实现，065 不结项；本记录不替代最终冻结回归。

| 范围 | 结果 |
| --- | --- |
| [实际协议、接口、Chrome 与既有私有目录](tests.txt) | 48 通过、6 跳过。SMB 用例连接 Homebrew Samba 4.25.2 的专用只读共享，强制 SMB 3 加密与签名；不是 HTTP 模拟。6 项 S3 外部服务用例未启动对象服务而跳过，S3 既有专项证据仍独立保存。 |
| [Android 构建](build.txt) | API 35、`.inboxqa`、versionCode 180。校验包名和 APK 签名后覆盖安装到专用 `ReaderPdf151` 模拟器。未安装到 iQOO 日常应用。 |
| [Android 实际操作](android.txt) | 1 项通过。浏览中文子目录，通过屏幕上可见的无障碍节点点取 TXT。取回后控制夹具关闭 Samba，再确认入架，打开原生第二章、返回并续读。确认原件 SHA-256 一致。运行前保留上次测试数据和阅读页，先返回书库；没有清数据掩盖恢复状态。 |
| [Android JVM 回归](jvm.txt) | 327 项通过、0 失败；数量从本次生成的测试 XML 汇总，见 [计数](jvm-counts.json)。 |
| Android 算法兼容 | [首次实测](android-before-ntlm.txt)发现内嵌 OpenSSL 缺少 RC4，NTLM 返回 500。适配器只对 Android 使用系统 JCA，先核对 RFC 6229 增量／复位向量，再让 pyspnego 处理 NTLM；SMB 3 AES 仍由原协议栈负责。此后实际 Samba 认证、读文件通过。桌面算法被禁用时明确 503，不替换管理员策略。 |
| 目录边界 | [初次失败](boundary-before.txt)把服务器底层链接错误地当作客户端可检测边界。实测 Samba 可以透明报告成普通文件，规范路径也仍为链接名称。当前测试保留这种真实服务器行为，另验客户端路径拒绝、服务器已标明的重解析点拒绝、以及关闭服务器两种链接选项后的拒读。产品不承诺服务器本机文件系统隔离。 |

Browser plugin not available，Web 使用仓库 Playwright/Chrome。两种宽度均验证入口、标题、实际选择、原件、第二章离线读回、书架续读、无脚本及控制台错误、无横向溢出。Android 测试增加实际可见节点校验及截图前绘制等待，避免用尚未绘制的 DOM 回执替代画面。中途一次补充脚本因未引入的 UiAutomator 引用而构建失败，未安装失败构建产物；最终改用已有 Android 无障碍 API。

## 复现

项目 venv 安装锁定依赖后，运行：

```sh
WR_RUN_SMB_TESTS=1 WR_SAMBA_BINARY=/opt/homebrew/sbin/samba-dot-org-smbd \
venv/bin/python -m pytest -o addopts= -q \
  tests/test_private_smb.py tests/test_private_smb_integration.py \
  tests/test_private_dav.py tests/test_private_s3.py
```

Android 主机夹具为 [smb_device_fixture.py](../../../tests/smb_device_fixture.py)。指定全新 `--settings-file`、`--ports-file`，读取后者的两个端口，为 `emulator-5554` 分别设置 `adb reverse tcp:48668 tcp:<smb>` 与 `tcp:48669 tcp:<control>`。将 settings 文件经 `run-as` 放入测试包 `files/smb065-fixture.json`，再运行 `PrivateSmbDeviceTest`。配置含随机合成账号凭据，文件为 0600，不打印、不提交，夹具退出时删除。测试只允许命名的隔离 AVD 和 `.inboxqa` 包。

Samba 通过私有配置和临时运行目录启动，不启用系统文件共享，不变更 OS 账号。测试完成后关闭自建 SMB／控制服务、撤销两条转发、移除本轮 QA 包并退出自建模拟器。

## 实际画面

![Chrome 360：共享目录](chrome-directory-360.png)
![Chrome 1180：离线第二章](chrome-offline-1180.png)
![Android：可点的共享文件](android-directory.png)
![Android：关闭共享后的原生第二章](android-offline.png)

外部 NAS、Windows SMB、Kerberos 及远端逐页读取未由此轮证明。凭据与服务器路径边界见[功能契约](../../../docs/api/private-smb.md)。

## 后续固定提交全量回归

独立 worktree 固定在 `309ab3de`：**4,665 通过、42 跳过、0 失败**，耗时 2303.88 秒。[完整日志](full-309ab3de.txt) · [跳过项](full-309ab3de-skips.json)。包含实际 SMB 用例，不包含之后 `17bc62df` 的随机读取或本次阅读器接入。两项旧卷目录检查因隔离 checkout 没有日常已下载漫画而跳过；未复制用户书库来掩盖该条件。其余跳过按日志保留。

后续逐页阅读的双端证据见 [stream-reader](stream-reader/README.md)，不能把本次固定提交全量结果用于证明之后的改动。
