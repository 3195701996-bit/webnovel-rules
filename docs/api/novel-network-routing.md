# 小说代理切换与实际出站路径

2026-12-11，4.0.0 开发分支。这里只记录本次网络修复及专项验证，不代表所有来源或整版发布验收通过。

## 行为

- 小说默认使用与漫画相同的应用代理。设置页保存后，后续请求使用新连接池；启动时只有配置文件、没有 `WR_PROXY` 环境变量，也会读取保存值。
- 来源明确指定的安全代理优先于应用设置。没有应用代理时保留系统网络选择，包括系统 VPN 的分流；已有备用代理池仍仅用于直连失败过的站点。
- 启用可达性检查且应用代理不可达时，小说与漫画均暂交系统路由。设置页仍保留可编辑的原地址，不把临时回退说成已经清除设置。
- 切换时关闭闲置小说会话；在途会话在请求结束、所有已登记租约释放后关闭。保留每域并发信号量、限速窗口与任务记录。
- 向 requests 和 curl 会话发送请求时，显式传入已选应用或来源代理，避免 requests 用环境中的 HTTP 代理覆盖它。没有显式代理时继续使用系统默认路径。

`GET /api/net/proxy` 的 `novel` 增加 `configured_proxy` 与 `effective_proxy`。`mode` 区分 `env`、`set`、`file`、`system`、`pool`、`direct`；原字段保留。远程调用方得到脱敏地址。本机设置页用保存地址填充输入框，并另行说明当前回退状态。

## 发现的失败及验证

修复前，切换应用代理不会清空小说 Fetcher 的旧会话池。加入真实 HTTP 用例后，还复现 requests 在应用已选第二代理时返回系统代理正文。只有保存文件的接口状态曾显示 `direct`，代理不可达时小说状态却仍显示 `env`。

本次使用三个仅监听回环地址的 HTTP 端点，分别标识旧代理、新代理和系统代理。第一个请求保持未完成，再从正常设置接口切换代理并读取下一章；以两个端点收到的实际 URL 和响应正文核对路径。没有向请求地址中的公共 IP 发送直连请求，也没有访问漫画或小说站点。

| 验证范围 | 观察结果 | 证据 |
| --- | --- | --- |
| Python 请求、代理接口、租约、截止预算、连接绑定 | 176 项通过。实际请求分别经 cloudscraper/requests 和 curl 两条通道验证；旧响应正常结束，新响应来自新代理，系统代理收到零请求。 | [引擎及接口日志](../../android/verification/network-routing/python.txt) |
| Android JVM | 327 项通过，包含保存配置、回退与系统 VPN 文案的三项新增断言。 | [单元测试汇总](../../android/verification/network-routing/unit.txt) |
| iQOO V2304A，Android 16，独立 `.inboxqa` | 内嵌 Python 使用真实 HTTP 会话完成旧请求、新请求及系统代理优先级核对，退休会话全部释放。1 项通过。 | [真机日志](../../android/verification/network-routing/iqoo.txt) · [用例](../../android/app/src/androidTest/java/com/webnovel/mobile/NovelProxyTransportDeviceTest.kt) |
| Android API 35 隔离模拟器 | 应用代理不可达时保留输入地址；原生设置页显示系统路由。提交非法地址后保存失败，原状态与配置仍保留；点击清除后接口与页面一致。1 项通过。 | [原生操作日志](../../android/verification/network-routing/api35.txt) · [用例](../../android/app/src/androidTest/java/com/webnovel/mobile/NovelProxyRouteDeviceTest.kt) |

iQOO 的 Compose 活动测试首次停在 `Instrumentation.startActivitySync`，线程栈显示尚未进入测试的 `@Before` 或请求代码。已终止该次运行，将不需要界面的传输验证拆为独立用例；设置页用例在 API 35 完成。首次中止不计通过，也不据此推断产品请求故障。真机仅安装独立测试包，日常 `com.webnovel.mobile` 数据未参与。

## 未覆盖的范围

本次没有改变公网目标校验、DNS 重绑定防护或 VPN 设置。桌面域名解析为 `198.18.*.*` 时仍会被出站校验拒绝；不能把代理切换专项通过当作这些来源已恢复。当前来源正文、分类、图片解码仍按[逐源记录](../research/source-stage-results.md)单独验收。
