# Windows 原生授权阅读验收

[真实 Windows 运行](https://github.com/3195701996-bit/webnovel-rules/actions/runs/48787176238)使用完整 Web 应用、真实系统选书框和官方 Thorium 3.5.1，最终退出码为 0。

依次取消、拒绝到期 Basic 测试书、提示原加密包缺少内嵌许可，再从书架选择含中文、空格和 `&` 的有效生产配置 EPUB。正式阅读器通过发行方公开口令实际解锁；从标题页翻到正文，终止该阅读器的全部测试进程，再启动新进程，从 Thorium 书库重新打开，回到相同 locator 和实际正文画面。导航标记消失后要求画面连续 2.5 秒稳定才取样，完整正文区域尺寸相同，未裁去标题或修改图像。

- [书架交接](shelf-handoff.png)
- [初次解锁](reader-first.png)
- [翻页后的实际正文](reader-second.png)
- [新进程恢复的实际正文](reader-resumed.png)
- [步骤、版本、样书摘要及阅读位置](result.json)
- [回下载后独立核对的像素差及摘要](receipt.json)

官方安装包按 SHA-256 验证，提取原始 NSIS 载荷。系统与阅读器保护保持启用，使用临时 Windows VM 的全新默认书库，不修改用户电脑或手机数据。本轮没有阻断 Windows 网络，不计为 Windows 断网实测，也没有生产签名的过期完整书。128 的 macOS 交接及离线、生产签名过期样本继续待补，正式发布门不由本专项替代。
