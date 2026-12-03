# Android 单书译本偏好验收

打开 MangaDex 漫画详情的「更多操作 → 单书译本偏好」。选择语言、首选译组，以及首选缺话时等待或允许同语言替代。「刷新译本目录」会重新获取来源资料，可用于早期缓存。完整目录的发布行显示语言与译组，点选后按该行的发布 ID 打开。

## 复现

使用联网的 API 35 隔离模拟器，按 [独立包构建步骤](../142-repeated-footers/README.md) 构建并安装带 `.inboxqa` 后缀的应用及测试包。指定模拟器序列号执行以下两段设备测试。

```sh
serial=emulator-5680
runner=com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner
suite=com.webnovel.mobile.MangaReleasePreferenceDeviceTest
adb -s "$serial" shell am instrument -w -e class "$suite#saveStrictPreferenceAndBookmarkAnotherTranslation" "$runner"
adb -s "$serial" shell am force-stop com.webnovel.mobile.inboxqa
adb -s "$serial" shell am instrument -w -e class "$suite#reopenAllowFallbackAndReturnToBookmarkedRelease" "$runner"
```

每次首段运行创建一部独立的水文图志。同一话由两个简中译组和一个英文版发布。测试控制样书的源站目录和图像，使用应用内实际 MangaDex 适配器、Flask、收藏检查、通知、下载器和页书签。备用译本的第 2 页有独有的深绿色，翻回书签后从阅读器截图识别。

## 2026-12-02 实测

以共享提交 `d5ad14cf` 构建。隔离 API 35 模拟器上两段设备测试分别通过，耗时 39.654 秒和 71.075 秒。单书备份、发布标识与下一条未读回归共 7 项通过。

| 场景 | 实测结果 |
|---|---|
| 旧目录、明确刷新 | 默认打开读本机，源站目录读取次数不变。点击刷新后显示语言和译组，可选简体中文和「河口译组」。新开另一部书仍是全部语言。 |
| 等待首选译组 | 第 2 话有两份简中和一份英文，第 3 话只有备用简中。连续检查两次，仅有第 2 话首选发布的一条通知、一份两页下载。收藏未读为 2，即首选第 1、2 话。 |
| 强停再开、允许替代 | 新进程打开时仍显示简体中文、河口译组和等待策略。改为允许替代，第 4 话只有备用简中和英文，连续检查两次仅收到备用简中的一条通知和一份两页下载。 |
| 手动打开其他版和页书签 | 等待首选时仍可从完整目录打开船厂译组第 1 话，英文无组信息的行显示「未知译组」。将船厂版第 2 页存为书签，进程重开并从河口版进入书签，实际返回船厂版相同发布 ID 和绿色第 2 页。 |

「下一条未读」使用当前完整目录、缓存偏好和 Android 内嵌的共享 `server.manga_releases.select`。完整目录手选及逐话翻阅继续按原发布 ID 工作。模拟器从船厂版书签连续点两次「下一条未读」，实际显示河口译组第 2 话、仅有船厂译本的第 3 话。验收逐次核对已解码页面的发布 ID。

## 2026-12-03 M2 集成复验

初次集成基线为 `84734da8`，最终在主开发提交 `ade9e981` 上复验。其共享提交 `4235b1aa` 与 `a2e584ea` 的补丁一致。在同一 API 35 模拟器和带内嵌服务的独立包上，除以上两段外，再执行以下用例。每轮使用新样书。样本包括第 1、2 话的两组简中和英文发布，第 3 话只由船厂译组发布。

```sh
adb -s "$serial" shell am instrument -w -e class "$suite#preferenceChangeInvalidatesVisibleAndInFlightDownloadPreviews" "$runner"
```

| 操作 | 可复核的断言 |
|---|---|
| 展开河口译组的 2 项待下载清单，在详情改选船厂译组 | 旧清单和确认按钮消失，没有创建任务。 |
| 保留已从真实服务返回的检查结果，切回河口后才让旧结果送达 | 等旧检查协程结束，旧清单和确认按钮仍未出现。 |
| 再生成河口的 2 项清单，通过同一本书的正式接口改选船厂，再点原确认按钮 | 详情收起清单，实际任务状态为 `idle`，下载提交为 0。 |
| 在确认已核对修订号后暂缓发出请求；另一端改为河口，再改回船厂；随后放行原请求 | 发出的是预览时的原修订号。真实服务返回 HTTP 409、`stale_release_preference`，任务仍为 `idle`，源站取图为 0。界面收起清单并要求重新检查。 |
| 按新的偏好重查，展开并确认船厂的 3 项 | 新预览与新提交的修订号一致。仅创建 1 个任务且已完成。提交与任务内的 3 个发布 ID 均属船厂，3 份本地清单各含 2 页。再次检查显示已是最新。 |

MangaDex 的检查使用 `check-update?release_tracking=1`。服务端在完整目录上按偏好筛选缺章；Android 保留本次响应的 `release_revision`。点确认时先读取 `release-preference?revision_only=1`，随后在下载请求中原样带回预览修订号。服务端在同一把锁下完成核验和入队。首次未设置偏好的空字符串也是有效修订号。

请求契约审计可从 Kotlin 的 PUT 调用跟到单书 `/api/manga/mangadex/*/release-preference`，并抽取 `language`、`group_id`、`allow_fallback`。设备用例通过这一入口保存，随后通过正式 GET 读回选择。下载确认携带 `title`、`cover`、`chapters` 及原 `release_revision`。
