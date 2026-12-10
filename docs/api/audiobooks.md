# 本地有声书

- `GET /api/audiobooks` 返回 `{books:[book]}`。仅列出已确认的作品。
- `POST /api/audiobooks/preview` 接受 multipart 文件字段 `file`，支持单个 MP3、M4B 或 DAISY 2.02 ZIP，最大 2 GiB。返回 `{token,existing,book}`。临时令牌有效期 24 小时。
- `POST /api/audiobooks/import` 接受 JSON `{token}`，返回 `{ok:true,created,book}`。相同文件重复导入保留已有进度。确认前可用 `DELETE /api/audiobooks/preview/<token>` 取消。
- `GET /api/audiobooks/<id>` 返回 `{book}`。`GET` 或 `HEAD /api/audiobooks/<id>/audio` 按原始字节提供媒体，支持单段 Range 和 ETag。
- `POST /api/audiobooks/<id>/progress` 接受 `{position_ms,speed,revision}` 并返回 `{ok:true,book}`。范围为 0 到时长及 0.5 到 3 倍速。过期写入返回 409 和 `{error,book}`，供客户端重新核对。Web 可附同一播放器会话的 `writer` 和递增 `sequence`，用于归并离开页面时在途的最后一次保存。

`book` 含 `id`（本地导入为文件 SHA-256，RSS 录音按订阅、分集与内容指纹生成独立标识，长度为 64 个十六进制字符）、`title`、`filename`、`format`（mp3 或 m4b）、`size`、`duration_ms`、`chapters:[{title,start_ms,end_ms}]`、`position_ms`、`speed`、`revision` 和 `last_played`（Unix 秒，初始 0）。章节时间相对当前媒体开头。无章标时返回空列表。默认进度为 0 毫秒、1 倍速、版本 0。

两份验收文件均由本地生成的单音编码而成。M4B 第二章开始于 3250 毫秒。[无标签 MP3](../../tests/fixtures/audiobooks/harbour.mp3) · [带章标 AAC/M4B](../../tests/fixtures/audiobooks/harbour.m4b)

## 从本地小说生成音轨

在 macOS 上打开小说详情，选「更多工具 → 导出离线有声副本」，选择本机声音和要收听的章节。缺少可读正文、或旧缓存文件对应多个章节时，选章页会标出原因。已补回正文的章节可重新查找后选取。每章下载为以原章序和章名命名的 M4B。将文件传到 Android 后，从书架的有声书导入入口确认，即可离线收听并保存进度。[双端操作与取消恢复验证](../../android/verification/157-chapter-audio/README.md)

## DAISY 2.02 目录和续听

从同一导入入口选择包含 `ncc.html` 的本地 ZIP。书架保留原件，按标题层级展示篇、章和小节。每个目录按钮显示或朗读上级标题路径。缺少录音、越界或指向包外的片段会在对应目录项显示原因，其余有效小节可继续播放。

API 35 已用真实 TalkBack 核对上篇、下篇两个同名小节的层级反馈、双击选章与续听。Android 在读屏短暂请求降音时保持录音播放并降低音量，焦点恢复后还原；其他焦点丢失继续暂停，避免自动恢复已经停止的录音。[读屏、音频焦点及六项回归](../../android/verification/169-daisy-talkback/README.md)

详情返回 `navigation`、`segments` 和 `tracks`。选择小节时，两端把书内进度换算为 SMIL 指定的音轨和起始毫秒，片段结束后切到下一段。音轨通过 `GET /api/audiobooks/<id>/tracks/<index>` 从原 ZIP 读取，支持字节范围请求。当前支持 MP3 与 PCM WAV。目录无需逐句正文。章节进度、倍速和冲突检查沿用有声书接口。

验收样本有三级标题、两个名为「海湾」的小节和两条不同音高的原始录音。浏览器可用键盘选择「下篇 / 海湾」，测试核对解码得到的 440 Hz 录音及重新打开后的音轨位置。[浏览器和接口用例](../../tests/test_daisy_audio.py) · [Android 设备用例](../../android/app/src/androidTest/java/com/webnovel/mobile/AudiobookDeviceTest.kt)

在同一份样书中损坏一个小节索引的 ZIP 校验值，并加入一条采样率为零的 WAV，可复验部分损坏时的行为。两个引用损坏索引的小节和引用坏录音的小节均显示为不可播放；其余五秒录音仍能入架、选听和续播。[双端共用样书](../../tests/fixtures/audiobooks/harbour-damaged.zip)

## Web 操作与复验

从书架的「已下载 → 本地有声书」选择文件。预览可核对书名、时长和章标，确认后才入架。同名版本显示文件名与文件摘要前十位。播放后可在「最近阅读 → 继续收听」回到该版本的已存时刻，打开时保持暂停。

320px 触屏 Chrome 从章标「灯塔」跳至 3250 毫秒，1280px Chrome 用方向键定位裸 MP3。两者均从原媒体解码出非静音 PCM，以 1.5 倍播放，再逐项比对暂停时刻、SQLite 记录与重开后的媒体时钟。另覆盖播放中离页、过期页面的 409 恢复、损坏文件和预览取消。运行 `python -m pytest tests/test_audiobooks_web.py tests/test_audiobooks.py` 可在隔离书库复验。[浏览器用例](../../tests/test_audiobooks_web.py) · [共享存储与 Range 用例](../../tests/test_audiobooks.py)

## 暂停后回听

Web 和 Android 的播放控制都有「续听时回听」。默认关闭，打开作品时停在上次保存的位置。可按设备选择最多回听 5、15 或 30 秒。恢复播放时，每暂停 10 秒回听 1 秒，最早到本章开头；没有章标的 MP3 最早到文件开头。手动拖动或点章标后，从选定位置播放。

- 暂停时向原有的进度接口提交 `paused:true`。调整倍速时，同一停点保留最初的暂停时间。手动定位和已开始播放的进度可传 `paused:false`。
- 开启回听的客户端在用户点击播放时调用 `POST /api/audiobooks/<id>/resume`，提交 `{revision,limit_ms}`。成功返回 `{ok:true,book,start_ms}`。一次暂停只计算一次回听，保存的进度在随后实际播放、暂停或手动定位时更新。旧版书库的进度在首次记录暂停前仍从原处恢复。
- 两个播放器先后使用同一旧版本领取停点，后者收到 409，可重新加载最新进度。单纯打开作品和切换回听上限都不会改变进度。

在 Android 15 隔离模拟器上，使用同一份 M4B 从 7.200 秒的停点续听。测试为该样本设置短、长两种停顿，检查系统已开始输出媒体音频，再暂停读取实际时刻。短停得到 5.708 秒，长停得到 3.410 秒（本章从 3.250 秒开始）；手动选择第一章得到 0.204 秒。对同一停点的无章标 MP3 选择 5 秒上限，起播后暂停得到 2.334 秒。Chrome 检查首个实际播放事件的媒体时钟，并核对保存的进度与样本解码结果。[Android 播放验收](../../android/app/src/androidTest/java/com/webnovel/mobile/AudiobookDeviceTest.kt) · [Chrome 播放验收](../../tests/test_audiobooks_web.py)
