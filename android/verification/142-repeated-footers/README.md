# Android 重复页脚验收

从已下载书架打开小说，在「更多工具」中点「查找重复页脚」。点开一组文字可看章序、章首或章末及相邻原文。勾选「保留此处」后点「预览移除」，核对组内总数、保留数、移除数，再确认。处理结果可直接打开本次清洗批次，或进入阅读版 TXT / EPUB 导出。

## 复现

使用 Android API 35 的独立模拟器、JDK 17 和 Python 3.13。从仓库的 `android` 目录构建，给 debug 应用加 `.inboxqa` 后缀。下面假设测试模拟器的序列号为 `emulator-5678`。

```sh
cat > /tmp/footer142-qa.gradle <<'EOF'
allprojects {
    plugins.withId('com.android.application') {
        androidComponents.finalizeDsl { dsl ->
            dsl.buildTypes.getByName('debug').applicationIdSuffix = '.inboxqa'
        }
    }
}
EOF
./gradlew -I /tmp/footer142-qa.gradle :app:assembleDebug :app:assembleDebugAndroidTest
adb -s emulator-5678 install -r app/build/outputs/apk/debug/app-debug.apk
adb -s emulator-5678 install -r app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
adb -s emulator-5678 shell pm grant com.webnovel.mobile.inboxqa android.permission.POST_NOTIFICATIONS
adb -s emulator-5678 shell am instrument -w -e class com.webnovel.mobile.RepeatedFootersDeviceTest \
  com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner
```

设备用例自行创建 TXT，经正式本地导入打开 100 章小说。前 80 章有相同的章末校记，另有 12 章以同一句誓词开头。第 93 章正文中间还包含一行与校记完全相同的文字，用来检查操作的位置范围。

在仓库根目录可运行 `python -m pytest -q tests/test_repeated_footers.py` 复核 Flask 接口。含 Web 提交 `64def6c8` 的版本可运行 `python -m pytest -q tests/test_repeated_footers_web.py` 复核 Chrome。

## 2026-12-02 实测结果

Android 从后端提交 `4a5bc0c8` 构建，五个运行时后端文件逐字节核对一致。API 35 专用模拟器 `ReaderFooters142` 上，3 项正常入口设备测试合跑 51.571 秒，通过。每次经系统 DocumentsUI 保存文件，再按 TXT 章节标题和 EPUB 各章 XHTML 的正文段落读回。

| 操作 | 成品 | 章数 | 章末广告 | 第 93 章正文同句 | 章首誓词 | 实测字节 |
|---|---|---:|---:|---:|---:|---:|
| 全选移除 80 处 | TXT | 100 | 0 | 1 | 12 | 10041 |
| 全选移除 80 处 | EPUB | 100 | 0 | 1 | 12 | 49597 |
| 保留第 1、80 章，移除 78 处 | TXT | 100 | 2 | 1 | 12 | 10105 |
| 保留第 1、80 章，移除 78 处 | EPUB | 100 | 2 | 1 | 12 | 49655 |

两次分别从历次清洗回退 80 章、78 章。每次回退后的全部 100 份章节缓存和导入的原始 TXT 均与处理前逐字节一致。部分保留用例在第 1 和第 4 页勾选，横屏预览、转回竖屏确认，并核对确认前的全部章节缓存。

确认前改动正文时，真实接口返回 409，旧预览产生 0 个批次。重查前给第 1 章设为保留原文，新扫描显示 99 章，所选组余 79 处；处理后第 1 章与修订版逐字节一致。该轮模拟全文 TXT 写入失败，从结果进入本批次重新生成成功。

Flask 7 项通过。另在 Web 提交 `64def6c8` 本机复跑 Chrome 4 项通过，含 320 和 1280 像素视口、真实下载读回、逐项回退及分页冲突。
