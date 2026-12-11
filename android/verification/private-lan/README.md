# 实体局域网私人书库验证

2026-12-11，iQOO V2304A / Android 16。只使用可清理的 `com.webnovel.mobile.inboxqa`，没有覆盖、卸载或清除用户日常的 3.0.0 / code 179。独立 Komga 1.30.2 在电脑的实际 WLAN 地址监听，手机通过同一局域网访问；没有使用 USB reverse。设备和构建摘要见 [build-receipt.json](build-receipt.json)。

## 样本与证据

独立提供器生成两卷原创画册，每卷三张 386×570 PNG，以及一本两章原创 EPUB。两卷的颜色依次相同，不能据此宣称有六种不同内容。六个文件按真实服务器册 ID、页下标分别核对原始 CBZ 中的 SHA-256；Android 另解码尺寸、像素并核对阅读器页码与中央画面。

测试信任只存在于当前测试进程：加载独立测试 CA，同时保留证书链和主机名验证，并核对 TLS 套接字实际对端为 LAN 地址。没有安装系统 CA、关闭 TLS 验证或修改手机 VPN。服务凭据与私钥不入库。

| 检查 | 已观察结果 |
| --- | --- |
| [共享引擎与 Chrome](home-core.txt) / [明细](home-core.xml) | 15 通过、0 失败、0 跳过；隔离 HTTP 提供器覆盖身份、密钥更新、浏览与进度重放。这 15 项本身不是实际 Komga 的证明。 |
| [iQOO 内嵌网络预算](embedded-network.txt) | 1 项通过，静默响应头与部分响应体均受总预算约束。 |
| [真实 LAN 首次连接](native-seed.txt) | 错误密钥拒绝，正确密钥连接；在线读至第 2/3 页，两卷下载完成，六页实际解码并与原始文件核对。 |
| [最终断源冷启动](native-cold.txt) | 实际服务停止，电脑与手机 TCP 均不可达；新进程从第 2 页续读并显示第 3 页，六个文件保持原样。活动关闭后独立核对[数据库与阅读页地址](offline-queue-proof.json)，两者均为第 3 页。 |
| [最终重连](native-reconnect.txt) / [服务器独立回查](server-accepted.json) | 新进程恢复第 3 页与 `3/3`，实际服务器确认第 3 页已读完，第二卷仍无已读记录。更新为另一把实际 API 密钥；取消移除后连接保留，确认移除后消失；本地仍显示第 3 页，六份文件摘要不变。 |
| [Android 单元测试](unit.json) | 330 通过、0 失败、0 跳过，含完整／部分末图、空占位及章尾边界。 |
| [API 36 阅读与预读回归](native-regression.txt) | 同一最终主 APK 上 18 项通过、无跳过，覆盖阅读页切换／重建、离线阅读、连续与翻页、窗口内预读和取消。需分阶段执行的偏好冷启动用例不混在本次选择中。 |
| [私人 OPDS 三阶段](opds-seed.txt) / [断源](opds-cold.txt) / [重连](opds-reconnect.txt) | 各 1 项通过，无跳过。Basic 错误凭据拒绝后从实际 LAN 导入 CBZ、EPUB；停服务并强停后新进程续读漫画第 2 页和小说第二章；改用实际 API 密钥并重建编辑页面，未提交凭据清空、修订号正确，移除后本地读回。 |
| [私人 OPDS 最终原件](opds-accepted-originals.json) | 在连接已移除后，另用 ADB 直接读取手机两份原件，SHA-256 与实际提供器逐一匹配。[此前旁证](opds-original-proof.json)保留。 |
| [当前公网实取](public-device.txt) | 同一 iQOO 候选包在前台搜索 Wolne Lektury 的《Latarnik》，导入完整 EPUB 并从本地章节核对波兰语正文，1 项通过、无跳过。[电脑当次请求](public-host-current.json)另有三个目录解析成功，Unglue.it 在 8 秒预算内超时。此前 502 不能继续当作当前结论，也不将目录解析单独算作取书通过。 |

## 无效诊断与脚本修正

[最初只等待书架的诊断](first-shelf-check.txt)把恢复的沉浸式阅读页误认成空白；[当时画面](reader-during-shelf-check.png)与[再次核对画面](restored-reader.png)均为实际画册。已删除错误诊断用例并撤回未经证实的初始化改动，生产代码没有因此变化。

[首次连接脚本失败](native-before-return-fix.txt)来自系统返回键先隐藏阅读栏，脚本却等待详情。[启动导航](reconnect-before-root.txt)还需等待实际页面就绪，并兼容从恢复阅读页[直接返回书架](reconnect-before-direct-root.txt)。[早期探针错误](cold-before-probe-fix.txt)已修正，断源阶段最终要求第 3 页本身落入数据库及阅读页存储，避免把上一页的队列记录当作成功。Vivo 对 AndroidX 测试辅助活动的拦截不属于读书流程；最终脚本沿用既有测试的手动生命周期方式，只启动当前 QA 应用，不再引入该辅助活动。早期的整体耗时包含启动拦截，最终脚本耗时也不能视为来源或阅读性能。

两项预读回归的[初次失败](native-before-panel-selector-fix.txt)是工具面板和底栏同时存在同名控件。最终按实际面板定位，保持原来的请求范围、原页和重建断言，18 项重跑通过。

## 验收中发现的实际进度回退

[修正前重连](reconnect-before-progress-fix.txt)与[服务器独立回查](server-before-progress-fix.json)记录了第 3 页退回第 2 页。卷轴末图比视口短，列表会补入前一页的尾部；原逻辑只看首个可见条目。当前改为完整可见的末图拥有进度，图片仍有未显示部分时继续沿用原先的首条定位。这一判定也用于引擎不可用的磁盘阅读路径。

初次调整还依赖能否继续滚动，但末图下方的章尾按钮会受阅读栏显隐影响，[重开检查仍失败](reconnect-before-tail-action-fix.txt)。最终判定只依据末图的实际可见边界，不把章尾按钮视为额外阅读页。新进程重开时要同时核对原第 3 页画面、`3/3` 标签及实际服务器回执；仅队列清空不够。

随后[原生重开检查](reconnect-before-overlay-fix.txt)与[实际控件坐标](controls-before-overlay.xml)进一步确认：工具栏出现会缩小视口，把完整末图裁成部分可见，逻辑进度随之改变。现在正常阅读和磁盘降级阅读都让上下栏浮在画面上，画布只扣除系统安全区域；显隐工具栏不再改变其尺寸。最终真机脚本在每次显示工具栏前后比较实际画布边界，保持原页、页码和进度断言。

另查 Web 的 `templates/manga_reader.html::currentPage`：它使用显式选页定位、35% 视口锚点及文档末尾判定。本次生产修改限定 Android，正式冻结仍须复验双端。

家庭书库三个阶段与公网使用 [build-receipt.json](build-receipt.json)，私人 OPDS 三阶段使用 [opds-build-receipt.json](opds-build-receipt.json)；两组主 APK 相同，测试 APK 分别核对。私人 OPDS 同样改用手动生命周期启动，页面重建仍由实际 `Activity.recreate()` 完成，未用假密码字段替代。测试导航辅助方法只放宽到它实际使用的 `ComposeTestRule` 接口，操作和定位断言保留。

[早期私人 OPDS 脚本](opds-before-noop-fix.txt)把滑杆保持原值返回 false 当作失败，现保持实际原图断言，不把无变化认作错误。[带残留阅读页的启动](opds-before-fresh-seed.txt)在页面尚未就绪时点中央，本次最终三阶段从单独的 QA 初始状态依次执行，不借用该失败作通过证据。以上是专项验收，不代替正式包全量回归和用户书库升级。

[清理回执](cleanup.json)：独立 Java 服务及本次模拟器已关闭，手机 owner 0 的 QA 与测试包已卸载，所建调试转发不再存在。日常应用仍为 3.0.0 / code 179，没有卸载或清除其数据。

![重连后的实际服务器进度](home-server-progress.png)
![移除连接后本地第 3 页](home-removed-local-page3.png)
