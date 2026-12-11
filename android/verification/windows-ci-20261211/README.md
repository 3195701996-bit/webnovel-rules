# Windows 交接与 CI 失败排查

- [首轮 Windows 运行](https://github.com/3195701996-bit/webnovel-rules/actions/runs/48775496864)：真实系统选书框取消成功；脚本打印中文时受到 Windows cp1252 控制台编码限制。已为脚本与工作流显式设置 UTF-8。
- [第二轮 Windows 运行](https://github.com/3195701996-bit/webnovel-rules/actions/runs/48776217844)：取消成功；选择文件时存在三个名为 Open 的可见按钮。脚本改为限定系统对话框的 IDOK 确认按钮，仍要求唯一、可见且可用，不任取第一个匹配。
- [同提交常规 CI](https://github.com/3195701996-bit/webnovel-rules/actions/runs/48776217798)：Android 编译成功；Python 3.11 / 3.12 均被静态检查中的 20 条 F811 拦住。它们均是复用 pytest 夹具的隐式导入；改为明确的同名导出，保留原有夹具注册及测试参数，不删除检查或测试。

本地使用与远端相同的 Ruff 0.17.7，按 CI 的完整选项检查全仓库，结果 0 错误。五个涉及夹具导入的测试文件复验为 19 通过、15 跳过；跳过需要独立 Samba 或 TLS Komga，不计为通过。授权阅读契约单独复验 18 通过、0 跳过。Windows 原生成功交接、实际解锁及冷启动续读仍需下一次真实 Windows 运行，不能由本地检查替代。
