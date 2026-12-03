# 个人漫画压缩包阅读（#063）

从 Web 或 Android 书架点「导入 TXT、EPUB 或 CBZ / CBR」，选择自己的文件。CBZ 保留原包。选择 CBR 时，书库在本地解包、逐页验证，生成 CBZ 阅读副本。原 CBR 仍在选文件的位置。详情页的「保存原 CBZ」导出这份阅读副本，若要留存 RAR 压缩数据，请保管选入的 CBR。

副本保留页图字节、目录以及 ComicInfo.xml。阅读器沿用 CBZ 的自然页序、章节和原页进度。重复导入同一文件会找到同一本书。第一次导入需要同时容纳临时输入、CBZ 副本和解出的阅读页。导入完成后可以从书架离线续读。Web 仍需连到自己的书库服务，Android 使用机内引擎。

## 文件范围

- 手动选择以 `.cbr` 结尾的单卷 RAR4 或 RAR5。普通 RAR4 和 RAR5 由 libarchive 解码。固实压缩 RAR4 由 unarr 按原压缩顺序还原，再由阅读器按文件名的自然顺序排页。归档需有完整结束标记，文件名需能转为 UTF-8。
- 加密、分卷、自解压包、文件链接、重复路径、无法验证的页或被截断的文件会报错。书库按只读方式打开选中的文件，校验完成后才发布副本。
- 输入、展开条目总量和生成的 CBZ 各限 1 GiB，最多 20,000 个条目。单页限 48 MiB，ComicInfo.xml 限 2 MiB。沿用 CBZ 对 JPEG、PNG、GIF、WebP 的验证。

## 解码依赖与构建

桌面由**运行书库服务的电脑**加载系统 libarchive。需要同时提供 RAR 和 RAR5 读取接口。若导入时提示缺少解码库，请通过该系统的软件包管理器安装或更新 libarchive，再重新导入。CBZ 使用 Python 的 ZIP 读取器。

Android 使用 SDK CMake 3.22.1 和 NDK 28.0.13004108 编译 libarchive 3.8.11，随 arm64-v8a APK 分发。首次构建会获取官方源码，离线构建可将环境变量 `READER_LIBARCHIVE_TARBALL` 指向本地 `libarchive-3.8.11.tar.xz`。两种方式均校验 SHA-256 `a3dc0872b1b39da34dc18ef1b944f0f11ffd37425d70ae04be679279f1cf43d2`。第三方命令行工具不随应用分发。[上游发行包](https://github.com/libarchive/libarchive/releases/tag/v3.8.11)

RAR 和 RAR5 解码文件采用两条款 BSD 许可。整个库还含其他宽松许可和公有领域文件，BLAKE2 可选 CC0。APK 的 `assets/licenses/libarchive.txt` 随附发行许可及各源文件的版权声明。[上游许可说明](https://github.com/libarchive/libarchive/blob/v3.8.11/COPYING)

### RAR4 固实压缩

Android 安装包内含独立解码库。桌面服务可加载系统的 libunarr，也可将仓库固定版本安装到运行书库的 Python 环境。已激活该环境时，在仓库根目录执行以下命令。

```sh
cmake -S android/app/src/main/cpp/unarr -B build/unarr -DCMAKE_BUILD_TYPE=Release
cmake --build build/unarr --config Release
cmake --install build/unarr --config Release --prefix "$(python -c 'import sys; print(sys.prefix)')"
```

构建脚本从 unarr 1.2.1 编译 RAR 模块，校验源码包 SHA-256 `9ec3c570ec5abee14d6c64a0c04ea55345b87e9bc8db6f1025bcc74357c974ac`。离线构建可设置 `READER_UNARR_TARBALL` 指向该包。可使用同一 C 接口的修改版重新构建独立动态库，在自己的 Android 构建中替换或在桌面 Python 环境中安装。APK 随附作者、LGPLv3、GPLv3 及例外许可。Python 的 rarfile 仅读取文件目录。实际导入在本机完成，每个普通成员都要通过长度及 CRC 校验。[上游源码与许可](https://github.com/selmf/unarr/tree/v1.2.1) · [APK 随附许可](../../android/app/src/main/assets/licenses/unarr.txt)

## 已验证的场景

使用自制三页《港湾色样》，由 RAR 7.23 以 RAR5 压缩模式 `-m5` 写入。原包顺序为 page10、page2、page1，再写入 ComicInfo.xml。夹具 SHA-256 为 `beaad08c41c6ae42a0c0c954dda5a940d9df86e460732a57c53df2f4035cd4f6`。[可重放样书](../../android/app/src/androidTest/assets/cbr063/harbor.cbr)

| 环境 | 验收操作 |
| --- | --- |
| macOS 27.2，Chrome 158，系统 libarchive 3.7.4 | 从书架触发文件选择，先选截断文件，再选完整样书。核对原文件字节，移除临时输入，依次检查红、绿、紫页像素。仅允许书库回环地址，重新进入书架「继续阅读」后落在绿页 2/3。[Chrome 实图](../../android/verification/063-local-cbr/chrome-page2.png) |
| Android 15 / API 35，arm64 隔离 AVD | 飞行模式、关闭 Wi-Fi 和移动数据。经系统「下载」文件选择器先选坏包再选样书，核对输入字节。删除选入的临时样书，翻页，等待机内引擎写入 P2，退出阅读器后「继续阅读」，用实际屏幕像素确认第 2 页，再翻到第 3 页。[Android 实图](../../android/verification/063-local-cbr/android-page2.png) |
| 共享导入接口 | 按输出页顺序比对三个 SHA-256，导出 CBZ 再校验；重复导入返回同一身份。真实加密包、单独首卷、缺少后续记录的包和错选的 ZIP 均被拒绝。缺少桌面解码库时仍可导入 CBZ。 |

桌面测试运行 `python -m pytest tests/test_cbr_import.py tests/test_cbz_import.py tests/test_cbz_spreads_web.py`。Android 选择器为 `com.webnovel.mobile.LocalCbrDeviceTest#pickerRejectsBrokenFileAndResumesSelectedComicWithoutNetwork`，要求临时 AVD 名称 `ReaderCbr063`、测试包后缀 `.cbrqa` 与飞行模式。每个选择器从空的临时测试包开始。用 Gradle 初始化脚本在 androidComponents.finalizeDsl 中给 debug 构建设置 applicationIdSuffix，再构建 assembleDebug 和 assembleDebugAndroidTest。Android 的既有 CBZ 跨页续读、旧版原包恢复和系统文件选择器导出也分别复跑。[构建身份与测试日志](../../android/verification/063-local-cbr/run.txt)

### RAR4 与大画册样本

同一份《港湾色样》又使用 RAR 6.24 制作成普通 RAR4 和固实压缩 RAR4。三种包的内部顺序不同，导入后都应依次显示原红、绿、紫三页。另用固实 RAR4 打包 1,024 张带页码的彩色 PNG 生成《千页色谱》。第 n 页背景 RGB 为 `(n % 251, (n // 251) * 50, 100)`，可独立核对实际显示的原页。样书只含项目生成的图片与元数据。[三种样书与千页画册](../../android/app/src/androidTest/assets/cbr063)

Android 测试用 `cbrSample` 选择三页样本。`largeSolidComicKeepsLastPageAcrossProcessRestart` 的第一轮从文件选择器导入大册并保存末页，第二轮在强制停止同一隔离测试包后以 `cbrCold=true` 运行。两轮之间保留测试书库。
