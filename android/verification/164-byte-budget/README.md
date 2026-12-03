# 按字节预算备读整话验收

基线为 `270cf608`。从 Web 漫画详情的「更多操作 → 订阅与本地内容 → 按字节预算备读」，或 Android 漫画详情的「更多操作 → 离线备读 → 按字节预算备读」进入。Android 阅读器的「离线备读」也打开同一面板。核对范围和空间后，点「按此预算开始」。[共享接口和计量口径](../../../docs/api/manga-reserve-budget.md)

## 样本和读回依据

河口测绘样书使用仓库自制的三张 PNG 图版。第 20、21 话先经正式下载入库，保留第 21 话中页的原图后，从样本下载目录移走这一页。第 22 话的 HTTP 图片响应省略长度头。每张图片大小依次为 6,411、6,256、6,117 字节，一话合计 18,784 字节。初始样本占 31,312 字节，连续可读一话。

| 操作 | 本轮接收的页图字节 | 连续能读到 | 页图请求 |
|---|---:|---|---|
| 磁盘保留量高于可用空间 | 0 | 第 20 话 | 0 |
| 从初始样本使用 38,345 字节预算 | 7,033 | 第 21 话 | 只补第 21 话中页。第 22 话首页读入 777 字节后停止，没有发布半页 |
| 从上述停止位置把预算调到 56,353 字节 | 18,784 | 第 22 话 | 第 22 话三页各一次。此前未完整接收的首页重新请求 |
| 从初始样本按普通后两话备读 | 25,040 | 第 22 话 | 四张缺页各一次，已存页重复请求 0 次 |
| 共享接口从初始样本直接给足 56,353 字节 | 25,040 | 第 22 话 | 与普通窗口相同的四张缺页，重复请求 0 次 |

两步预算备读共接收 25,817 字节。与一次给足的差额为首次中止的 777 字节。最终永久页图合计 56,352 字节。检查原有五张图的字节和修改时间。其他独立测试覆盖唯一损坏副本、竞争写入、旧下载目录，以及可用空间能容纳图片正文但差一字节无法容纳整块磁盘分配的情形。

Web 拒绝外部浏览器请求并使测试图片源离线，随后在本地阅读目录里打开第 20、21、22 话。每话三页分别在正常阅读器中解码，页面字节的 SHA-256 与原图比对。Android 使用新的 API 35 arm64-v8a 隔离模拟器，打开飞行模式并关闭 Wi-Fi，通过正式本地阅读器逐话翻到第三页，检查第三页独有的绿色签认图版和页号。

## 复跑

在安装了项目测试依赖、Playwright 和 Chrome 的环境中，从仓库根目录运行：

```sh
python -m pytest -q tests/test_manga_budget_reserve.py tests/test_manga_budget_reserve_web.py
python tools/check_request_contract.py
```

Android 使用名为 `ReaderReserve140` 的联网 API 35 专用模拟器。按 [隔离测试包构建步骤](../142-repeated-footers/README.md) 安装应用和仪器 APK，包名后缀为 `.inboxqa`。下面使用本次的模拟器序列号，每个方法自行建立独立作品。

```sh
serial=emulator-5642
test "$(adb -s "$serial" emu avd name | head -1 | tr -d '\r')" = ReaderReserve140 || exit 1
for phase in ordinaryWindowByteComparison reserveWithByteLimitAndReadAllCompleteOffline; do
  adb -s "$serial" shell am force-stop com.webnovel.mobile.inboxqa
  adb -s "$serial" shell am instrument -w -e class "com.webnovel.mobile.MangaOfflineReserveDeviceTest#$phase" \
    com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner
done
```

每轮输出应分别显示 `OK (1 test)`。测试数据来自测试包内样本和本机 HTTP 服务，预算页经过正式图片流、写入和下载队列。

## 2026-12-03 实测版本

共享实现 `2ebcbdfc`，Web 入口 `779eb092`。分别运行共享的 10 项专测、Chrome 的 1 项正常入口用例。下载完整性、暂停与恢复、前台阅读优先、存储失败、自动下载和 #140 等相关用例合计 157 项。请求契约检查扫描了 110 个写接口和 175 个调用点，未解析请求体和问题均为 0。

Android 预算用例从正式详情进入；普通窗口对照复用 #140 的正式开关和 advance 接口。另用同一版原生及共享代码执行 `android/tools/verify_manga_offline_reserve.sh`，五项断言用例通过，中间的强制终止阶段按预期报告进程退出。覆盖断网、重开、单缺页续补、关开关和关闭后读到末页。

最终设备安装文件与本机构建产物的 SHA-256 相符。已逐一检查六个共享 Python 模块的构建输入与对应包内模块，以及三份打包 Web 资源与本次提交的字节。

| 隔离 APK | SHA-256 |
|---|---|
| 应用 | `ac2e11c633a820d36414a490fabe7314a844f487e86e7c7859308cd56bee4a3e` |
| 仪器测试 | `c4c9a1f2e62d1bb6231eff016e448ac80db16417f239206697354569f8d0cabb` |
