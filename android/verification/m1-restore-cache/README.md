# M1 恢复与同步后的离线缓存

2026-12-03。样本为自制的《港区测线》色板漫画和《独立测线手记》文本。桌面使用临时书库、Chrome 158.0.8127.91 和回环 WebDAV。Android 使用新建的 API 35 ARM64 模拟器。书源不可达，手机关闭 Wi-Fi 并开启飞行模式。取书时只向测试 WebDAV 建立显式连接。

| 入口 | 操作 | 核对结果 |
| --- | --- | --- |
| 081 · 私人阅读备份 | 两套库分别打开同一版本。漫画从第 30 话回读第 12 话，接收端另读第 7 话。在浏览器中预览，选择采用文件位置，再重放两次。分别使用原封面和接收端另选的橙色封面。 | 两次重放均导入 0 条。续读为第 12 话，已读恰为 7、12、30。接收端封面地址及内容、CBZ 原件和全部 30 张页图均保留。断网打开第 12 话，画面像素与对应色板一致。 |
| 081 · Android 系统文件选择器与电脑 | 手机收到电脑第 30 章记录，回读第 12 章 9%，删除书签并修改笔记。电脑同时将第 30 章读至 94%，逐项解决冲突后回传手机。 | 两端均在第 12 章 9%。手机再导入两次都为 0 条变更。手机原 TXT 的 SHA-256 与输入一致，恢复前后文本文件的摘要和修改时间相同，离线接口读到了第 12 站正文。 |
| 082 · 从本人 WebDAV 取回 | 原库的完整章节在正式下载目录，唯一封面在浏览缓存的旧来源别名目录。接收库已有一部同名、不同版本的本地漫画。用“取回”预览并确认，再次取回同一包。 | 新书封面和原页均可打开，重复取回保留文件编号、修改时间及摘要。原有同名作品仍显示自己的封面和页图。原库重复导入未带封面的旧包也保留已存封面。 |
| 082 · 同一来源地址确实换图 | 将青色封面替换为兰紫色，保留相同来源地址，正式目录同时留有一张零字节未完成封面。分别导入已有旧图的书库和空库。 | 旧库报告文件冲突，确认返回 409，旧图仍可读。空库得到与源端当前实际显示一致的兰紫色封面和完整章节。Android 另用原青色包从浏览入口取回，撤去 WebDAV、强停应用，从已缓存书架重新打开，屏幕呈现青色封面和金色正文。 |
| 083 · 自动备份与恢复 | 修改进度以后，桌面的下一次备份触发 SQLite 空间不足。Android 撤销备份目录授权，下一次备份失败。分别确认恢复最近成功点，覆盖自选封面完全相同和已经换图两种情况。 | 相同记录保留原磁盘文件，真正换图后，桌面恢复青色封面，手机恢复绿色封面。自选封面、作品原封面、原始 CBZ 和下载页分别核对。手机恢复后从书架进入详情和阅读器，屏幕显示备份的绿色封面、蓝色原页。 |
| 129 · 找回其他版本的阅读位置 | 从同名修订版详情选择旧版本、目标章节和旧章内位置。先查实际已读，再打开目标页。Android 同时走纯磁盘和本机引擎两种阅读路径。 | 预览不改位置。确认保留旧版进度，修订版实际已读集合仍按原记录计算。桌面分别打开两版第 2 话，像素和各自原件一致。Android 核对修订版封面、原始 CBZ 及全部 JPEG 的文件编号、修改时间和 SHA-256，目标第 2 页与自制样本逐字节对应。 |

## 两个已复现的问题

- 082 原库离线封面为 HTTP 200，新库确认导入成功后同一接口为 404。转移包现选择阅读器实际使用的来源封面，沿用原有文件类型和版本冲突检查。青色 PNG 的 SHA-256 为 `434002d5a59d553a96d4990af48ec7f0e7b9abba442ce187ad4dfdb02fae22ad`，金色页图为 `bc341bdcbd5739a964274364fa8492f0a857da60657d999658f9bcdb750be508`。两项均与接收模拟器私有目录中的文件一致。
- 083 桌面和 Android 恢复字节完全相同的自选封面时，都会替换承载图片的个人资料文件。手机修复前的一次观察为 inode 从 368667 变为 368763。两端现在先校验整份记录，内容相同即保留原件，发生变化仍走原有事务。配置备份的范围和文件格式沿用原契约。

## 定向复验

[实际运行结果与设备文件摘要](results.txt)

[隔离库与 Chrome](../../../tests/test_restore_cache_preservation.py) · [手机与电脑交换](../../../tests/test_reading_sync_android.py) · [Android 私有取书](../../app/src/androidTest/java/com/webnovel/mobile/PrivateBookRetrievalDeviceTest.kt) · [Android 恢复点](../../app/src/androidTest/java/com/webnovel/mobile/AutoBackupDeviceTest.kt) · [Android 位置找回](../../app/src/androidTest/java/com/webnovel/mobile/ReadingPositionDeviceTest.kt)

桌面和共享引擎以 `e7151612` 为集成基线，九个定向测试文件共 **59 项通过**。其中本轮六项另行启用浏览器请求监测后全部通过，浏览器和服务端对书源的请求均为零。Android 081 的系统文件选择器往返用例在 `26b58b63` 基线上通过。082 的取回与停机重开、083 的撤权恢复、129 的同名异版续读在 `e7151612` 基线上分别执行。此外，Android 的恢复事务和自选封面备份两组单元测试共 **13 项通过**。

桌面可从仓库根目录运行以下用例。六个新增场景同时限制服务端对外连接，并核对本地读取的实际内容。

```sh
python -m pytest -q tests/test_restore_cache_preservation.py tests/test_book_transfer.py \
  tests/test_private_book_transfer.py tests/test_reading_sync.py tests/test_reading_sync_web.py \
  tests/test_auto_backups.py tests/test_auto_backups_web.py \
  tests/test_reading_position.py tests/test_reading_position_web.py
```

Android 081 使用 `WR_BACKUP_QA_SERIAL` 指向独立的 ReaderBackup081，运行上述手机与电脑交换用例。082 用例可通过 `WR_M1_PACKAGE_DIR` 将桌面测试生成的真实包写入一个空目录，供仓库的 `tests/wnbook_dav_fixture.py` 提供。ReaderBooks082 先运行 `receiveSplitCoverPackage`，再断开设备的 WebDAV 端口转发、强停应用并运行 `openSplitCoverPagesWithoutDav`。083 运行 `restorePreservesUnchangedCoverAndReopensDownloadedPages`，129 运行 `recognizedMangaCursorOpensOriginalPageWithoutInflatingOfflineUnreadBadge`。

公网书源、真实用户库、整库媒体备份和发布版全量回归均在本次范围之外。083 的断网阅读依赖本机原已下载的媒体。将完整离线书取到空库由 082 的单书包承担。
