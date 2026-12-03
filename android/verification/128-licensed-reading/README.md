# 本人授权的本地 EPUB

书架的“打开本地授权书”接受 Readium LCP EPUB。应用只读文件类型、加密清单、内嵌许可及日期。发行方阅读器负责验证签名、口令和实际阅读权利，并保存进度。首开是否需要联网、有效期内能否继续离线读，取决于发行方许可及阅读器。单独选择 LCPL 可以查看到期提示；有许可尚缺书包时，界面提示向提供方取得完整 EPUB。

- Android 的普通书架和离线书架都支持系统选书。界面列出已安装且能处理本地 EPUB 的 FBReader 或 Cantook。确认后，指定阅读器只收到所选文档的临时读权限。
- 本机 Web 服务在 macOS 支持安装于 `/Applications/Thorium.app` 的阅读器；Linux 图形桌面支持官方 DEB 安装位置 `/opt/Thorium/thorium` 和系统 Zenity。系统选书框中的文件路径留在本机，无需上传。本机服务只接受回环、同源书架发起的选书操作。
- Windows、远程访问、无图形桌面或缺少组件时，Web 说明如何在本机授权阅读器中直接导入。本次覆盖 LCP EPUB；Adobe ACSM/ADEPT、Kindle、LCP PDF 和有声书均在范围外。

## 正式组件和分发

Readium Kotlin 的生产 LCP 需要向 EDRLab 取得私有 `liblcp`，集成自己的商业 LCP 阅读系统还需认证。书架调用独立安装的发行版，交付包只含入口、许可元数据检查和测试。Android 从 FBReader 厂商下载的免费正式版支持 LCP；桌面使用 EDRLab 官方 Thorium。用户只在独立阅读器内输入口令。续期及重新签发由提供方处理。[Readium Kotlin 指南](https://readium.org/kotlin-toolkit/3.4.0/guides/lcp/) · [Readium LCP](https://readium.org/lcp-specs/) · [FBReader 正式包](https://fbreader.org/android/packages) · [Thorium 3.5.1](https://github.com/edrlab/thorium-reader/releases/tag/v3.5.1)

## 隔离验收

| 样本或操作 | 实际结果 |
| --- | --- |
| EDRLab 公开的《The Waste Land》加密原包，尚未附发行方许可 | Web 和 Android 都提示缺少内嵌许可，停在书架。 |
| 本仓库 `tests/fixtures/licensed_reading/expired-basic.epub` | Web 和 Android 都提示已经到期，文件保持原样。它包含一页原创测试文字，由官方开源 LCP Server v1.14.0 的 Basic 测试配置加密并使用随工具公开的测试证书签发；截止时间为 2026-12-02 09:56:59 UTC。 |
| Readium Go Toolkit 公开的旧 LCPL 原件，截止 2023-01-20 00:08:15 UTC | Android 选取该原件后提示到期。应用未访问其出版物链接。 |
| EDRLab 生产配置 `profile-2.1`，无截止日 | 依据 LCP EPUB 规范把发行方原始 LCPL 放入其对应原包的 `META-INF/license.lcpl`。先按许可中的 SHA-256 核对原包，加密正文和签名保持原样。两端通过发行方公布的测试口令实际显示第一节正文。 |
| Android 15，FBReader Free 3.8.32 | 专用 AVD 从选书前就启用飞行模式并关闭 Wi-Fi 和移动数据。实际从书架选书、确认 FBReader、在该阅读器输入口令、翻页、退出、强制停止并冷启动。复读时可访问性界面返回的整页文字与退出前相同。 |
| 桌面 Chrome，Ubuntu 24.04 ARM64，Thorium 3.5.1 | 专用虚拟机使用空书库和无宿主目录挂载的桌面，会话进程的非回环 IPv4/IPv6 出站连接均被阻止。实际从书架进入系统选书框，依次取消、选择到期书、缺许可书、有效书。Thorium 在自己的窗口提示口令，显示正文。翻页后关闭阅读窗口和书库，冷启动打开其收藏的同一本书，回到相同正文页。 |
| Readium 示例 APK 3.4.0 | 能导入书名，但打开该生产样书时报不支持其许可配置。产品入口选择正式阅读器。 |

有效样本来自发行方公开的互操作测试集。本次没有带正式生产签名的已到期完整书，也没有覆盖发行方联网撤销、续期、Cantook 实读、macOS 桌面实读或实体手机。上表到期书用于验证拒绝路径，生产样本用于验证实际授权阅读。[发行方样书及口令](https://www.edrlab.org/readium-lcp/testing-readium-lcp-compliant-devices/) · [封装规范](https://readium.org/lcp-specs/releases/lcp/latest) · [测试签发工具](https://github.com/readium/readium-lcp-server/tree/v1.14.0) · [旧许可原件](https://github.com/readium/go-toolkit/blob/6ee36623891670b0107672f71c4af495e9c33dc0/pkg/protection/lcp/testdata/edrlab-license.lcpl)

## 复核选择器

- Python 与桌面 Chrome：`python -m pytest tests/test_licensed_reading.py tests/test_epub_import.py`。自动化 Chrome 测试替代系统选书框和阅读器启动函数；上表的专用桌面验收使用真实选书框和正式阅读器。
- Android instrumentation：`com.webnovel.mobile.LicensedReadingDeviceTest`。第二项需单独安装能接收 EPUB 的 FBReader。书库选书、口令、翻页及冷启动另走完整发行版流程。

本次定向测试结果为 Python/Chrome 31 项、Android instrumentation 2 项，均通过。请求契约检查发现问题 0 个。Android 冷启动复读前后，显示页文字的 SHA-256 均为 `9d8d24843062937e253d8be5ed7fca647a8c5f0d858173bd9b82e90797fe2f6c`；Thorium 两次显示页的 OCR 文本逐字相同。
