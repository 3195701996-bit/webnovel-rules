# 本地多书合订 EPUB

从书架「已下载」（Android 为「已缓存」）打开「合订 EPUB」。勾选作品后用「上移」「下移」调整顺序，填写名称，再保存到本机。导入的 EPUB 取自核对过摘要的原件，保留原目录和章内锚点。TXT 和在线作品使用当时已下载的章节。原书、批注、阅读进度独立保留。

## 双端操作与成品

2026-12-02，Chrome 158.0.8127.91 宽 320 和 1280 像素，Android API 35 ARM64 独立模拟器。功能版本为 4.0.0（180）。在包含 #147 的功能提交 `0488a7b2` 上，41 项定向测试通过。合入 #145 和 #152 后的主分支版本为 `1d117de0`，5 项合订专项复验通过；同一干净提交的 Android 包经系统保存和两本原书回读，设备用例通过（12.75 秒）。

1. 将自制的[《甲卷灯记》](../../app/src/androidTest/assets/anthology/a.epub)和[《乙卷灯记》](../../app/src/androidTest/assets/anthology/b.epub)通过本地小说导入接口加入空书库。两份原书都用 `text.xhtml#prologue` 指向「序章」，用同页的另一个锚点进入「夜航」。两份 JPEG 均叫 `cover.jpg`。脚注、注号与回链也使用相同文件名和锚点名。
2. 在已下载书架先选甲再选乙，点「上移乙卷灯记」。Chrome 通过浏览器下载保存，Android 关闭 Wi-Fi 和移动数据后在原生书架排序，经系统文件选择器保存。两端保存后分别重开原书，读到各自的岸灯及插图。[窄屏书架](chrome.png) · [Android 书架](android.png)
3. 在合订文件里，目录依次为「乙卷灯记 → 序章／夜航」和「甲卷灯记 → 序章／夜航」。两个序章分别引用蓝灯和红灯，JPEG 字节与对应原件一致。各卷的「灯号注」跳到本卷专属脚注，「返回灯号」回到本卷原注号。[Chrome 成品](chrome.epub) · [Android 成品](android.epub)
4. 分别在独立的 Foliate-js 阅读器中打开两份成品。阅读器加载完成后断开浏览器网络，通过侧栏逐本点开同名「序章」，对实际显示的图像取样。乙卷为 RGB(32, 107, 174)，甲卷为 RGB(186, 47, 40)。逐本点「灯号注」后看见对应脚注，再点「返回灯号」回读本卷正文。[外部阅读器中的脚注](foliate-note.png)
5. 对 EPUB 2 另测了嵌套 NCX 目录和书脊之外的注释页。TXT 与 EPUB 可混合导出。重复选同一作品、原件被换成另一本等操作会明确报错。合订前后核对整个 Web 样本书库的文件摘要，两份 Android 原件也分别与导入字节一致。

## 复验方式

- 从仓库根目录运行 `python -m pytest -o addopts='' -q -rs tests/test_novel_anthology.py`，安装 Chrome 和 Playwright 后可复验宽窄两次实际保存。受影响的导入、出版版式、正文插图和 #147 章节范围另有定向回归。[浏览器及引擎用例](../../../tests/test_novel_anthology.py)
- 在隔离的 API 35 模拟器安装具有 `.inboxqa` 后缀的 Debug APK 和对应测试 APK。运行 `adb -s "$SERIAL" shell am instrument -w -e class com.webnovel.mobile.NovelAnthologyDeviceTest com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner`。成品由测试从系统“下载”读回，可在被测应用外部文件目录的 `anthology.epub` 取到副本。[设备用例](../../app/src/androidTest/java/com/webnovel/mobile/NovelAnthologyDeviceTest.kt)
- 用 [Foliate-js 78914aef](https://github.com/johnfactotum/foliate-js/tree/78914aef4466eb960965702401634c2cb348e9b1) 的 `reader.html` 打开上面的 EPUB。在侧栏展开书名，选「序章」，依次点「灯号注」「返回灯号」。两份 EPUB 均用 EPUBCheck 5.3.0 的 `--failonwarnings` 检查，零错误、零警告。
