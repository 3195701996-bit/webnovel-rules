# 本人授权的本地 EPUB

书架的“打开本地授权书”接受 Readium LCP EPUB。应用只读文件类型、加密清单、内嵌许可及日期。发行方阅读器负责验证签名、口令和实际阅读权利，并保存进度。首开是否需要联网、有效期内能否继续离线读，取决于发行方许可及阅读器。单独选择 LCPL 可以查看到期提示；有许可尚缺书包时，界面提示向提供方取得完整 EPUB。

- Android 的普通书架和离线书架都支持系统选书。界面列出已安装且能处理本地 EPUB 的 FBReader 或 Cantook。确认后，指定阅读器只收到所选文档的临时读权限。
- 本机 Web 服务在 macOS 支持安装于 `/Applications/Thorium.app` 的阅读器。系统选书框中的文件路径留在本机，无需上传。本机服务只接受回环、同源书架发起的选书操作。
- Windows 增加官方 NSIS 安装版的自动交接路径：定位当前用户或 Program Files 中的 Thorium，调用系统 Windows PowerShell 的原生选书框，再把完整文件名作为独立参数交给该阅读器。取消不启动阅读器，中文、空格与命令字符不作为脚本执行。Windows 实际操作尚待补验；仅安装 Microsoft Store 版、远程访问、无图形桌面或缺少组件时，Web 仍说明如何在本机授权阅读器中直接导入。本次覆盖 LCP EPUB；Adobe ACSM/ADEPT、Kindle、LCP PDF 和有声书均在范围外。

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
| 历史记录：Ubuntu 24.04 ARM64，Thorium 3.5.1（Linux 支持已取消） | 专用虚拟机使用空书库和无宿主目录挂载的桌面，会话进程的非回环 IPv4/IPv6 出站连接均被阻止。实际从书架进入系统选书框，依次取消、选择到期书、缺许可书、有效书。Thorium 在自己的窗口提示口令，显示正文。翻页后关闭阅读窗口和书库，冷启动打开其收藏的同一本书，回到相同正文页。 |
| Readium 示例 APK 3.4.0 | 能导入书名，但打开该生产样书时报不支持其许可配置。产品入口选择正式阅读器。 |

有效样本来自发行方公开的互操作测试集。本次没有带正式生产签名的已到期完整书，也没有覆盖发行方联网撤销、续期、Cantook 实读或实体手机。上表到期书用于验证拒绝路径，生产样本用于验证实际授权阅读。[发行方样书及口令](https://www.edrlab.org/readium-lcp/testing-readium-lcp-compliant-devices/) · [封装规范](https://readium.org/lcp-specs/releases/lcp/latest) · [测试签发工具](https://github.com/readium/readium-lcp-server/tree/v1.14.0) · [旧许可原件](https://github.com/readium/go-toolkit/blob/6ee36623891670b0107672f71c4af495e9c33dc0/pkg/protection/lcp/testdata/edrlab-license.lcpl)

## 2026-12-11 桌面补验

macOS 使用官方 Thorium 3.5.1 arm64，DMG 摘要与 GitHub Release 对上，代码签名、公证检查通过。在独立空书库中，真实原生选书框导入同一生产配置样书，发行方公开口令解锁后显示正文，点击下一页后退出。重新启动进程，从 Thorium 的“Resume reading”打开后，实际显示相同正文页；两次持久化 locator 的 CFI、CSS 位置和 progression 均相同。[回执与摘要](macos-20261211/receipt.json) · [原位置](macos-20261211/online-location.json) · [重开位置](macos-20261211/cold-location.json) · [实际续读画面](macos-20261211/mac-resumed.png)。

这次仍未完成 macOS 的整个书架交接：从开发工具启动的 Web 服务所弹出的 osascript 选书框继承了受保护的宿主身份，电脑控制插件不能操作该窗口，请求超时。阅读器自身导入成功不能替代这一项。尝试只为阅读器进程阻断外部网络时，macOS 外层 sandbox 与 Chromium 子进程沙箱初始化冲突，进程退出 133；[失败日志](macos-20261211/thorium-offline.txt)保留，不关闭 Chromium 沙箱、不修改系统网络、VPN 或时钟，也不计为离线通过。失败后工具自动打开的默认空书库已在核对无出版物后移至隔离目录；原测试书库及用户文件保留。

Windows 路径的取消、中文文件名、指定阅读器、组件缺失和启动失败已加入契约测试。与原 EPUB 导入回归合计 [35 项通过、0 跳过](macos-20261211/windows-contract.txt)。它验证 Python 分支及命令边界，未使用 Windows 的真实 PowerShell 和选书框，不计为 Windows 端到端通过。安装目录依据 [Thorium 3.5.1 配置](https://github.com/edrlab/thorium-reader/blob/v3.5.1/package.json)，选书使用 [Windows OpenFileDialog](https://learn.microsoft.com/en-us/dotnet/api/system.windows.forms.openfiledialog)。

128 继续保留三组未决：macOS 从书架交接及离线复读、Windows 实际交接、生产签名过期整书。正式冻结与升级发布门不受专项结果替代。

随后使用单独的 AppKit 测试启动器和空数据目录再验 macOS 原生交接。实际 osascript 和系统 `Open and Save Panel Service` 均被创建，面板归属于独立启动器；电脑控制接口仍不能把该 XPC 服务定位为可操作应用，返回 `kLSApplicationNotFoundErr`。因此最初宿主进程身份并非唯一限制，本项继续未通过。测试选书进程、服务和启动器均已关闭，记录见[系统面板限制](macos-20261211/picker-limitation.json)。

Windows 增加[独立原生验收脚本](../../../tools/verify_licensed_windows.py)与[Windows 流程](../../../.github/workflows/licensed-windows.yml)：真实 Web 书架触发系统选书框，使用未修改的官方 Thorium 3.5.1 和发行方样书，依次验证取消、过期、缺许可、中文文件名、实际解锁翻页及新进程原位续读。脚本与流程存在不代表操作通过；以运行的退出码、原生截图和结果文件确认。

## 复核选择器

- Python 与桌面 Chrome：`python -m pytest tests/test_licensed_reading.py tests/test_epub_import.py`。自动化 Chrome 测试替代系统选书框和阅读器启动函数；上表的专用桌面验收使用真实选书框和正式阅读器。
- Android instrumentation：`com.webnovel.mobile.LicensedReadingDeviceTest`。第二项需单独安装能接收 EPUB 的 FBReader。书库选书、口令、翻页及冷启动另走完整发行版流程。

本次定向测试结果为 Python/Chrome 31 项、Android instrumentation 2 项，均通过。请求契约检查发现问题 0 个。Android 冷启动复读前后，显示页文字的 SHA-256 均为 `9d8d24843062937e253d8be5ed7fca647a8c5f0d858173bd9b82e90797fe2f6c`；Thorium 两次显示页的 OCR 文本逐字相同。

## Windows 原生补验完成（2026-12-11）

真实 Windows 系统选书框与官方 Thorium 3.5.1 已完整通过取消、过期拒绝、缺许可、中文文件名交接、生产配置样书解锁翻页及新进程原位恢复。回下载后独立核对完整正文区域，像素差为 0，locator 与恢复前相同。[步骤、截图与回下载回执](windows-20261211/README.md)。本轮未阻断 Windows 网络，不能当作 Windows 离线验收。

上文“Windows 实际交接待补”及“三组未决”保留历史过程，当前未决为两组：macOS 从书架交接及离线复读、生产签名的过期整书。有效 154 项、153 项已有阶段操作结果的功能计数不变，128 尚未整项完成。

## 平台范围调整

2026-12-11 用户取消 Linux 用户端适配与验收。已移除 Linux 的 Zenity 选书和 Thorium 自动交接入口，不再要求为 Linux 修复浏览器、OCR、原生控件或布局兼容。Android 本身需要的共享引擎和构建基础设施保留。历史 Ubuntu 操作结果保留为历史记录，不是当前支持承诺。macOS、Windows 和 Android 的本人授权书入口继续按各自记录验证。

## macOS 书架原生交接补验（2026-12-12）

真实窗口检查发现系统选择器未主动置前。现在选书脚本先 `activate`，控制器仅核对它确已在前台，不代替产品激活。隔离 AppKit 启动真实 Web 服务，Chrome 书架依次完成取消、过期受限样本拒绝、缺许可拒绝、有效生产配置样书交接；三个原件摘要均未变化。Thorium 自己提示口令，输入发行方公开测试口令后显示正文，实际翻到下一页。退出整个阅读器，再由新进程从书库封面重开，locator、分页位置和完整正文区域像素一致。该次 LaunchServices 交接新建的默认书库只有公开样书；未使用用户私人书库。

[回执与源码摘要](macos-20261212/receipt.json) · [退出前位置](macos-20261212/handoff-online-location.json) · [新进程位置](macos-20261212/handoff-cold-location.json) · [正文像素比较](macos-20261212/cold-comparison.json) · [复读画面](macos-20261212/mac-handoff-resumed.png)。旧版电脑控制接口失败保留为历史记录，当前原生交接已通过。macOS 严格断网复读和正式生产签名过期整书仍待补，128 不因此记为整项完成。测试后关闭本次 Thorium、选书进程及 AppKit 服务，未更改系统网络、VPN、时钟或安全设置。

## 实现状态与未覆盖组合（2026-12-12）

[独立只读范围复核](scope-audit-20261212.json)区分原任务与追加的两个具体外部测试组合。本项在已声明的本人本地 Readium LCP EPUB 选书、元数据预检及交接范围内已实现；有效、过期与缺失许可都有实际路径，Android 正式阅读器有断网实读。macOS 和 Windows 的正文及冷启动证据标为联网操作。

macOS 严格阻断外网的复读和正式生产签名过期整书仍未覆盖，不记为通过；当前缺少对应环境／样本，未据此复现产品故障或确定缺失实现。阅读权利及离线可用性仍由发行方许可和独立阅读器决定。开发编号可登记范围内已实现，测试覆盖继续开放；这不替代最终准确源码 CI、保留数据升级及发布门，也不对外承诺这两种组合已经验证。M0 及各轮失败记录保留。
