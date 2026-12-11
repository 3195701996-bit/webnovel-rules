# Windows 交接与 CI 失败排查

- [首轮 Windows 运行](https://github.com/3195701996-bit/webnovel-rules/actions/runs/48775496864)：真实系统选书框取消成功；脚本打印中文时受到 Windows cp1252 控制台编码限制。已为脚本与工作流显式设置 UTF-8。
- [第二轮 Windows 运行](https://github.com/3195701996-bit/webnovel-rules/actions/runs/48776217844)：取消成功；选择文件时存在三个名为 Open 的可见按钮。脚本改为限定系统对话框的 IDOK 确认按钮，仍要求唯一、可见且可用，不任取第一个匹配。
- [同提交常规 CI](https://github.com/3195701996-bit/webnovel-rules/actions/runs/48776217798)：Android 编译成功；Python 3.11 / 3.12 均被静态检查中的 20 条 F811 拦住。它们均是复用 pytest 夹具的隐式导入；改为明确的同名导出，保留原有夹具注册及测试参数，不删除检查或测试。

本地使用与远端相同的 Ruff 0.17.7，按 CI 的完整选项检查全仓库，结果 0 错误。五个涉及夹具导入的测试文件复验为 19 通过、15 跳过；跳过需要独立 Samba 或 TLS Komga，不计为通过。授权阅读契约单独复验 18 通过、0 跳过。Windows 原生成功交接、实际解锁及冷启动续读仍需下一次真实 Windows 运行，不能由本地检查替代。

第三轮真实 Windows 运行验证了取消、到期拒绝和缺许可三个界面结果，随后阅读器进程退出。核对 Thorium 3.5.1 的[官方启动入口](https://github.com/edrlab/thorium-reader/blob/v3.5.1/src/main/cli/index.ts)，发现它明确拒绝 `--force` 类参数；测试驱动先前添加的 Chromium 辅助功能参数触发了这条保护。驱动移除该参数，使用原生 UIA 客户端读取界面；不修改正式阅读器或绕过其启动保护。临时 Windows VM 改用事先断言不存在的默认书库，避免独立 profile 与产品正常文件交接落到不同实例。失败时只记录该 VM 中本测试安装的 Thorium 窗口和本地日志，以便继续依据实际结果定位。

第四轮真实 Windows 运行已完成书架交接、公开口令解锁和实际书页截图，停在测试读取进度记录。依据[官方进度持久化实现](https://github.com/edrlab/thorium-reader/blob/v3.5.1/src/main/redux/sagas/persist.ts)，新版在每本书的 `config-data-json/publication/<id>/locator.json` 写入实时进度，主状态文件主动省略实时阅读器注册表。驱动改读唯一样书的真实进度文件；保留翻页 progression 必须增长、冷启动 locator 相同及实际书页像素比对的断言。常规 CI 继续使用 `1fe4d3f4` 的完整测试运行；随后仅 Windows 驱动与说明变化触发的冗余 CI 已明确取消，不计为通过，最终冻结 CI 仍须完整重跑。

第五轮实际完成了翻页和进度落盘，冷启动时脚本在阅读窗口刚出现、正文仍为空的首帧立即判错。失败截图及可访问性记录确认当时正文尚未创建。渲染检查改为有界等待：必须出现非空正文、连续两帧稳定，且恢复页与保存页尺寸一致、像素差仍小于原阈值 1.5；错误页或一直空白仍在 30 秒后失败。没有用持久化文件相同替代实际画面相同。
