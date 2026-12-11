# 漫画阅读工具与交互回归

2026-12-11，基于 `3f3c8f1e` 加本轮改动。候选包身份、源码与安装包 SHA-256 见 [构建摘要](build-receipt.json)。只安装到 API 35 的 `ReaderPdf151` 模拟器，包名为 `com.webnovel.mobile.inboxqa`；没有升级或清理 iQOO 的日常应用。这不是发布 APK。

| 检查 | 结果与范围 |
| --- | --- |
| [Android 交互](native-final.txt) | **57 通过，无失败、无跳过**。包含新布局、中央点击与自动隐藏、短横屏、Compose 200% 字号、左右手布局、图像设置读回、放大镜、预读、未读跳转、离线文件阅读、免手持及小说控制器返回。 |
| [Web 阅读器](web-final.txt) | **62 通过**。实际 Chrome，使用仓库 Playwright 夹具；Browser plugin not available。窗口为 320×740、1180×820、740×360，各验 100% / 200% 字号，并联验既有手势、左右手、图像与预读功能。页面身份、可见内容、面板边界、实际操作、原页恢复和控制台均有断言。 |
| [Android 单元测试](unit.json) | **327 通过，无失败、无跳过**。见[同生产代码的构建日志](build-unit.txt)；最终[测试包构建](build-instrumentation.txt)仅继续修正测试输入。 |

## 用户能观察到的变化

默认底栏只保留章节导航、进度条和「更多」，高级操作移到阅读工具面板。短横屏收为一行，章节操作仍可从更多访问。大字号左右手栏使用有无障碍名称的图标。本地文件降级阅读也默认隐藏上下栏，只在中央小区域点击后出现；免手持仍可直接停止。

Web 设置面板按用途分组，在自己的范围内滚动，最大高度扣除顶栏的实际高度。放大字号或进入短横屏后，「完成」仍可到达，关闭后回原页及设置按钮。

详细规则与用例入口见[交互契约](../../../docs/api/manga-reader-controls.md)。

## 回归中发现并处理的问题

1. 新画面或弹窗刚建立时就请求焦点，会出现 FocusRequester 尚未初始化的崩溃。现在同时等待布局附着及所属窗口焦点。[早期失败记录](native-early-failures.txt)保留了异常。
2. 图像设置和免手持嵌在工具弹窗里，会形成两个模态窗口。现各自独立承载，先关闭工具面板，避免重复「完成」及焦点竞争。
3. 连续阅读重开后的中央短按可能因重组丢失。触控监听改用稳定的章节键和最新回调；原生图像设置用例在重开、读回处理后像素后，再实际点击中央进入设置。
4. 两页章节的系统连续滑杆默认键盘步长太小，四舍五入后页数不变。滑杆左右键现在明确调整一页；新界面用例直接聚焦滑杆验证 2→1→2。
5. 离线工具面板中的三等分章节按钮会将中文挤成竖排。改用按实际空间换行的按钮。

另有测试协议问题，与产品翻页错误分开记录：离线用例共用了上次阅读页设置，下一例会直接回到旧阅读器；现按用例隔离此偏好。硬件方向键用例曾在「返回」按钮获得焦点时仍要求漫画翻页，现明确切入键盘模式、聚焦画面，通过 Android 按键事件并核对实际可见图页，保留原来的页序和旋转断言。[修改前](native-input-before.txt)及[单项复验](native-input-after.txt)均保留；最终 57 项在同一次运行中全部通过。

## 复跑与边界

Android 构建使用独立 `.inboxqa` 后缀，运行 `native-final.txt` 中所列 13 个类／方法，runner 为 `androidx.test.runner.AndroidJUnitRunner`。Web 执行：

```sh
WR_TEST=1 WR_DISABLE_BACKGROUND=1 PYTHONDONTWRITEBYTECODE=1 venv/bin/python -m pytest -o addopts= -q \
  tests/test_manga_reader_tools_web.py tests/test_manga_reader_hand_layout_web.py \
  tests/test_manga_reader_turn_settings_web.py tests/test_manga_reader_magnifier.py \
  tests/test_manga_image_settings_web.py tests/test_manga_reader_prefetch.py --timeout=90
```

这是受控样书与模拟器的交互回归，不证明实体手柄、电子墨水屏、存储卡、蓝牙及所有公网来源均通过。对白模型、出版者文件交换等另有专用设备包和样本的用例，本轮调整入口并完成编译，尚未全部重跑。全部 161 项的最终冻结验收和保留的 10 个编号仍须继续。

测试结束后已移除两只 QA 包、确认没有端口转发并关闭本轮模拟器。[清理记录](cleanup.txt)。Chrome 测试进程与本机夹具随测试退出。

## 截图

默认底栏与本地工具面板：

![默认阅读底栏](android-compact.png)
![本地工具中的按钮按空间排列](android-local-tools.png)

短横屏、200% 字号：

![横屏默认栏](android-landscape-200.png)
![横屏单手栏](android-landscape-hand-200.png)

Web 窄屏和短横屏，200% 字号；面板内部可滚动：

![Web 窄屏设置](web-settings-320-2.png)
![Web 短横屏设置](web-settings-740-2.png)
