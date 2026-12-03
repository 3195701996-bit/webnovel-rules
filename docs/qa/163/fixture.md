# #163 Android 便携草稿夹具与复验

本例使用同一份英文测绘录音、单章 TXT、桌面 Chrome 导出的草稿及独立人工时标。四份文件均放在测试机的同一个目录，记为 FIXTURE。专用旧配对音轨取自仓库的 [harbour.mp3](../../../tests/fixtures/audiobooks/harbour.mp3)。

## 制作交换件

1. 把下列六行保存为 UTF-8 文件「测绘录音校对.txt」，使用 LF，最后一行没有换行。第一行为章节标题。

```text
第一章 港湾
The harbor lights are shining across the quiet water.
The brass bell rings twice.
The clouds gather above the old stone bridge.
The brass bell rings twice.
We fold the blue map and return to the lighthouse.
```

2. 本次使用自制的 survey.mp3 母带。父提交 `3264dc8b` 中的 `tests/fixtures/audio_alignment/make_recording.py` 可在 macOS 上用 Samantha 和 PyAV 生成该组英文录音、原书和切分时标。用安装了 PyAV、NumPy 的 Python 执行 `python tests/fixtures/audio_alignment/make_recording.py "$FIXTURE"`，输出到新的空目录。独立制作同类样本时，依次录入正文第 1、2、4、5 段，第 2、4 段为同一句，两次重复句之间保留 5.300 秒静音。此母带为 16 kHz 单声道 MP3。重新录音或转码会改变音轨身份，需要为新音轨重新生成草稿。
3. 从编码前的采样点切分记录取得四段的起止时间，单位为毫秒。本次 bounds.json 的 UTF-8 内容如下，文件末尾无换行。

```json
[[600, 3255], [3955, 5417], [10717, 12180], [13380, 15882]]
```

4. 在包含 #163 功能的桌面版本导入该 TXT 及 MP3，打开第一章的「配对本地音轨」，选中 survey.mp3，在「录音对齐草稿」中选择全轨并运行本机分析。出现五行建议后，直接用 Chrome 的「导出草稿」保存为 alignment.json。也可使用父实现中的 tests/test_audio_alignment.py::test_desktop_actual_recording_review，令 WR_AUDIO_ALIGN_QA 指向母带和 bounds.json 的副本目录，并配置桌面的本地识别模型。将导出时的四份原件一同留存。该草稿含原书身份、章 URL、正文修订、段号和音轨摘要。
5. 在桌面文件侧计算 SHA-256。将 alignment.json 的摘要作为独立测试参数送给设备。不同批次的导出应分别留档。本次原件摘要见 [设备验收记录](android-acceptance.md)。

## 在隔离 Android 上运行

使用 Pixel 6 配置的 Google APIs API 35 ARM64 AVD，名称 AudioDraft163，系统型号 sdk_gphone64_arm64。在该 AVD 内开启飞行模式，关闭 Wi-Fi 与移动数据，确认系统连通性报告显示 Active default network 为 none。测试启动、执行期间和结束均检查默认网络。ADB 操作均使用该模拟器的显式序列号。

在 QA 工作树以包含 #163 父实现的源码构建 debug 应用和 androidTest APK。可将以下内容存为仓库外的 qa163.gradle，并为 Gradle 增加 -I 参数。

```groovy
allprojects {
    plugins.withId('com.android.application') {
        androidComponents.finalizeDsl { dsl ->
            dsl.buildTypes.getByName('debug').applicationIdSuffix = '.draftqa163'
        }
    }
}
```

在 android 目录执行 `sh gradlew -I "$QA_INIT" :app:assembleDebug :app:assembleDebugAndroidTest`，其中 QA_INIT 是该脚本的绝对路径。安装两个 APK，使用专用包 com.webnovel.mobile.draftqa163 的空白数据目录。以下命令中的 SERIAL 为已核对 AVD 名称的设备，FIXTURE 为桌面导出文件所在目录。在文件选择环节，设备测试会把 TXT、两条 MP3 与 JSON 发布到系统 Downloads，再驱动 DocumentsUI 选择可读的 content URI。bounds.json 仅供测试比较。

```sh
set -eu
pkg=com.webnovel.mobile.draftqa163
test "$(adb -s "$SERIAL" shell getprop ro.boot.qemu.avd_name | tr -d '\r')" = AudioDraft163
adb -s "$SERIAL" shell run-as "$pkg" mkdir -p cache/qa163
for name in survey.mp3 alignment.json bounds.json book.txt; do
    src="$name"
    if [ "$name" = book.txt ]; then src=测绘录音校对.txt; fi
    adb -s "$SERIAL" shell -T run-as "$pkg" tee "cache/qa163/$name" < "$FIXTURE/$src" > /dev/null
done
draft_sha=$(shasum -a 256 "$FIXTURE/alignment.json" | cut -d' ' -f1)
adb -s "$SERIAL" shell am instrument -w -r \
    -e desktopDraftSha256 "$draft_sha" \
    -e class com.webnovel.mobile.PortableAudioDraft163DeviceTest \
    "$pkg.test/androidx.test.runner.AndroidJUnitRunner"
adb -s "$SERIAL" logcat -d -s AudioDraft163:I
```

测试预期执行一个用例，输出 OK (1 test)，TestRunner 同时应记录 1 tests, 0 failed, 0 ignored。设备日志应包含两个段落的实际播放时间、改动入库录音时被拒绝和恢复旧音轨的记录。应用保留已恢复的旧配对供核对。再次运行时使用该专用包的新数据目录。
