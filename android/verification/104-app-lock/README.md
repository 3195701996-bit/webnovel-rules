# Android 应用锁验收

应用代码固定在 `eda92d1d8487284818ca757c2c3cd2f80381fd8e`。QA APK 的构建标识为 `dirty=clean`。设备为专用 Android 15 / API 35 arm64 模拟器 ReaderLock104，窗口宽 320 dp。

| 操作 | 设备读回 |
| --- | --- |
| 设置 › 隐私 › 应用锁 | 初始关闭。无设备凭据时提示设置系统屏幕锁；取消开启保留关闭状态。系统 PIN 验证成功后保存所选时机。 |
| 冷启动与切换应用 | 冷启动先验证。选择立即锁定后，最近任务卡遮挡，直接点回仍需验证。选择 1 分钟时，短暂离开可回原页，离开 63 秒后从搜索快捷方式返回要重新验证。 |
| 每日阅读提醒 | 点击系统通知栏中的合成书提醒，先出现锁屏。验证后落到《水准路线复测》。 |
| 外部与内部入口 | 冷启动搜索快捷方式取消验证后可重试。系统文本分享验证后显示传入的原网址。EPUB 更新、分卷导出的冷启动入口也先显示锁屏。 |
| 关闭与指纹 | 取消关闭后原设置仍有效；凭据确认关闭后冷启动可直接进入。经系统设置录入虚拟指纹，用它开启应用锁并在进程退出后解锁。 |

系统最近任务在 API 35 上可以显示实时窗口。实测单用 `setRecentsScreenshotEnabled(false)` 仍能看见设置页，因此开启时同时使用 `FLAG_SECURE`。普通截屏也受限。[最近任务实拍](recents.png)

合成书《成人测绘员外业手册-2ba21278》在开启前和确认关闭、冷启动后读回相同章名，两份章节缓存的 SHA-256 分别为 `a5a74371f361b97242d0b0750cedca062782610d793c99557e39d690ad369177`、`6f98d34a88d9e54aacb67400922836096ab04b0474539a3dd10520764fded472`。

[专用设备回放结果](device-run.txt)的 11 项均通过。两个原生夹具的 runner 都返回开始和通过状态。原有设置、快捷方式、系统分享、EPUB 更新、分卷导出及每日提醒组合在单独安装的 `.inboxqa` 上实际通过 21 项，1 项依赖 `captureLive` 外部 HTTP 站点的用例按默认设置跳过。JVM 309 项、Android 边界 Python 回归 7 项通过，请求与响应契约检查均为 0 个问题。

## 复跑

在空的 ReaderLock104 模拟器安装带 `.lock104qa` 应用 ID 后缀的 debug 与 androidTest APK。在项目根目录执行以下命令。指纹录入使用英文版 API 35 系统设置。脚本通过系统验证窗口输入临时 PIN，结束时清理该 PIN 和 QA 应用数据。

```sh
python android/tools/verify_app_lock.py --adb "$ANDROID_HOME/platform-tools/adb" \
  --serial emulator-5640 --fingerprint --evidence /tmp/reader-lock-evidence
```

锁定时机包括立即、1 分钟和 5 分钟。计时采用系统单调时钟，本次实际跨越的是 1 分钟阈值。API 24–28 使用系统设备凭据确认页，API 29 起使用系统生物验证提示框并允许设备凭据。旧系统及厂商真机未做设备验收。[Android 系统验证接口](https://developer.android.com/reference/android/hardware/biometrics/BiometricPrompt.Builder)
