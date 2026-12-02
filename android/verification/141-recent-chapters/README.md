# 复查小说最近章节 · 双端验收

2026 年 12 月 2 日，功能与测试版本 `f40e82ae`。使用 Chrome 158.0.8127.91（320 和 1280 像素宽）以及 API 35 ARM64 独立模拟器上的 4.0.0 / 180 调试包。两端各自运行 Flask、书源规则解析器和本机书库。样本书源使用回环 HTTP 发布目录和章节，对第 41 章实际返回 503。测试将该合成书源的地址接到发布器，以便在本机稳定复现。

## 操作与结果

1. 打开已下载的《白塔水位手记》，在阅读器查找“白塔下的第三道刻线”，将第 40 章的命中保存为书签。本机已有 41 章。
2. 从书架打开作品，在本地目录点“查看完整目录”，进入“更多工具 → 复查最近章节”。打开面板时样本书源收到 0 次请求。点“开始复查”，默认核对本地末 3 章，并检查来源末 3 项中的新增目录项。
3. 在相同目录上依次执行下表三次。每次只取一次来源目录，以及第 39、40、41 章正文。第 42 章只读取目录信息。

| 书源状态 | 新发现修订 | 新发现增章 | 暂时无法核对 |
| --- | ---: | ---: | ---: |
| 40 原址改写，41 返回 503，42 新增 | 1 | 1 | 1 |
| 原样重试 | 0 | 0 | 1 |
| 41 恢复，其他内容不变 | 0 | 0 | 0 |

4. 结果给出第 40 章的两段对照。原文为“港口水尺为四十格”，书源为“港口水尺为四十六格”。三轮后第 40、41 章缓存逐字节与起始文件相同，第 42 章没有缓存。
5. 打开第 41 章读到“记录员将水位写入本地旧册第41页。”，再用原书签回到第 40 章。随后通过既有的单章重取接口明确更新第 40 章，原句前多了一段“校订说明已补录。”。再次点书签，两端都在移动后的段落高亮原句。第 41 章缓存仍与原件相同。

定向回归共 137 项通过，含既有 EPUB 更新校验。Android 首次冷启动有一次在书签列表等待 30 秒后超时。相同包随后连续两次通过（8.172 秒、10.833 秒），再次清空专用调试包从冷启动复跑也通过（14.075 秒）。

## 复现

- Chrome 与共享引擎在仓库根目录运行 `python -m pytest -q tests/test_recent_chapters.py tests/test_recent_chapters_web.py tests/test_toc_truncation_visible.py`。宽屏还会改选 5 章，检验请求范围。导入文件的用例验证按钮隐藏、显式请求返回 409，以及书源请求为零。
- Android 在专用 ARM64 模拟器安装带 `.inboxqa` 后缀的 Debug APK 和对应的 androidTest APK。运行 `adb -s "$SERIAL" shell am instrument -w -e class com.webnovel.mobile.RecentChaptersDeviceTest com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner`。该用例从书架实际操作 Compose 控件，按原文高亮的字符范围核对书签。

[共享样本](../../app/src/androidTest/assets/recent_chapters/harbor.py) · [Chrome 用例](../../../tests/test_recent_chapters_web.py) · [Android 用例](../../app/src/androidTest/java/com/webnovel/mobile/RecentChaptersDeviceTest.kt)

[窄屏截图](chrome-320.png) · [桌面截图](chrome-1280.png) · [Android 截图](android.png)
