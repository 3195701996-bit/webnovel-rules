# DAISY 目录的 TalkBack 操作与音频焦点

2026-12-11，Android API 35 隔离 AVD，TalkBack 15.0.0.639625893、Google TTS，候选应用使用 `.inboxqa` 包。手机设置和日常书库没有参与。已安装应用及仪器 APK 的摘要见 [installed-apks.txt](installed-apks.txt)。

## 实际结果

同一份自制 DAISY 2.02 样书有三级目录，以及上篇、下篇各一个「海湾」。启用真实 TalkBack，在系统可访问节点上移入读屏焦点后，按 TalkBack 进程读取其实际 `SpeechControllerImpl` 输出，不使用应用自报的朗读文本。

- 上篇反馈含「海湾」「3 级」「沿海 / 上篇 / 海湾」和当前章节状态。
- 下篇反馈含「海湾」「3 级」「沿海 / 下篇 / 海湾」。
- 通过 TalkBack 双击分别选择，两次保存的书内位置分别为 0、1,000 毫秒。随后实际播放、暂停，离开重开核对停点，并跨音轨播放到全书结束。

[实际反馈](speech-feedback.txt)保留本次运行的两处输出。本测试确认读屏反馈及操作链，不评价不同语音包的发音品质。

## 发现并修复的播放问题

原播放器把所有负音频焦点通知都处理为 `pause()` 并放弃焦点。TalkBack 的短暂发声也会触发这条路径：目录反馈和选章已成功，点击播放后却很快重新暂停，后续找不到暂停按钮。[修复前记录](before-focus-fix.txt)

现在单独处理 `AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK`，临时将录音音量设为正常值的 20%；收到 `AUDIOFOCUS_GAIN` 恢复。切换 DAISY 音轨创建新解码器时也沿用当前降音状态。其他负焦点通知继续暂停；归还焦点不会擅自恢复已经停止的录音。

这区分了平台的降音与停止请求。语音内容不会获得系统自动降音，本播放器显式处理相应回调。[Android 音频焦点指南](https://developer.android.com/media/optimize/audio-focus)

## 回归范围

`AudiobookDeviceTest` 六项在同一 AVD 全部通过，用时 58.911 秒，包括真实 TalkBack、普通及损坏 DAISY、暂停回听、MP3/M4B 导入、版本冲突和真实音频焦点交接。焦点用例申请临时降音，核对系统媒体仍在播放且界面时钟前进；再申请永久焦点，核对停止、归还后保持停止，用户明确点击后才能继续。[设备日志](device.txt) · [设备用例](../../app/src/androidTest/java/com/webnovel/mobile/AudiobookDeviceTest.kt)

Android JVM 327 项通过。[构建与单元测试](unit.txt) · [播放器](../../app/src/main/java/com/webnovel/mobile/AudiobookPlayer.kt)

## 复验条件

使用带 TalkBack 和 TTS 的可调试 API 35 AVD，开启 TalkBack 及开发者详细日志（`pref_log_level=2`）。测试需要读取另一个进程的反馈日志，仅允许 `.inboxqa` 和模拟器，且检查 `su 0 id`。正式应用不依赖这些测试权限。运行时传 `-e daisyTalkBack true` 才启用此专项；普通设备回归不会因未安装读屏器而失败。

```sh
adb -s emulator-5570 shell am instrument -w -r \
  -e daisyTalkBack true \
  -e class com.webnovel.mobile.AudiobookDeviceTest \
  com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner
```

仪器用 `FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES` 保留真正的 TalkBack，并按应用窗口、上级路径找到可操作节点。详细日志按进程读取；TalkBack 的日志标签含完整类名，不能只按 `talkback` 短标签过滤。[TalkBack 开发者选项定义](https://github.com/google/talkback/blob/master/talkback/src/main/res/values/donottranslate.xml)

本轮结束后已恢复测试模拟器的读屏开关、默认语音引擎及 TalkBack 日志配置，移除两个 QA 包并关闭该模拟器。
