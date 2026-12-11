# webnovel_rules

**小说与漫画的发现、收藏、下载和日常阅读，一个公共引擎，两种独立客户端。**

[![CI](https://github.com/3195701996-bit/webnovel-rules/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/3195701996-bit/webnovel-rules/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/3195701996-bit/webnovel-rules)](https://github.com/3195701996-bit/webnovel-rules/releases/latest)

支持 legado 格式小说书源、多来源漫画适配器、离线书库、章节级追更，以及可预览和恢复的小说清洗。Web 适合电脑管理和阅读，Android 内嵌同一套 Python 引擎，不依赖电脑服务或云端账号。

每位读者管理自己的书库、进度和笔记。Web 自托管按人使用独立数据目录。4.0.0 开发版远程访问须设置机主密码，手机与电脑之间可由本人主动备份和迁移。

小说使用规则引擎及专属适配器，漫画按来源处理目录、图片与站点协议。在线功能受来源、依赖与网络影响，不保证所有来源持续可用。

同一套引擎，两种使用形态：

| 形态 | 说明 | 适用 |
|---|---|---|
| **Web 桌面端** | Flask 服务端 + 浏览器界面，在本机/局域网使用 | 电脑上看书、管理书库与任务 |
| **独立 APK** | 引擎以 Chaquopy 打包进安卓 App，**不连电脑、不连云端**，装上即用 | 手机在线/离线阅读 |

4.0.0 的平台范围为 Android APK，以及 macOS、Windows 上运行的 Web 服务。Linux 不再作为发布、适配或验收平台。

4.0.0 开发版已支持从书架导入 TXT、EPUB、CBZ 与单卷 CBR，查看追更收件箱，为指定收藏开启新章自动下载，用页书签或段落书签找回原处，并将一本书连同本地下载与个人阅读记录转移到另一台设备。开发分支支持自建来源分组、保存检索条件和订阅分类更新。在「发现订阅」中添加自己的 RSS 或 Atom 地址后，两端都可以离线阅读订阅提供的正文，也可把选中订阅按日期、篇数和未读状态编成一期 EPUB。个人书架也可按作者、标签和阅读状态检索，保存成智能分组后会随书目和进度自动更新。小说与漫画搜索均可多选具体版本加入书架。漫画可自定显示名、简介和封面，转移单书时可一起带走。漫画阅读器可调节本章预读页数、自动滚动或定时翻页，本地 CBZ 可导出带跨页标记的副本。也可把已下载的整册、单卷或单话导出为带作者、系列和卷号的 CBZ。小说阅读可开启行标尺或逐段聚焦，查看本章还要读多久，也可按手头的空闲时间从本地书架选一章。搜索、分类或订阅列表中可就地收藏漫画或把小说加入稍后读。从目录、书签或正文查找跳走后，小说阅读器支持返回刚才读到的位置。两端都可以复制段落引用，之后从自己保存的引用回到本地书中的原句。Android 可将最近读的书和页码放到桌面，点小组件续读，也可长按应用图标搜小说。内置书目面向一般小说与漫画读者，按出版受众筛选。青空文库的一般日本小说和中文维基文库的古典原著均可按作品版本检索。[功能与实测记录](docs/4.0.0-development.md)

> 当前稳定版本：**3.0.0（Android versionCode 179）**。
> [发布页与下载](https://github.com/3195701996-bit/webnovel-rules/releases/tag/v3.0.0) · [更新说明](docs/3.0.0-release-notes.md)。
> 同签名保留数据升级、准确源码 CI、141 项客户端单测、63 项界面验收及完整后端回归已通过；验证范围和限制见验收记录。电脑 Web 通过同版源码交付，安装 APK 不会自动更新电脑服务。

**快速入口：** [下载 Android](https://github.com/3195701996-bit/webnovel-rules/releases/latest) · [文档导航](docs/README.md) · [开发与验证](docs/development.md) · [版本记录](docs/releases/README.md) · [贡献指南](CONTRIBUTING.md) · [报告问题](https://github.com/3195701996-bit/webnovel-rules/issues/new/choose)

## 界面预览

以下为 3.0.0 实际运行界面，使用隔离演示数据；不是设计稿，不展示真实用户书库或阅读记录。书目与统计仅用于展示，不代表源站实时结果。

| Android · 浏览入口 | Android · 小说详情 |
|---|---|
| <img src="docs/screenshots/v3-android-browse.png" alt="Android 浏览页，漫画搜索、来源与探索入口" width="280"> | <img src="docs/screenshots/v3-android-novel.png" alt="Android 小说详情，目录与下载状态" width="280"> |

![Web 小说详情与章节查找](docs/screenshots/v3-web-desktop.png)

[手机宽度 Web 预览](docs/screenshots/v3-web-mobile.png) · [截图环境与复现边界](docs/screenshots/README.md)

---

## 系统全景

```
┌──────────────────────────── 同一套 Python 引擎 ───────────────────────────┐
│  engine/      书源规则执行器（搜索/详情/目录/正文/净化） + 漫画适配器      │
│  server/      Flask API：小说、漫画、任务、存储、网络、诊断                │
│  sources/     内置书源（小说 legado JSON / 漫画源配置）                   │
└──────────────────────────────────────────────────────────────────────────┘
        ▲ 浏览器直接访问                       ▲ 127.0.0.1 本机回环（App 私有）
        │                                       │
┌───────┴────────┐                    ┌─────────┴──────────────┐
│ Web 前端        │                    │ Android App（Kotlin +   │
│ templates/ +    │                    │ Jetpack Compose，原生   │
│ static/         │                    │ 界面，引擎随包内置）    │
└────────────────┘                    └─────────────────────────┘
```

APK 的独立性：引擎运行在 App 私有服务进程里，UI 通过本机回环 HTTP（带令牌）调用；
**不需要电脑、不需要云端账号、不经过任何第三方服务器**（除目标书源站点本身）。

---

## 核心能力

### 小说
- **书源管理**：导入 legado 格式书源（单个 / 数组 / `{"data":[...]}` 包装）；导入时**自动实测校验**
  （默认关键词"剑来"，可用 `ruleSearch.checkKeyWord` 指定），逐源标注 ✅/❌ 与失败原因
- **搜索**：按书名/作者跨源搜索（流式逐源上屏），结果按书名+作者分组合并，卡片内切换来源
- **爬取任务**：整书爬取、暂停/恢复/取消/删除、失败章节优先重试、断点续爬
- **阅读器**：三套阅读主题（白 / 护眼 / 夜间）、字号行距可调、进度实时记忆、净化规则
  （L7 补段落 / L8 整块去重 / L9 章尾清理，均有测试钉住）

### 漫画
- **内置漫画源**：拷贝漫画（copymanga）、JM 等多个适配器，逐源能力/分类/实测结论可查
- **搜索 / 分类浏览**：跨源流式搜索、单源搜索与排序（jm 支持 mr/mv/mp 等排序）
- **下载**：整话/选话下载、批量暂停恢复、断点续下、本地图片缺失检测与修复
- **阅读器**：纵向连续 / 横向翻页、双指缩放、小中央热区显隐工具栏、进度定位与预取；
  图片加载失败可在当前页重试，不用退出章节重来
- **章节与更新**：卷优先、章节身份匹配、更新预览及只补缺页，避免按目录序号误判章节

### 双端一致的体验
- **书架**：「最近阅读 / 已缓存 / 收藏」；历史包含在线未下载漫画，已缓存只读本地目录，收藏按实际已读集合显示未读数
- **统一进度格式**：小说 `book_progress.json`、漫画 `_history.json` 在同一运行实例中共用；电脑与独立 APK 各自存储，不自动跨设备同步
- **离线模式**：引擎未就绪时书架退化为本地只读索引，已下载内容照读不误
- **图片缓存**：占用统计 / 上限可调（256MB–不限）/ 一键清除（存储管理页）
- **备份恢复**：书源配置 + 阅读进度打包导出（不含正文与图片）
- **小说工具**：清洗预览、原文存档恢复、阅读版 TXT 导出、元数据修复；提交前检查修订，避免旧预览覆盖新内容

---

## 性能机制（为什么快）

在线加载不走"加大并发"的笨路（源站会风控），而是**按页分流 + 缓存命中**：

1. **`/urls` 批量接口**：打开一话一次返回每页加载方式——
   已下载 → 本地直出（磁盘毫秒级）；jm 等混淆源 → 服务器懒下载通道并**自动流水线预热**
  （你看第 1 页时后续页已在后台入库）；普通源 → **客户端直连源站 CDN，不经引擎中转**
2. **CDN 直连失败自动降级**服务器代理中继（带防盗链头），单图失败递进退避自动重试
3. **双通道图片加载**：可见页走交互通道（4 并发），后台预取走慢速通道（2 并发），
   预取永远抢不到交互请求的引擎线程
4. **搜索缓存跨端对齐**：请求参数与 Web 端归一，命中同一套服务端搜索缓存（重复搜索秒开）

---

## 设计原则：诚实性 UI

这套系统宁可"看起来笨"，也不在界面上撒谎（每条都有事故教训与测试/守卫）：

- 书源状态分**三轴**（人工校验 / 功能验证 / 移动可用性），不合成一个"可用/不可用"
- 断网时显示「本机当前没有网络」，而不是"没有结果"（归因错误曾让人以为书源全坏）
- 有记录但磁盘无内容时如实写「本机没有内容（长按可删除记录）」，不说"未读"
- 错误提示最多 3 行 + 逐源原因，不再整屏刷报错
- 恢复书源一次只恢复**一批**（避免把用户故意删掉的源带回来）
- 「重新净化」先干跑报"会清掉多少行"，确认后才动用户的书

---

## 仓库结构

```
app.py                 Web 端入口（Flask）
engine/                书源规则执行器 + 漫画适配器 + 净化器 + 下载器
server/                Flask API 蓝图（小说/漫画/任务/存储/网络/诊断）
templates/ + static/   Web 前端
sources/               内置书源（用户运行期新增/修改不入库）
android/               独立 APK（Kotlin + Compose，引擎经 Chaquopy 内置）
  app/src/main/java/com/webnovel/mobile/
    WnTheme.kt         共享色彩、排版与组件体系
    EngineData.kt      客户端解析层（契约守卫盯着，键名不可乱改）
tests/                 桌面全量测试
tools/                 契约守卫 / 探针（分页审计、目录完整性、章尾污染、本地计数核对）
docs/                  当前文档导航、版本说明与历史研究索引
design/                设计 token 与概念稿（不混作真实截图）
```

---

## 快速开始

### Web 端

```bash
python3.12 -m venv venv
venv/bin/pip install -r requirements.txt -r requirements-manga.txt
venv/bin/python app.py --host 127.0.0.1 --port 8766
# 浏览器打开 http://127.0.0.1:8766
```

### APK 构建

```bash
cd android
./gradlew :app:assembleDebug
# 产物：android/app/build/outputs/apk/{release,debug}/*.apk
# 也可以直接用 Android Studio 打开本目录，Sync 后 Run
```

要求：Android SDK 35、NDK 28.0.13004108、SDK CMake 3.22.1、JDK 17，以及与 Chaquopy 目标版本一致的 Python 3.13（用于 APK 构建）；
Web 服务端可使用 Python 3.11 或 3.12。完整环境、签名与升级边界见 [开发指南](docs/development.md)。

---

## 开发验证

离线回归与契约守卫是 CI 门禁；联网探针按实际来源选择执行，不把网络状态或单次探针结果当作全项目验收。完整命令与发布门见 [开发指南](docs/development.md)。

```bash
# ① 客户端逻辑单测（无需设备）
cd android && ./gradlew :app:testDebugUnitTest

# ② 桌面全量（引擎/服务端/契约/净化，约 2 分钟）
PYTHONDONTWRITEBYTECODE=1 WR_TEST=1 WR_DISABLE_BACKGROUND=1 \
  venv/bin/python -m pytest tests/ -o addopts='' -q -p no:cacheprovider
# 结果数量以当前提交的 CI 输出为准

# ③ 客户端↔服务端双向契约守卫（字段漂移防线）
venv/bin/python tools/check_client_server_contract.py
venv/bin/python tools/check_request_contract.py

# ④ 可复跑探针（数据质量自查）
venv/bin/python tools/probe_pagination_audit.py         # 多页正文
venv/bin/python tools/probe_toc_integrity.py            # 全目录
venv/bin/python tools/probe_chapter_tail.py             # 章尾污染
venv/bin/python tools/probe_local_counts.py             # API 数字 vs 磁盘

# ⑤ 正式发布前 APK 验收（只读；候选必须来自指定的干净提交）
EXPECTED_GIT_REVISION=<本次发布完整40位Git SHA> \
  tools/verify_android_release.sh <上一版-release.apk> <候选-release.apk> 3.0.0 <递增后的versionCode>
```

发布验收器还会核对包名、版本、v2/v3 签名证书连续性和 APK 完整性，并输出候选 APK 的 SHA-256；未提供准确的 `EXPECTED_GIT_REVISION` 会直接拒绝验收。构建、验收、覆盖升级和发布均需在本地与目标设备验证门全部关闭后进行。

---

## 书源格式（legado 兼容子集）

```json
{
  "bookSourceName": "示例源",
  "bookSourceUrl": "https://m.example.org",
  "searchUrl": "/search.php?searchkey={{key}}",
  "ruleSearch": {"bookList": "div.result p", "name": "a@text",
                 "author": "span.author@text", "bookUrl": "a@href"},
  "ruleBookInfo": {"name": "h1@text", "tocUrl": "{{$.}}"},
  "ruleToc": {"chapterList": "ul.list li", "chapterName": "a@text", "chapterUrl": "a@href"},
  "ruleContent": {"content": "#content@text", "replaceRegex": "##广告[^\\n]*"}
}
```

支持：CSS 选择器、`@json:` JSONPath、`@正则:`、模板 `{{key}}/{{page}}`、`##pat##repl` 清洗、
`||` 多规则、`@@` 链式、`@text/@href/@src/@html/@attr:x/@ownText/@textNodes`、`!N` 去首 N、
`tocSort:"url"` 目录按 URL 数字排序。详见 [docs/书源制作指南.md](docs/书源制作指南.md)。

书源合集参考：[liufuyou/read](https://github.com/liufuyou/read)、[aoaostar/legado](https://github.com/aoaostar/legado)。
开源合集时效性差，导入后系统会**自动校验并标记不可用**。

---

## 合规与边界

- 本系统只是**规则驱动的下载与阅读工具**，不内置任何受版权保护的内容；
  书源指向的站点与内容由用户自行选择与负责，请仅用于个人学习用途
- 用户运行数据默认保存在本机 `data/`，不入库、不上传。桌面端可在设置中[单独选择漫画临时缓存位置](docs/api/desktop-manga-cache.md)
- APK 不连电脑、不连云端，除目标书源站点外不与任何第三方服务器通信

---

## ☕ 赞赏支持

如果这个项目对你有帮助，可以请作者喝杯咖啡：

<img src="docs/images/wechat_reward_qrcode.png" alt="微信赞赏码" width="260">
