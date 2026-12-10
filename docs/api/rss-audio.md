# 私人订阅的分集录音

Web 和 Android 均从「发现订阅 → RSS / Atom」进入。打开订阅只取清单，含录音的条目标有「音频附件」。打开单集可以看到出版方声明的格式、字节数和本地副本。选「保存本集音频」才向出版方取件。下载上限以 KiB 输入，初始为 32 MiB。缺少有效长度时显示「大小未知」，同样受这次输入的上限约束。

## 取件与播放

| 操作 | 行为 |
| --- | --- |
| `GET /api/rss/<fid>/entries/<eid>/audio` | 从本地返回 `current`、`editions` 和 `changed`。当前附件已经撤回时 `current` 为 null。 |
| `POST` 同一路径 | 提交预览所见的 `revision` 及整数 `budget_bytes`（1 字节至 2 GiB）。成功返回 `{ok,id,created}`。 |
| 收听指定副本 | 按返回的 `id` 使用现有有声书播放器、Range 音轨和续听位置接口。Web 需要能访问自己的本地服务，Android 使用内建引擎。 |

`current` 含 `format`、`size`（字节或 null）和 `revision`。客户端只传本地分集标识，服务端使用发布者声明的地址及现有受限网络读取器。每一集选用第一个受支持的 RSS enclosure 或 Atom enclosure 链接。支持 MP3 及播放器能解析的 MP4 音频容器（M4B）。

`editions` 按保存时间从新到旧，每项包含 `id,format,size,duration_ms,position_ms,revision`。同一订阅内的稳定 GUID 对应同一集；逐字节相同的录音复用原停点。地址、格式或声明大小改变时，分集显示差异。发布者在相同地址静默更换等长录音时，主动选择「核对并保存出版方版本」会比较实际内容。新录音单独保存，仍可选择旧副本。文字已读状态沿用 RSS，播放位置由所选录音持有。

预计或实际超过预算返回 413。确认时或下载期间附件声明变化返回 409。源站失效返回 502，无法识别的音频返回 422。本地存储失败时可在释放空间后重试。先完整暂存并验证音轨，再关联分集、音频和初始停点。

同时保存同一集的相同内容时，各次请求共用同一个本地副本，只有首次发布返回 `created=true`；已有副本的续听位置保持原值。录音文件各自暂存并验证，提交前将订阅库与音频库关联，再以同一个立即写事务申请两个库的锁。另一个播放器正在写入时等待锁释放，避免延迟关联造成读锁升级失败而误报磁盘不可用。真正的存储错误仍返回 503，暂存文件不会被登记成已保存副本。

## 复验

- Python 环境安装项目依赖和 Playwright，并提供 Chrome。运行 `python -m pytest -qs tests/test_rss_audio.py`。测试启动本地出版方与实际 Web 服务，关闭浏览器后用新进程重新进入分集并播放。
- Android 使用独立的 `ReaderRssEnclosure` 模拟器和带 `.rssenclosureqa` 后缀的 debug 应用。安装同次编译的应用包和仪器测试包，运行 `android/tools/verify_rss_audio.sh <该模拟器序列号>`。脚本在两轮收听之间开启飞行模式、关闭 Wi-Fi 并强制停止应用，最后恢复该模拟器的网络设置，验证刷新与附件替换。
- 两端使用同一个测试出版方和自制的 `harbour.mp3`、`harbour.m4b`。出版方仅在测试期间将保留域名映射到回环服务，记录每个实际请求。

隔离包可以用以下 Gradle 初始化文件构建。把文件保存在工作树外，例如 `/tmp/rss-audio-qa.gradle`，在已配置项目依赖的 `android` 目录运行 `./gradlew -I /tmp/rss-audio-qa.gradle :app:assembleDebug :app:assembleDebugAndroidTest`。

```groovy
allprojects {
    plugins.withId('com.android.application') {
        androidComponents.finalizeDsl { dsl ->
            dsl.buildTypes.getByName('debug').applicationIdSuffix = '.rssenclosureqa'
        }
    }
}
```

## 2026-12-03 隔离验收记录

| 入口 | 暂停与重开 | 离线结果 |
| --- | --- | --- |
| Web，Chrome | 自制 MP3 解码 RMS 0.0840，在 1,208 ms 暂停，关闭浏览器并启动新进程 | 从同一副本和停点继续播放到 1,636 ms，出版方请求 0 次 |
| Android API 35，内建引擎 | 从订阅进入既有本地播放器，进程 4771 在 1,226 ms 暂停。打开飞行模式、关闭 Wi-Fi、强制停止应用 | 新进程 4965 在 1,226 ms 打开原副本，系统音频服务确认播放，暂停后为 2,434 ms，出版方请求 0 次 |

两端在取件前只请求了订阅清单。MP3 声明 48,384 字节，新 M4B 的订阅声明和 HTTP 响应都没有长度。1 KiB 上限拒绝新版，64 KiB 上限保存实际的 48,001 字节。刷新后仍是原来三条。旧 MP3 保有各端原停点，新 M4B 从 0 开始。失效附件返回下载错误，阅读界面仍显示原始测量摘要。
