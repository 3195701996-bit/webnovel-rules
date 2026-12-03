# 165 · 私人摘录三方合并验收

基线 `eaf6c191`。共用原批注 ID、已有目录绑定和 #094 的写入恢复机制。测试数据为自作的潮汐勘测摘录。双端入口、字段和恢复契约见[摘录目录约定](../../../docs/api/excerpt-vault.md)。

| 场景 | Web 对照结果 | Android SAF 对照结果 |
| --- | --- | --- |
| 本机改想法、文件改标签 | 三栏分别显示基线和两侧修改，预填两项。确认后源库和原文件一致。 | 从阅读器 → 本书笔记 → Obsidian 投递进入。真实系统文档树中的标签「夜班」「海湾」并入本机，文件保留本机的「岸上观测」。 |
| 同字段冲突与只读引文 | 同时冲突的想法、标签均需作选择；可自行编辑合并值。改过的引文需单独勾选恢复。 | 本机和目录分别修改同一条想法。选择目录后，仍须确认恢复被改写的引文。颜色、批注 ID 和原引文保留。 |
| 暂存中途断写 | 批注事务提交后向真实 Chrome 写入流写入 42 字节再抛错。目标文件保持旧内容，刷新后重试成功，批注 ID、修订和文件数不增加。 | 经真实 SAF 写入 47 字节后抛出 I/O 错误，原文件完整，留有暂存文档。「重新检查」从持久日志完成投递，暂存清理，只剩原文件及原批注。 |
| 私人想法和旧记录 | 停止投递想法后旧的失败操作不能发布该想法。旧 #094 块没有标签基线或标记损坏时只能另存；重复同步仍使用同一新文件。 | 旧 Android 回执仅保留摘要、URI 和修订。文件独立改过标签后，只能另存。关闭想法只更新新绑定，原文件和源笔记保留。 |
| 手写字节 | 实测 BOM、CR、CRLF、LF、制表符、尾随空格、补充平面字符及无末尾换行。按完整文件字节断言。 | 含 BOM、emoji、CRLF、手写段落和尾随空格，暂存失败前后及重试后均按原字节比较。无效 UTF-8 的旧文件保持原字节。 |

Android 还在暂存文档改回目标文件名后、回读前，模拟外部编辑器直接改写目标。界面提示回读失败，另存后再次读取目标文件与改名前的旧副本，两者均与各自预期逐字节一致。新绑定仍指向同一条源批注。

**宿主磁盘实测。** macOS 上使用独立 Chrome 进程，通过系统目录选择器及「保存更改」授权专用目录。由浏览器外的进程直接在真实 Markdown 文件改标签，再从书库改想法。正常入口确认后，宿主读回原文件 574 字节，目录仍只有一份 Markdown。全文件 SHA-256 为 `e7a8e0e26b6f17d5a15ab8168b41be5b8a45b8fcbe76fa837caf5f22a7e588ed`。33 字节手写前缀与 69 字节手写后缀逐字节吻合。

**自动复验。** [Web 和共享字段用例](../../../tests/test_excerpt_merge.py) 使用真实 Chrome 目录句柄。无人值守运行只把目录选择器接到隔离的浏览器存储。连同 #094 投递、普通导出和原批注用例运行 `python -m pytest -q tests/test_excerpt_merge.py tests/test_excerpt_vault_web.py tests/test_novel_annotation_export.py tests/test_novel_annotations.py`。本次这四组共 31 项通过，另有 1 次宿主目录实测通过。请求及响应检查分别为 `tools/check_request_contract.py`、`tools/check_client_server_contract.py`。

[原生入口及 SAF 用例](../../app/src/androidTest/java/com/webnovel/mobile/ExcerptVaultDeviceTest.kt)为 `mergeFieldsFromSafAndRetryAPartialStage`，以独立包名 `com.webnovel.mobile.mergeqa` 在断网 API 35 的 `Reader165Merge` 运行。两次清空专用测试包后分别通过完整场景，耗时 25.437 秒与 32.664 秒。实测的文档提供方是 Android 系统本地存储；其他 SAF 提供方的改名和断连行为取决于其实现。
