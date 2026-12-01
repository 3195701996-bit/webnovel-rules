# 单页扫描增强

漫画阅读器从当前章节的图片清单取得原页，用户打开“扫描页增强”时调用本机引擎。Web 和原生共用一种去网纹算法。

| 请求 | 返回 |
| --- | --- |
| `POST /api/manga/scan-enhancement` | 成功为 `200 image/png`，响应头含 `Cache-Control: no-store` |
| 请求头 `Content-Type: image/jpeg`、`image/png` 或 `image/webp` | 请求体为单页原始图像字节。服务按文件内容解码 |
| 失败为 JSON `{"error":"原因"}` | 413 超过 48 MiB。415 请求媒体类型不支持。422 内容损坏、超过 800 万像素、动态图片、16 位 PNG 或带色彩配置文件的 CMYK。429 引擎正在处理另一页，可稍后重试 |

返回图按原图的显示方向排列像素，保留显示宽高和透明度。仅在内存中生成 PNG。书库、缓存页与原归档继续保留原件。离线嵌入引擎也可直接调用 `engine.manga.scan_enhancement.enhance_scan_page(data: bytes) -> bytes`，无效输入抛出 `ValueError`。

客户端按来源、作品、稳定章节 ID、原始页码绑定这次比较。清单的 `page_numbers` 为一基原页码，本地稀疏清单按此数组映射。保留本地或缓存页 URL 自带的查询参数。双页屏可独立选择其中一页。发送及比较都使用同一份原页字节，增强返回后先解码，再允许应用。关闭比较、切章或换页时应丢弃过时响应。失败时保留原页，提供重试。

Web 的“用此图阅读”在当前章节保留一页增强，翻回该页可继续看。应用另一页、切章或重新打开后使用原图。选择“原图”再点“用此图阅读”即可当场恢复。

## Android 阅读与验收

从漫画阅读工具的“图像设置 → 扫描页增强与对比”进入。手机在同一位置切换原画和去网纹图，宽度至少 840 dp 且可用高度至少 600 dp 时并排显示。可放大同一区域，逐页对比后选择“本页使用增强”或“恢复本页原画”。关闭比较会丢弃未应用的预览；已应用的效果只跟随本章的一页，切章或退出阅读后恢复原图。

服务运行时从现有阅读缓存或带原页码的本机图片路由取得原始字节。停服阅读直接复制已下载的本机页，调用相同的 Python 处理函数。返回图先解码，再允许应用。测试在断网 API 35 模拟器对手机、平板各走两条入口，验证稀疏目录原第 1、3 页、完整离线章的静态 WebP、超像素限制后的原画与重试入口、物理点击应用、恢复及原文件 SHA-256。[比较界面](../../android/app/src/main/java/com/webnovel/mobile/MangaScanComparison.kt) · [HTTP 与停服处理](../../android/app/src/main/java/com/webnovel/mobile/MangaScanPage.kt) · [原生像素回归](../../android/app/src/androidTest/java/com/webnovel/mobile/MangaScanComparisonTest.kt)

复跑同一矩阵时，沿用[独立 debug 包构建方法](manga-source-packages.md#复跑源包验收)，把后缀与 runner 中的 `.source005qa` 换成 `.scan040qa`。使用断网专用模拟器；在 `MangaScanComparisonTest` 下分别运行 `compareWithLocalServerStopped` 和 `compareApplyAndRestoreSparsePage`。每次先强停测试应用。手机用 `wm size 800x1600`、`wm density 400`，传 `-e layout phone`；平板用 `wm size 1920x1360`、`wm density 280`，传 `-e layout tablet`。两种窗口均核查可点击的确认键和实际渲染的像素。
