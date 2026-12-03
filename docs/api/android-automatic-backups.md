# Android 自动备份

设置 › 备份与恢复 › 自动备份。首次选择系统文件夹、允许持久读写，再保存计划。可选每天或每周，每个目标目录保留 2–7 份，默认 3 份。立即备份使用已保存的目录。关闭计划后仍可查看恢复点。

Android 通过持久化的 `JobScheduler` 周期作业执行备份，普通进程退出后仍可运行。系统决定具体执行时机。强行停止后，重新打开应用会核对系统登记。选择云盘时，实际读写还取决于文档提供方。[系统周期调度](https://developer.android.com/reference/android/app/job/JobInfo.Builder#setPeriodic(long,long)) · [目录持久授权](https://developer.android.com/training/data-storage/shared/documents-files#persist-permissions)

## 恢复点和轮转

每次先生成独立的 format 1 ZIP，按恢复流程校验清单与条目，再把 ZIP 写成目标目录中的新文件。重新读取目标文件、核对整包 SHA-256 后才登记为成功。轮转只处理本应用在同一目录登记、且摘要仍匹配的旧文件。其他文件与用户后来改动的副本会保留。

最近成功的恢复点还有一份应用私有副本。目标目录授权丢失时可直接从这份副本恢复。较早的恢复点需要重新取得原目录读取权限。卸载应用会删除私有副本，用户所选目录里的 ZIP 可以通过「从备份恢复」手动打开。

选择恢复点或打开系统选取的 ZIP 后，预览会显示时间、文件数、体积，以及与本机逐项对照的差异。可先在临时库试恢复、读回批注和进度，或取消返回。确认前如已修改记录，需要重新预览。确认后停下本机引擎，复核同一份 ZIP，按原恢复事务写入，再启动引擎。包中包含配置、书源、分组与阅读记录等白名单项。小说原文、漫画章节图片等需另行导出。[Android ZIP 读写与事务](../../android/app/src/main/java/com/webnovel/mobile/Backup.kt) · [调度与轮转](../../android/app/src/main/java/com/webnovel/mobile/AutoBackups.kt)

## 合成数据验收

使用 API 35 专用模拟器 `ReaderBackup083`。以 Gradle 初始化脚本把 debug 的 `applicationIdSuffix` 设为 `.backup083qa`，安装应用和 androidTest APK，然后运行 `python3 android/tools/verify_auto_backup.py --serial emulator-端口`。可传 `--sample 新文件.zip` 导出本次实际恢复的 Android 样包。

回归通过系统目录选择器授权，生成两份备份。在应用进程退出后由系统执行已登记的周期作业，验证第三份替换最早的一份、目录中的无关 ZIP 保留。脚本用 `cmd jobscheduler run` 提前调度这一次。用不合法的来源分组触发校验失败，随后撤销真实目录授权，在本机预览并恢复分组、章节名与进度。桌面生成的 v1 测试包也经过 Android 的实际预览和恢复。[设备测试](../../android/app/src/androidTest/java/com/webnovel/mobile/AutoBackupDeviceTest.kt) · [冷进程验收](../../android/tools/verify_auto_backup.py)
