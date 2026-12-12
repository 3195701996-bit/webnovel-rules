# 文档导航

[返回项目首页](../README.md) · [下载稳定版](https://github.com/3195701996-bit/webnovel-rules/releases/latest)

## 使用与开发

| 入口 | 内容 |
|---|---|
| [开发与验证](development.md) | 环境、Web 启动、Android 构建、测试与发布门 |
| [架构与数据边界](architecture.md) | 公共引擎、两个客户端、下载与进度、本地数据位置 |
| [书源制作指南](书源制作指南.md) | legado 规则与调试 |
| [适配器说明](adapters.md) | 专属适配器的设计背景；具体实现以当前注册表为准 |
| [贡献指南](../CONTRIBUTING.md) | 提交范围、验证、问题报告与数据保护 |
| [工具目录](../tools/README.md) | 契约、探针、发布验收、设备故障演练 |
| [脚本目录](../scripts/README.md) | 当前启动方式与旧同步入口说明 |

## 版本与维护

- [4.0.0 发布说明](4.0.0-release-notes.md)与[最终冻结验收](4.0.0-verification.md)记录交付源码、升级、产物及验证边界。
- **功能追溯入口：** [4.0.0 发布验收矩阵](4.0.0-acceptance-matrix.md)记录有效 154 项、阶段证据、补验及发布门；[开发状态](4.0.0-development.md#当前执行状态2026-12-12)说明现行范围。12 月 2 日的工作区和开发队列保留为历史快照，不再作为待办现状。
- [跨端界面定稿与可点击原型](design/reader-ui/README.md)覆盖 Android、桌面及触屏 Web 的页面、按键、返回行为和功能入口。
- [下一阶段功能盘点与迭代清单](iteration-backlog.md)记录 iQOO 真机走查、候选版功能、性能对比及下一阶段的验收清单。
- [同类阅读产品功能差距与迭代机会](competitor-feature-gaps.md)保留原 139 项及[第七轮 140–153](research/reader-workflows-round-7.md)。[第八轮新增目标 154–166](research/reader-workflows-round-8.md)区分缺少的操作、较弱的已有功能、可深化的局部优势，并逐项说明验收。[GitHub 检索与逐仓证据](research/github-reader-round-8.md)另记样本与未覆盖范围。
- [第九轮新增目标 167–171](research/reader-workflows-round-9.md)覆盖出版者分镜、订阅音频、DAISY 分级听书、停顿回听与可交换的分镜校订；[增量检索与边界](research/github-reader-round-9.md)和[逐仓名录](research/github-reader-round-9.tsv)保留可复查的来源。
- [书源和同类项目扩展调查](source-and-project-audit.md)汇总逐源实测、GitHub 项目索引和新增验收场景。
- [4.0.0 更新计划与开发验收](4.0.0-development.md)列出本版的开发顺序、双端入口和回归场景。
- [版本索引](releases/README.md)：稳定版与历史候选说明。
- [3.0.0 更新说明](3.0.0-release-notes.md)：用户可见功能与升级边界。
- [仓库维护约定](repository-maintenance.md)：分支、标签、Release、文档和截图规范。
- [历史资料索引](archive/README.md)：评审、设计研究及分轮验收记录。

历史记录包含当时未完成项、旧测试数量和本地路径，不能代替当前发布结论。已发布 APK 的精确源码以 Release 标签为准；文档更新不重写旧标签。
