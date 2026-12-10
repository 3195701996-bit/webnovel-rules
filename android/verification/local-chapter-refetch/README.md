# 已下载禁漫章节的联网重新获取

在 Android 已下载书架中打开带旧版图片提醒的禁漫章节，点「重新获取」，再点「联网获取」。取消确认、打开本地目录、翻页和离线重开都只读本地。切换完成后，阅读器在原章原页重新读取本地清单。Web 卷轴和翻页模式也支持从本地坏页确认重新获取。若原第 1 页缺失、第 2 页损坏，提示显示第 2 页。补齐后两端都能回到原第 2 页。

## 接口和切换

- 对 `/api/manga/jm/<comic_id>/chapter/<chapter_id>/refetch` 发送 `POST {"confirmed":true}`。返回 HTTP 202 和 `{job,state:"running"}`。同一章获取中再次确认会返回已有任务。设备明确离线时返回 503。
- 用同一路径的 `GET ?job=<job>` 读取进度。成功为 `{job,state:"ready",pages}`，失败为 `{job,state:"failed",error}`。引擎重启后旧任务号返回 409，可以再次确认。
- 获取使用现有来源适配器的在线章节清单、图片下载及处理流程。新图写入同盘暂存区，逐张从磁盘解码，检查连续页号和处理版本，再经原有覆盖修复事务切换。成功后，本地读图 URL 带新版本，阅读器重新打开时也会复核旧版清单。

## 在隔离环境复验

服务端从工作树根目录运行 `python -m pytest -q tests/test_manga_chapter_refetch.py tests/test_r39_repair_overwrite.py tests/test_a01_repair_old_residue.py tests/test_repair_transaction.py tests/test_local_short_circuit_version.py tests/test_jm_page_delivery.py tests/test_jm_unscramble_params.py`。其中包含原站清单不全、图片头正确但内容损坏、同章重复确认和旧缓存目录升级。

Android 使用名为 `ReaderChapterRefetch` 的独立 Android 35 模拟器。用以下 Gradle 初始化片段构建 `:app:assembleDebug` 和 `:app:assembleDebugAndroidTest`，通过 `-I` 指定该片段。将两个 APK 安装到这台模拟器，再在工作树根目录运行 `bash android/tools/verify_local_chapter_refetch.sh <专用模拟器序列号>`。脚本核对模拟器名称和包名，最后恢复这台测试机的网络设置。

```groovy
allprojects {
    plugins.withId('com.android.application') {
        androidComponents.finalizeDsl { dsl ->
            dsl.buildTypes.getByName('debug').applicationIdSuffix = '.chapterrefetchqa'
        }
    }
}
```

测试通过应用内建引擎和原生阅读器操作，样本为回环 HTTP 服务提供的三张自绘色卡。可用 `adb -s <专用模拟器序列号> logcat -d -s ChapterRefetchQA` 查看新旧三页的 SHA-256。

| 操作 | 验收断言 |
| --- | --- |
| 打开旧章后取消确认 | 原站请求 0 次 |
| 确认后令第二页返回 HTTP 503 | 第一页已获取，第三页未请求，三张旧图的 SHA-256 和原处理标记均保持一致 |
| 重试，等暂存区只有第一页且第二页仍等待时终止进程 | 新进程发现暂存残页，原目录三张旧图及处理标记仍与初始样本完全一致 |
| 再次确认并恢复来源 | 请求一次章节清单及三张新图，旧版提醒消失，逐页核对屏幕中心像素 |
| 飞行模式、关闭 Wi-Fi、强停并重新打开 | 第 1 至第 3 页中心像素均与新色卡一致，原站请求 0 次 |

## 本次实测

基线 `713649e9`，Android 35 专用模拟器 `ReaderChapterRefetch`，内建引擎和 QA 应用包 `com.webnovel.mobile.chapterrefetchqa`。第二页返回 503 后，旧三页 SHA-256 前 12 位依次为 `cf5ffca7d089`、`1680b709ae2b`、`f65688f7d548`。第二次尝试中断后，新进程逐页核对完整 SHA-256 及旧标记，暂存区仅有第一页。第三次尝试成功后的三页分别为 `613853daf194`、`3af947f0e419`、`21487793374c`。飞行模式冷启动后，三张新色卡均显示正确。

服务端相关回归 106 项、Android 单元测试 16 项、专用设备三阶段验收均通过。客户端请求契约检查覆盖 112 个写接口和 177 个调用点，未解析请求体和问题数均为 0。
