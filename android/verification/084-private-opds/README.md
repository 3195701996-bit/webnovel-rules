# 私人 OPDS 取书与原页续读

2026-12-11，`feature/reader-4.0.0`，变更文件与已安装两只 APK 的摘要见 [build-receipt.json](build-receipt.json)。iQOO V2304A / Android 16 使用独立 `com.webnovel.mobile.inboxqa`，版本 `4.0.0-opds.13`、code 18013，仅为 QA；没有覆盖日常应用。

## 结果

| 检查 | 实际观察与范围 |
| --- | --- |
| [共享引擎、真实服务及 Chrome](shared-web-final.txt) | **176 通过，无跳过**。公共 OPDS、PSE/IIIF、原有 DAV、私人连接、凭据边界与备份。真实 Chrome 在 320 / 1180 宽度通过独立 HTTPS Komga 取回 CBZ、EPUB 并打开图页和正文；受控提供器另验 200% 字号及两窗口配置冲突。Browser plugin not available，使用仓库 Playwright。 |
| [Android 单元测试](unit.json) | **327 通过，无失败、无跳过**；[执行记录](unit-build.txt)。 |
| [真机取书](native-seed.txt) | **1 通过**。书架进入私人书目，错误密码被拒后修正，通过实际目录选择 CBZ、EPUB。重复取同一原件不新增另一部作品。漫画用进度条回第 1 页再定位第 2 页，核对画面中心与 `2/3` 原页进度；小说从目录选第 2 章，核对实际正文。两份原件摘要一致。 |
| [断源、新进程续读](native-cold.txt) | **1 通过**。关闭实际 Java 书库，主机 TCP 端口确认拒绝连接；强停 QA 应用，再启动独立仪器进程。本阶段未向进程添加测试 CA，实际中心仍为第二页橙色，显示 `2/3`；小说续读第 2 章，原件摘要保持一致。 |
| [旋转、换认证、移除](native-reconnect.txt) | **1 通过**。重新启动同一服务；编辑连接并旋转，保留编辑对象及非敏感字段，未提交密钥清空。改用实际 `X-API-Key` 后回到目录，同一连接修订号升为 2。取消移除保留连接，确认移除后连接数为零，已导入的小说仍从第二章读回。 |

测试对象是独立运行的 **Komga 1.30.2**，不是应用内返回的假书目。两册 CBZ 各含三个 386×570 PNG，依序为青、橙、深蓝；另有两章 EPUB。服务真实验证 Basic 与 API 密钥，主机用例核对所有六页、两个 CBZ 和 EPUB 的原始 SHA-256。无信任链及错误主机名均拒绝连接。

本轮私人网络为 **主机 HTTPS → USB reverse → 手机回环地址**，明确不是实体 Wi-Fi 局域网或公网自建书库的全覆盖。私有目录整份导入 EPUB/TXT/CBZ；不宣称私人 PSE/IIIF 逐页凭据已实现。完整范围见[接口说明](../../../docs/api/private-opds.md)。084 暂保留，后续的公网取书、局域网地址组合及最终冻结验收另列。

随后尝试实际公网源，textos.info 的[取书用例](public-textos-attempt.txt)与 Wolne Lektury 的[指定作品检索](public-wolne-attempt.txt)均在 `browse` 阶段出现引擎网关 45 秒未返回。没有将其计作通过。用例期间候选未保持在前台，源站网络、前台条件及读取期限仍需分别定位；现有历史公网成功记录不替代这次复验。

## 操作与复跑

服务启动工具为 `tests/private_opds_service.py`，需要独立下载并校验的 Komga JAR、Java 17 和 OpenSSL 3。它只监听本机，生成临时 CA 与测试凭据。Android 仪器用例只在 `.inboxqa` 且显式提供工厂夹具时执行；测试进程向标准 SSLContext 添加测试根，同时保留证书链、主机名验证，不安装系统 CA、不关闭 TLS 验证。

将工厂 JSON 及 CA 放到 QA 私有缓存：`private-opds-fixture.json`、`private-opds-authority.pem`，文件权限 0600。JSON 的 `url` 对应 USB reverse 地址。使用 [构建记录](build.txt)、[仪器包构建](build-tests.txt)及摘要里的 QA init 内容。三次分别执行：

```sh
adb -s DEVICE shell am instrument --no-window-animation -w -r \
  -e class com.webnovel.mobile.PrivateOpdsDeviceTest -e privateOpds PHASE \
  com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner
```

`PHASE` 依次是 `seed`、`cold`、`reconnect`。`cold` 前必须停实际服务并强停应用，之后恢复服务才执行 `reconnect`。iQOO 的系统安装与 QA 程序间打开确认按可见提示处理，不据“安装完成”提示判断候选身份；安装包摘要必须与主机一致。

## 调试记录与结论边界

早期出现保存已成功但未到预期页面、导入后未打开详情的超时；保留[导航记录](native-before-navigation-fix.txt)、[修改记录](native-before-atomic-navigation.txt)及[导入记录](native-before-import-navigation.txt)。当前代码把目标页面与关闭窗口作为一次状态更新提交。旧脚本同时存在点击禁用按钮、假定重开书目总在首页、对弹窗后方书架执行操作等问题，因此不把所有早期超时单独归因于产品。

早期按“屏幕任意位置有橙色”判断第二页，这会误把第一页底部露出的第二页计作成功；旧截图与旧续读结论不作为页码证明。当前用例要求**画面中心三分之一区域至少 90% 为目标色，并且原页标记为 `2/3`**，断源后在新进程先检查原停点，再唤出工具条。下面两张图已经替换为严格用例的截图。

书架顶栏在 360dp 真机上仍存在工具按钮挤压标题的问题，未被本轮取书验收覆盖为已修复。全项目冻结、正式包升级及其余十个补验编号仍继续。

本轮结束已移除两只 QA 包和专用 USB reverse，停止独立 Java 服务；日常应用仍为 3.0.0 / code 179。[清理核对](cleanup.txt)。

## 截图

取书后与断源新进程均为第二页：

![取书后第二页](opds084-seed-comic-page2.png)
![断源新进程续读第二页](opds084-cold-comic-page2.png)

![断源后小说第二章](opds084-cold-novel-chapter2.png)

真实 HTTPS 书目的 Web 窄屏入口和桌面正文：

![Chrome 窄屏书目](web-real-feed-320.png)
![Chrome 桌面正文](web-real-epub-1180.png)
