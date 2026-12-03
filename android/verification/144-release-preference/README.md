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

集成基线为 `84734da8`。在同一 API 35 模拟器和带内嵌服务的独立包上，除以上两段外，再执行以下用例。每轮使用新样书。样本包括第 1、2 话的两组简中和英文发布，第 3 话只由船厂译组发布。

```sh
adb -s "$serial" shell am instrument -w -e class "$suite#preferenceChangeInvalidatesVisibleAndInFlightDownloadPreviews" "$runner"
```

| 操作 | 可复核的断言 |
|---|---|
| 展开河口译组的 2 项待下载清单，在详情改选船厂译组 | 旧清单和确认按钮消失，没有创建任务。 |
| 保留已从真实服务返回的检查结果，切回河口后才让旧结果送达 | 等旧检查协程结束，旧清单和确认按钮仍未出现。 |
| 再生成河口的 2 项清单，通过同一本书的正式接口改选船厂，再点原确认按钮 | 详情收起清单，实际任务状态为 `idle`，下载提交为 0。 |
| 按新的偏好重查，展开并确认船厂的 3 项 | 恰好提交 1 次，任务完成。提交与任务内的 3 个发布 ID 均属船厂，3 份本地清单各含 2 页。再次检查显示已是最新。 |

确认时 Android 会重新读取该书的本地偏好。当前下载接口分开执行偏好读取和任务提交；跨客户端在两次请求之间同时写入时，没有服务端原子校验。
