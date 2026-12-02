# 个人漫画压缩包阅读（#063）

从 Web 或 Android 书架点「导入 TXT、EPUB 或 CBZ / CBR」，选择自己的文件。CBZ 保留原包。选择 CBR 时，书库在本地解包、逐页验证，生成 CBZ 阅读副本。原 CBR 仍在选文件的位置。详情页的「保存原 CBZ」导出这份阅读副本，若要留存 RAR 压缩数据，请保管选入的 CBR。

副本保留页图字节、目录以及 ComicInfo.xml。阅读器沿用 CBZ 的自然页序、章节和原页进度。重复导入同一文件会找到同一本书。第一次导入需要同时容纳临时输入、CBZ 副本和解出的阅读页。导入完成后可以从书架离线续读。Web 仍需连到自己的书库服务，Android 使用机内引擎。

## 文件范围

- 手动选择以 `.cbr` 结尾的普通单卷 RAR4 或 RAR5。由 libarchive 解码，要求归档有完整的结束标记，文件名能转换成 UTF-8，且压缩方式受本机库支持。
- 加密、分卷、自解压包、文件链接、重复路径、无法验证的页或被截断的文件会报错。书库按只读方式打开选中的文件，校验完成后才发布副本。
- 输入、展开条目总量和生成的 CBZ 各限 1 GiB，最多 20,000 个条目。单页限 48 MiB，ComicInfo.xml 限 2 MiB。沿用 CBZ 对 JPEG、PNG、GIF、WebP 的验证。

## 解码依赖与构建

桌面由**运行书库服务的电脑**加载系统 libarchive。需要同时提供 RAR 和 RAR5 读取接口。若导入时提示缺少解码库，请通过该系统的软件包管理器安装或更新 libarchive，再重新导入。CBZ 使用 Python 的 ZIP 读取器。

Android 使用 SDK CMake 3.22.1 和 NDK 28.0.13004108 编译 libarchive 3.8.11，随 arm64-v8a APK 分发。首次构建会获取官方源码，离线构建可将环境变量 `READER_LIBARCHIVE_TARBALL` 指向本地 `libarchive-3.8.11.tar.xz`。两种方式均校验 SHA-256 `a3dc0872b1b39da34dc18ef1b944f0f11ffd37425d70ae04be679279f1cf43d2`。第三方命令行工具不随应用分发。[上游发行包](https://github.com/libarchive/libarchive/releases/tag/v3.8.11)

RAR 和 RAR5 解码文件采用两条款 BSD 许可。整个库还含其他宽松许可和公有领域文件，BLAKE2 可选 CC0。APK 的 `assets/licenses/libarchive.txt` 随附发行许可及各源文件的版权声明。[上游许可说明](https://github.com/libarchive/libarchive/blob/v3.8.11/COPYING)

## 已验证的场景

使用自制三页《港湾色样》，由 RAR 7.23 以 RAR5 压缩模式 `-m5` 写入。原包顺序为 page10、page2、page1，再写入 ComicInfo.xml。夹具 SHA-256 为 `beaad08c41c6ae42a0c0c954dda5a940d9df86e460732a57c53df2f4035cd4f6`。[可重放样书](../../android/app/src/androidTest/assets/cbr063/harbor.cbr)

| 环境 | 验收操作 |
| --- | --- |
| macOS 27.2，Chrome 158，系统 libarchive 3.7.4 | 从书架触发文件选择，先选截断文件，再选完整样书。核对原文件字节，移除临时输入，依次检查红、绿、紫页像素。仅允许书库回环地址，重新进入书架「继续阅读」后落在绿页 2/3。[Chrome 实图](../../android/verification/063-local-cbr/chrome-page2.png) |
| Android 15 / API 35，arm64 隔离 AVD | 飞行模式、关闭 Wi-Fi 和移动数据。经系统「下载」文件选择器先选坏包再选样书，核对输入字节。删除选入的临时样书，翻页，等待机内引擎写入 P2，退出阅读器后「继续阅读」，用实际屏幕像素确认第 2 页，再翻到第 3 页。[Android 实图](../../android/verification/063-local-cbr/android-page2.png) |
| 共享导入接口 | 按输出页顺序比对三个 SHA-256，导出 CBZ 再校验；重复导入返回同一身份。真实加密包、单独首卷、缺少后续记录的包和错选的 ZIP 均被拒绝。缺少桌面解码库时仍可导入 CBZ。 |

桌面测试运行 `python -m pytest tests/test_cbr_import.py tests/test_cbz_import.py tests/test_cbz_spreads_web.py`。Android 选择器为 `com.webnovel.mobile.LocalCbrDeviceTest#pickerRejectsBrokenFileAndResumesSelectedComicWithoutNetwork`，要求临时 AVD 名称 `ReaderCbr063`、测试包后缀 `.cbrqa` 与飞行模式。每个选择器从空的临时测试包开始。用 Gradle 初始化脚本在 androidComponents.finalizeDsl 中给 debug 构建设置 applicationIdSuffix，再构建 assembleDebug 和 assembleDebugAndroidTest。Android 的既有 CBZ 跨页续读、旧版原包恢复和系统文件选择器导出也分别复跑。[构建身份与测试日志](../../android/verification/063-local-cbr/run.txt)

双端整本验收使用 RAR5。RAR4 在桌面抽查了上游单卷样本的解码。其他桌面系统、实体设备、旧式固实压缩和超大画册峰值资源占用未验。
