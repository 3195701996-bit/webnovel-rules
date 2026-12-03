# 从生词本导入 Anki

Web 和 Android 都从「生词本 → 选词导入 Anki」进入。先选作品版本，再按原句勾选。换书、翻页会保留选择，每份文件可选 1 至 500 条。Android 由系统文件选择器保存。可选范围包括已经复习过的词和收藏时保留的原句。

1. 首次展开「首次导入设置」，保存 reader-notetype.anki-json，在桌面 Anki 中导入一次。它只添加名为「书架生词」的四字段笔记类型和一张卡面模板。
2. 在阅读器点击「保存 Anki 文本」，将 reader-vocabulary.txt 导入目标牌组。核对四个字段依次为身份、词、原句、出处。卡片正面显示词，背面显示原句和出处。
3. 下次导入继续选择「书架生词」，按首字段匹配已有笔记。相同选词保持原卡，不同版本或同词的不同原句各自成卡。书架、Anki 各自安排复习。[Anki 文本导入手册](https://docs.ankiweb.net/manual/importing/text-files) · [Anki 笔记类型文件格式](https://github.com/ankitects/anki/blob/main/pylib/anki/foreign_data/__init__.py)

## 导出契约

选书使用生词卡收藏时的完整 edition 标识。Web 从 /api/vocabulary/anki/editions 取版本，从 /api/vocabulary/anki/choices 按 edition 和从 1 开始的 page 分页。POST /api/vocabulary/anki/export 接收 ids 数组。Android 直接调用同一份 Python 导出实现，可离线操作。

文本采用 UTF-8、Tab 分隔和纯文本导入头。首字段是 wr-vocab- 加 #152 已持久化的选词身份，包含版次、章节和原文位置的区分。其余三列为词、收藏时的原句和出处。出处含书名、章节、自然段及短版本号。制表符和引号按 Anki 支持的引号规则编码。所选词已删除时整批报错，原有阅读位置、复习状态及其他词卡不变。

## 隔离验收

使用两个同名版本的合成书库，先通过生词接口收藏四条原句，将相同的合成书库作为 Android 初始样本。两端均通过正常生词本入口跨版本勾选其中三条，留下第四条。Web 下载和 API 35 专用模拟器在飞行模式下经系统选择器保存的原句文本均为 632 字节，SHA-256 是 ca4eb79c2a4d40d4e98da88cc50c0704a2326bfd6744cd8dd99bb0f8d2024066。两端导出的笔记类型文件也逐字节一致。[Web 勾选](../screenshots/161-vocabulary-anki/web-select.png) · [Android 勾选](../screenshots/161-vocabulary-anki/android-selection.png) · [系统保存](../screenshots/161-vocabulary-anki/android-system-save.png)

| 桌面 Anki 26.9.5 的独立测试牌组 | 实际结果 |
| --- | --- |
| 首次导入 Web 文本 | 新增三条笔记、三张卡。两个版本中“潮汐”的原句分别为「“潮汐”退了。」和「测绘员说，潮汐涨了！」。风向卡保留原文制表符、中文标点与引号。 |
| 用 Anki 的调度器逐卡复习，再从同一导入窗口流程导入 Android 文本 | 三条均已存在。笔记 ID、卡片 ID、到期日、间隔、复习次数与三条复习日志均与重导前一致。 |
| 两端书库读回 | 四条本地生词记录，包括已打分的学习阶段与到期时间，以及小说续读文件均保持原值。 |

[首次导入报告](../screenshots/161-vocabulary-anki/anki-report-1.png) · [重导报告](../screenshots/161-vocabulary-anki/anki-report-2.png) · [原句与重导前后调度读数](../screenshots/161-vocabulary-anki/anki-readback.json)

可重复的回归在 tests/test_vocabulary_anki.py。安装官方 anki Python 包后，可一并执行真实导入、在 Anki 复习、关闭并重新打开测试库后重导的测试。设备操作验证了 Android 阅读器的文件导出，外部接收端验证到桌面 Anki。AnkiDroid、AnkiMobile 和云同步未验。
