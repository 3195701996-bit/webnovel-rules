# 书源清单与分阶段实测

2026-11-30。桌面使用隔离临时数据目录，包含对默认停用来源的单独只读测试。Android 使用 API 36 模拟器和独立 QA 应用。先按出厂配置实测，再对停用源通过诊断接口逐项复验，保留原启停设置。遇到以感言或序文开头的样本，单独复验实际章节。两组均未更改生产书库或源启用偏好。安卓小说通过要求返回搜索结果、非空目录和可读取样章。漫画通过要求实际取得并解码首图。整书完整性需要另验。

## 小说

36 个 JSON 文件按 UID 合并为 32 个来源。其中 17 个 Android 默认启用，15 个默认停用。按仓库桌面配置启用 6 个 UID。相同 UID 的多份配置合并计数，同模板的不同镜像保留各自的结果。目录条目数、正文长度来自探针挑选的样书，不是网站藏书量。

| UID | 配置份数 | 解析方式 | 桌面启用 | 安卓默认 | 桌面本轮 | Android 模拟器本轮 |
|---|---:|---|---|---|---|---|
| `81zw.org` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 1053 项目录 · 第一章 绯红 · 2561 字 |
| `kcshu.com` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 1453 项目录 · 第一章 绯红 · 2561 字 |
| `qb5200.org` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 300 项目录 · 第一章 山边小村 · 2491 字 |
| `quanben.io` | 1 | quanben_io | 启用 | 停用 | 搜索 · 超过单阶段时限 | 通过 · 1279 项目录 · 第一章 惊蛰 · 3001 字 |
| `quanben5.com` | 1 | quanben | 启用 | 停用 | 搜索 · 超过单阶段时限 | 搜索 · 超过单阶段时限 |
| `quanben8.com` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 1313 项目录 · 第一卷 笼中雀 第一章 惊蛰 · 3046 字 |
| `quanbenw.com` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 2425 项目录 · 第一章 山边小村 · 2491 字 |
| `quanbenxiaoshuo.com` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 搜索 · ReadTimeout: HTTPConnectionPool(host='www.quanbenxiaoshuo.co |
| `www.biquge.company_www.biquge.company` | 2 | biquge_common | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 搜索 · 搜索无结果 |
| `www.yuzhaiwuh.xyz__` | 2 | biquge_common | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 搜索 · 超过单阶段时限 |
| `www.aozora.gr.jp` | 1 | aozora | 启用 | 启用 | 目录 · 本机 DNS 返回保留地址 | 通过 · 《走れメロス》1 项目录 · 9,891 字 · 阅读版 TXT 首尾核验 |
| `zh.wikisource.org` | 1 | wikisource | 启用 | 启用 | 目录 · 域名解析到保留地址 | 通过 · 123 项目录 · 第一回 · 4739 字 |
| `啃书网_kenshuwx__www.kenshuzw.la` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1404 项目录 · 第一章 惊蛰 · 3029 字 |
| `夜天连看_com__www.yetianlian.com` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 1314 项目录 · 第一卷 笼中雀 第一章 惊蛰 · 3046 字 |
| `夜天连看_info__www.yetianlian.info` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1314 项目录 · 第一卷 笼中雀 第一章 惊蛰 · 3046 字 |
| `夜天连看_la__www.yetianlian.la` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1314 项目录 · 第一卷 笼中雀 第一章 惊蛰 · 3046 字 |
| `夜天连看_xyetianlian__www.xyetianlian.com` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1314 项目录 · 第一卷 笼中雀 第一章 惊蛰 · 3046 字 |
| `大帝书阁_bbqsk__www.bbqsk.net` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 1314 项目录 · 第一章 惊蛰 · 3049 字 |
| `大帝书阁wap_ddsk2__wap.dingdiansk.com` | 1 | ddsk | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1314 项目录 · 第一章 惊蛰 · 3053 字 |
| `大帝书阁wap_ddsk__wap.ddsk.la` | 1 | ddsk | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1314 项目录 · 第一章 惊蛰 · 3053 字 |
| `思路客_isiluke__www.isiluke.net` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 搜索 · _Blocked: blocked: HTTP 500 |
| `思路客_isiluke_la__www.isiluke.la` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1312 项目录 · 第一章 惊蛰 · 3046 字 |
| `思路客_isiluke_org__www.isiluke.org` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 搜索 · HTTP 503 |
| `思路客_m__m.isiluke.net` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 搜索 · HTTP 503 |
| `爱下书_aixiashu__www.aixiashu.net` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1313 项目录 · 第一章 惊蛰 · 3046 字 |
| `爱下书_aixiawx__www.aixiawx.com` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 1313 项目录 · 第一章 惊蛰 · 3046 字 |
| `爱下书_aixiaxsw__www.aixiaxsw.com` | 1 | 规则 | 停用 | 停用 | 搜索 · 域名解析到保留地址 | 通过 · 1451 项目录 · 第一章 绯红 · 2563 字 |
| `爱下书_ixdzs8__ixdzs8.com` | 2 | ixdzs | 启用 | 启用 | 搜索 · 域名解析到保留地址 | 搜索 · 超过单阶段时限 |
| `笔趣阁新_xinbqg__www.xinbqg.org` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1315 项目录 · 第一章 惊蛰 · 3043 字 |
| `精华书阁_m.jhsssd.com_` | 2 | jhsssd | 启用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1316 项目录 · 第一章 惊蛰 · 3037 字 |
| `顶点_m__m.23uswx.la` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1312 项目录 · 第一章 惊蛰 · 3062 字 |
| `顶点镜像_23us__www.23us.tw` | 1 | 规则 | 停用 | 启用 | 搜索 · 域名解析到保留地址 | 通过 · 1312 项目录 · 第一章 惊蛰 · 3044 字 |

默认启用的 17 个源中有 14 个通过，默认停用的 15 个中也有 10 个通过。青空文库默认启用。9 个目录以序文或感言开头的来源单独复验了实际章节，表中显示最终所取样章。中文维基文库和青空文库使用本地书目检索，打开目录时取上游页面。

## 漫画

当前注册 8 个漫画适配器。Android 有 7 个日常来源，拷贝网页版限桌面。下表列出内置来源的取数记录。

| 源 | 桌面本轮 | Android 模拟器本轮 |
|---|---|---|
| `copymanga` | 首图 · 域名解析到保留地址 | 通过 · 5 项目录 · 本话 24 张 · 首图 344,974 字节 JPEG |
| `jm` | 首图 · 域名解析到保留地址 | 通过 · 1 项目录 · 本话 35 张 · 首图 280,322 字节 WEBP |
| `mangadex` | 修复后搜索 Yotsuba 返回 22 部，抽查到 1075 × 1301 的 JPEG | 《恋人手中四叶草》目录 226 项，所选章节 19 页，首图解码为 835 × 1200 |
| `baozi` | 搜索 · HTTP 403 | 搜索 · HTTP 403 |
| `nhentai` | 首图 · 域名解析到保留地址 | 通过 · 1 项目录 · 本话 29 张 · 首图 284,438 字节 WEBP |
| `copymanga_web` | 首图 · 域名解析到保留地址 | 桌面通道 |
| `xkcd` | 搜索 · 域名解析到保留地址 | 通过 · 1 项目录 · 本话 1 张 · 首图 52,253 字节 PNG |
| `xkcd_tw` | 应用请求遇到代理 DNS 返回保留地址。独立读取译站原图成功 | 通过 · 第 353 篇搜索、详情、第二页归档、整篇下载和本地阅读 · 1036 × 1176 JPEG |

历史设备记录中，拷贝漫画首图为 1000 × 1587，禁漫天堂为 1280 × 1808，nhentai 为 1280 × 1816，xkcd 为 492 × 487。MangaDex 初测收到网页，修复参数后取得可解码图片。包子漫画的失败记录保留在表内。

### 作者中文绘本（历史验证，已退出内置源）

从作者书架逐本打开 37 部中文绘本，核对作品身份、页数与图片清单，共 666 页。书架提供 8 个题材、4 个年龄段、10 个人物入口。每本保留作者姓名、原作链接与许可。[作者书架](https://phg1024.github.io/wukong-and-friends/zh/) · [作品许可](https://phg1024.github.io/wukong-and-friends/zh/license.html)

Android API 36 通过应用的搜索和分类分别打开《十个装一袋》和《重复四次》，整本下载后从本地目录逐页解码。每本 18 页，36 个本地文件的 SHA-256 均与作者对应页一致。其余 35 本核对到页清单。[设备用例](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

## 新增源的内容复核

中文维基文库提供精选的古典小说版本。可输入简繁书名、作者，或输入“古典小说”查看已接入的选本。目录与正文由官方 MediaWiki 接口取得，按原站顺序保留序文和卷名。通过普通爬取器回放官方响应，20 个版本合计有 1,469 项目录。本轮抽查 70 项正文，覆盖每本首、中、末项，并在首项为序时尽可能追加第一回或第一卷。下表列出首、中、末项清洗后的字符数。

| 作品版本 | 目录项（含序、附录） | 首项字符 | 中间项字符 | 末项字符 |
|---|---:|---:|---:|---:|
| [三國演義](https://zh.wikisource.org/wiki/三國演義) | 123 | 1,260 | 5,378 | 6,584 |
| [紅樓夢](https://zh.wikisource.org/wiki/紅樓夢) | 120 | 8,000 | 6,583 | 7,779 |
| [儒林外史](https://zh.wikisource.org/wiki/儒林外史) | 56 | 7,061 | 5,823 | 3,439 |
| [隋唐演義](https://zh.wikisource.org/wiki/隋唐演義) | 100 | 6,405 | 8,412 | 7,858 |
| [醒世恆言](https://zh.wikisource.org/wiki/醒世恆言) | 41 | 589 | 33,725 | 5,744 |
| [初刻拍案驚奇](https://zh.wikisource.org/wiki/初刻拍案驚奇) | 40 | 13,185 | 6,701 | 9,630 |
| [老殘遊記](https://zh.wikisource.org/wiki/老殘遊記) | 21 | 661 | 4,904 | 5,922 |
| [孽海花](https://zh.wikisource.org/wiki/孽海花) | 35 | 1,949 | 7,224 | 8,547 |
| [西遊記](https://zh.wikisource.org/wiki/西遊記) | 101 | 7,035 | 7,212 | 6,962 |
| [水滸傳 (70回本)](https://zh.wikisource.org/wiki/水滸傳_%2870回本%29) | 75 | 7,224 | 10,460 | 6,853 |
| [水滸傳 (100回本)](https://zh.wikisource.org/wiki/水滸傳_%28100回本%29) | 102 | 922 | 6,949 | 9,793 |
| [水滸傳 (120回本)](https://zh.wikisource.org/wiki/水滸傳_%28120回本%29) | 122 | 2,798 | 7,928 | 9,122 |
| [鏡花緣](https://zh.wikisource.org/wiki/鏡花緣) | 100 | 3,150 | 3,875 | 3,327 |
| [封神演義](https://zh.wikisource.org/wiki/封神演義) | 100 | 3,768 | 5,318 | 5,083 |
| [兒女英雄傳](https://zh.wikisource.org/wiki/兒女英雄傳) | 42 | 467 | 10,451 | 39,657 |
| [警世通言](https://zh.wikisource.org/wiki/警世通言) | 41 | 598 | 7,949 | 37,586 |
| [喻世明言](https://zh.wikisource.org/wiki/喻世明言) | 41 | 620 | 6,540 | 19,030 |
| [二刻拍案驚奇](https://zh.wikisource.org/wiki/二刻拍案驚奇) | 41 | 1,146 | 8,667 | 12,881 |
| [官場現形記](https://zh.wikisource.org/wiki/官場現形記) | 60 | 7,411 | 12,491 | 8,783 |
| [二十年目睹之怪現狀](https://zh.wikisource.org/wiki/二十年目睹之怪現狀) | 108 | 1,910 | 4,996 | 6,540 |

《警世通言》页头的介绍提前链接了后面的卷。解析器优先使用正式目录里的顺序和标题。《官場現形記》目录把第五十八回也指向第五十七回。已用相邻章节的导航及第五十八回的章头对照，修正这个已确认的错误链接。Android 模拟器从正式目录接口得到 60 回，第五十七、五十八回分别读到 9,710 和 12,474 字符的不同正文。[第五十七回](https://zh.wikisource.org/wiki/官場現形記/57) · [第五十八回](https://zh.wikisource.org/wiki/官場現形記/58) · [第五十九回](https://zh.wikisource.org/wiki/官場現形記/59)


xkcd 按官方归档的标题或编号搜索，支持最近和最早发布两种浏览顺序。每篇静态漫画对应一个下载单元。桌面保存并回放官方响应，解码第 353 篇《Python》得到 518 × 588 的 PNG，共 90,835 字节。Android 模拟器从产品下载接口保存第 353 篇，再走本地目录确认该篇已下载，并用 Android 图像解码器打开文件。另一次来源自检独立取得第 1987 篇的 PNG 首图，52,253 字节。[官方 JSON](https://xkcd.com/json.html) · [作品授权](https://xkcd.com/license.html) · [验证用例](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

桌面在当前 DNS 环境下对保留地址拒绝出站。模拟器的实际请求结果与桌面存在差异。iQOO 的系统安装器拒绝了独立 QA 包，当次没有获得 iQOO 业务结果。


Pepper&Carrot 以译本作为作品身份，以官方集数作为章节身份。实测中文目录有 39 集，第一集《飞行魔药》的 5 页都已下载并逐个用 Android 解码。本地阅读清单逐页返回本地图片地址；重复下载可复用小尺寸末页。当时英语和法语版也已接入。此项历史下载验证采用中文版，现行内置来源已移除该系列。[作者提供的 API](https://www.peppercarrot.com/en/documentation/130_API.html) · [中文目录](https://www.peppercarrot.com/cn/webcomics/index.html)

### 青空文库

官方书目快照按作品卡编号区分版本。离线索引压缩约 184 KiB；同一作品的著者和译者分别归并。短篇《走れメロス》在 Android 模拟器经共享引擎取样得到 9,891 字，生成阅读版 TXT 后核对了开篇和结尾。《吾輩は猫である》在模拟器由同一目录接口取得 11 章。用官方《こころ》文件额外核验了 110 个小节，标题保留上中下卷以区分反复出现的“一”。5,015 是索引条目数。本轮未逐本下载验收。[官方书目](https://www.aozora.gr.jp/index_pages/person_all.html) · [《走れメロス》底本](https://www.aozora.gr.jp/cards/000035/card1567.html) · [《吾輩は猫である》底本](https://www.aozora.gr.jp/cards/000148/card789.html)

## 公共书目取回正文

同一台 API 36 模拟器从应用的书目列表进入，由内置引擎请求上游并导入 EPUB，再通过本地章节接口核对内容。目录项数包含书籍附带的前后页。

| 书目 | 选书方式 | 本地取回结果 |
|---|---|---|
| [Wolne Lektury](https://wolnelektury.pl/opds/) | 读取官方 OpenSearch 说明，按书名检索《Latarnik》 | 14 个目录项。找到含该作品开篇的章节，13,188 字符。 |
| [Unglue.it](https://unglue.it/api/help) | 从 EPUB 书目选取《Lagos_2060》 | 20 个目录项。核对小说《Amphibian Attack》所在章节，67,294 字符。 |

## 外部小说规则合集

Android 实际加载 XIU2 的 22 项清单。当前引擎在取样前判定 17 项需要其他能力，剩余 5 项各自运行搜索、目录、正文探针。本轮的 5 项均在搜索阶段停止。模拟器环境与测试时间会影响结果，读者可在仓库条目中重新取样。各条结果按规则内容保存，更新后的规则需要重新验证。[作者清单](https://github.com/XIU2/Yuedu/blob/426b24f59aa763ee0f2d9cc094612d2ef42c8293/shuyuan) · [设备探针](../../android/app/src/androidTest/java/com/webnovel/mobile/SourceRepositoryProbeTest.kt)

| 来源 | 本次搜索结果 |
|---|---|
| 得奇小说网 | 15 秒阶段超时 |
| 快书网 | TLS 连接失败 |
| 天天看小说 | HTTP 403 |
| 手机小说 | 搜索结果为空 |
| 就爱文学 | 读取超时 |

另在 Android 打开 Venera 的索引，筛选 MangaDex 后得到需要插件运行时的提示。此公共索引的 33 项仅计入候选。

### 书香之家 34 项规则

2026-11-30 在 API 36 模拟器的独立测试包加载作者发布的固定版本。34 项中有 6 项声明使用当前规则引擎未支持的脚本，分别为学笔网、独阅读、小疙瘩、酷匠网、番茄中文、ESJ轻小说。其余 28 项逐项运行应用的搜索、目录及正文探针，本次全部止于搜索。表中连接问题限于当次网络环境。返回空结果只能说明该规则与当次测试词的组合未取得书目。[固定版本](https://github.com/aikankankanhhh998/shuxiangzhijiayuan/blob/af4209e5cc687d773a2d98d0f56ef8cb00a80d40/All.json)

| 本次搜索结果 | 项数 | 规则名称 |
|---|---:|---|
| 读取超时 | 6 | 妙笔阁、笔趣阁、3Q读书、八一中文②、八一中文③、顶点小说④ |
| 连接中断 | 3 | 巴巴鱼、八一中文①、顶点小说⑤ |
| 搜索无结果 | 9 | 书仓网、追呦文学、起舞中文、笔下文学、番茄小说②、耽美小说②、顶点小说①、顶点小说②、顶点小说③ |
| 代理连接失败 | 4 | 笔趣阁①、燃文小说②、武林中文①、武林中文③ |
| HTTP 404 | 2 | 猎文网、燃文小说① |
| HTTP 502 | 1 | 耽美小说③ |
| TLS 连接失败 | 1 | 甜梦文库① |
| HTTP 403 | 2 | 顶点小说⑥、武林中文② |


### xkcd 繁中译本

译站公开索引返回 697 个原作编号，当前收录其中 692 篇可完整静态阅读的译本。三个专用互动页面、两个 GIF 暂未列入静态目录。译本保留原作编号、译者 CQD、原作与译本网址，读者可按中文标题或编号搜索、按原作编号或翻译时间浏览。与英文原版同为第 353 篇的作品各自保留下载和阅读身份。[译者的接口说明](https://github.com/CQD/xkcd.tw#readme) · [译本示例](https://xkcd.tw/353)

API 36 隔离模拟器从产品接口下载第 353 篇《Python》，本地目录返回一页，系统解码为 1036 × 1176。离线文件和独立获取的译站 JPEG 都是 405,672 字节，SHA-256 同为 `2d94002ba31504483fca54571c40d2b20c8edd05877bba1bfa2e687325b5b5f2`。该轮桌面正式请求受当前代理 DNS 影响，桌面源站直连仍记未通过。[模拟器验收](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)


### 中文古典与青空分类扩充

中文维基文库增加《说岳全传》。API 36 模拟器从简体检索词打开对应繁体作品，取得 80 回目录。第 1、40、80 回分别读到 4,218、5,957、3,074 个字符。三个版本的《水浒传》各自保留作品页地址。「三言二拍」的 5 种选本可从分类页进入。[《說岳全傳》原书目录](https://zh.wikisource.org/wiki/說岳全傳)

调整受众前的测试曾使用以下索引，现行内置书目已排除儿童分类。旧版本的构建工具同时接纳 NDC 913 与 K913，筛选作品著作权标记为「なし」且有本站 XHTML 的记录，按原作品卡地址去重。合计 6,254 张作品卡，新增 1,239 张儿童小说作品卡。与扩充前的索引逐字段比较，原有 5,015 张卡的标题、读音、作者译者、作品与正文地址、更新日期均相同。可按 XHTML 文件更新日期或书名读音浏览，也可单独查看儿童小说及 65 张列有译者的作品卡。该索引随应用更新。书目数据由青空文庫按 CC BY 4.0 提供，本项目做了筛选、合并和压缩。[官方分野与书目说明](https://www.aozora.gr.jp/guide/nyuumon.html) · [授权及来源说明](https://www.aozora.gr.jp/guide/kijyunn.html) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

在 Android 模拟器从第 42 页读到末尾的 9 张儿童小说作品卡。通过普通小说搜索选中《ごん狐》的新美南吉版本，由作品目录读完 6 节，共 4,862 个字符。[原作卡](https://www.aozora.gr.jp/cards/000121/card628.html) · [设备用例](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

### Pepper&Carrot 日、韩、德、西语译本（历史验证，已退出内置源）

2026-11-30 桌面实测。官方索引共 39 集，各集译本取并集后有 70 个语言标识。本次增加 4 个译本，与原有中、英、法语合计 7 个。按系列名搜索返回这 7 个独立作品，按各自语言检索、分类浏览和打开详情均成功。7 个译本的目录逐项核对了集号、当地语言目录中的标题和章节链接。韩语网页也列出未翻译集，按索引过滤后保留第 1–32、37 集。直接请求第 33–36、38、39 集图片均返回缺译提示。[官方逐集索引](https://www.peppercarrot.com/0_sources/episodes.json) · [韩语目录](https://www.peppercarrot.com/kr/webcomics/index.html)

| 新增译本 | 实测章节数 | 逐页核对的图片 URL 数 | 整章下载并解码的样本 | 已解码页数 | 样本字节数 |
|---|---:|---:|---|---:|---:|
| 日语 `ja` | 39 | 363 | 第 1、39 集（5 + 13 页） | 18 | 8,511,127 |
| 韩语 `kr` | 33 | 287 | 第 1、37 集（5 + 10 页） | 15 | 7,128,956 |
| 德语 `de` | 39 | 363 | 第 1、39 集（5 + 13 页） | 18 | 8,602,442 |
| 西班牙语 `es` | 39 | 363 | 第 1、39 集（5 + 13 页） | 18 | 8,527,471 |
| 合计 | 150 | 1,376 | 8 个译本章节 | 69 | 32,769,996 |

150 个章节页全部经适配器实际解析。按官方命名规则逐页核对图片 URL 的域名、集目录、语言前缀和连续页码，从 P00 到索引给出的末页（含）。图片下载和像素解码覆盖表中的 8 个整章，69 页均通过 Pillow 解码为 JPEG。四种译本第 1 集 P01 的图片 SHA-256 各不相同。三种原有译本本轮各核对了 39 集目录。[官方页码与文件名说明](https://www.peppercarrot.com/en/documentation/130_API.html)

本机默认 DNS 为官网返回保留地址，应用请求器拒绝连接。实测仅在验证进程中对官网域名采用公共 DNS 返回的公网地址，目录、章节及图片均使用项目原有请求器访问 HTTPS 官网。遇到瞬时 TLS 断连的请求已重试成功。

Android API 36 从来源分组分别搜索日、韩、德、西语译本。从搜索结果打开四份真实目录，逐一检查集号单调递增、没有重复，第 1 集位于首项。四种译本的第一集各有 5 页，合计 20 页通过 Android 位图解码。初次检验发现带冒号的本地化回目会把第 10 集排在第 1 集前，已在在线和离线排序实现中修正，并共用同一份排序样本。此项使用 QA 安装包。[联网验收](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt) · [两端排序样本](../../android/app/src/test/resources/manga_chapter_order_parity.json)

### 内置书目受众调整

2026-12-01 从古登堡官方总目核对了 79,769 条版本元数据。此前在分类、搜索和文件入口都能复现三个遗漏：图画书主题附带地区名（23594）、副标题明示给幼儿的戏剧（51180），以及完整记录标明儿童故事、搜索结果却缺少该标记的版本（54050）。修订后，有低龄受众依据的版本从 1,504 个增加到 2,015 个。新增的 511 个版本中，510 个有明确的儿童文学体裁，另一个有明确的出版副标题。仅有宽泛青少年体裁的书不作为这一轮新增排除项。原表中有依据的版本全部保留。[古登堡总目](https://www.gutenberg.org/ebooks/offline_catalogs.html) · [副标题实例](https://www.gutenberg.org/ebooks/51180) · [可复跑的元数据核对工具](../../tools/check_opds_audience_snapshot.py)

手机宽度 Chrome 重放原始书目字段，确认三个版本的列表和详情均无取书按钮，直接重放旧文件地址也会在传输前被拒绝。《傲慢与偏见》的卡片和取书入口可用。同样的三条旧取书请求在断网的 Android API 35 模拟器上经内置引擎核对，没有请求文件，也没有创建本地书籍。单本加入书架、批量加入和已保存的旧版本入口也按当前书目重新判断。[书架回归](../../tests/test_batch_shelves.py) · [Android 书目回归](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

公开书目未注明年龄时，取得文件后、写入书库前还会检查文件本身。EPUB 使用当前阅读版本的出版受众与适读年龄字段；CBZ 使用 ComicInfo 的 Early Childhood 分级。用同名工程报告及测绘图的合成样本验证，教师版、混合受众版、适合所有人的漫画均可导入。不含受众说明的文件无法仅凭这些字段判断。这里检查的是下载文件的元数据，无须解析故事正文推测读者年龄。[EPUB 取书回归](../../tests/test_opds_epub_audience.py) · [漫画取书回归](../../tests/test_opds.py) · [ComicInfo 分级规范](https://anansi-project.github.io/docs/comicinfo/schemas/v2.0)

2026-12-01 复核古登堡初级读本。第 40415 版《Tower's Little Primer》的出版分类为初级读本，副标题明确指向小学最低年级。另外 11 个版本同时归入初级读本和儿童故事、诗歌或戏剧等类别，已一并补入。对账后的古登堡版本快照含 1,504 个有受众依据的版本。相同题名的私人条目、面向教师的研究版和仅有「初级读本」分类的未核实版本有各自的对照用例。[出版方版本卡](https://www.gutenberg.org/ebooks/40415) · [初级读本主题目录](https://www.gutenberg.org/ebooks/subject/5491) · [快照生成与回归](../../tests/test_opds_preset_audience.py)

使用同一批官方元数据重放，搜索与详情入口中第 40415 版均由 1 条变为 0 条。第 14642 版的 25 条推荐在应用中原有 13 条可见，现在保留 11 条。《傲慢与偏见》等其余作品保持原序。Android API 36 的隔离书库断网后重放旧链接，第 40415 版 EPUB 和第 26164 版 TXT 均在请求书籍和写入书架前返回受众提示。[推荐页](https://opds-test.pglaf.org/opds/also?id=14642) · [Android 旧目录验收](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

2026-12-01 补查了推荐页与单篇作品的入口。古登堡官方主题 3605 明确标注面向儿童的图画书，补入了 36 个此前只按书架会漏掉的版本。Wolne Lektury 两部已核实的低龄合集另有 38 个单独编目的篇目，补入这些版本后，共有 40 个作品标识及 276 条官方文件地址参与筛选。更新后的内置目录用同名但来源不同的成人测绘手记作对照，仍能导入并原样取回手记。Android API 36 在断网的隔离书库中重放过期目录的取书请求，均在书库写入之前返回受众提示。本次只读取出版方书目元数据。[古登堡版本元数据](https://opds-test.pglaf.org/opds/publications?id=63692) · [Wolne Lektury 合集元数据](https://wolnelektury.pl/api/books/tuwim-lokomotywa-i-inne-wiersze-dla-dzieci/) · [受众与旧链接回归](../../tests/test_opds_preset_audience.py)

古登堡的「下载这本书的人也看过」栏目现已纳入受众筛选。用《傲慢与偏见》的两页官方推荐元数据回放，第一页保留 23/25 条，第二页保留 22/25 条。五条已确认的低龄版本在作品列表生成前移除，其他记录的顺序一致。对已排除版本的五个官方 EPUB、TXT 格式地址逐一提交导入，均在下载前被拒绝。Android API 36 在断开网络后重放旧目录的 EPUB 与 TXT 取书请求，均收到明确的受众提示。此次仅核对书目和文件地址。[官方推荐](https://opds-test.pglaf.org/opds/also?id=1342) · [版本及取书链接回归](../../tests/test_opds_preset_audience.py)

《悟空和朋友们》按儿童年龄段提供 37 本绘本。Pepper&Carrot 的作者在项目行为准则中写明创作主要面向年轻读者。因此两项均退出默认漫画源，含所有译本。前文保留当时的测试记录，当前漫画来源以本文“漫画”表为准。[绘本书架](https://phg1024.github.io/wukong-and-friends/zh/) · [项目受众说明](https://www.peppercarrot.com/xx/documentation/409_Code_of_Conduct.html)

青空文库随包索引从 6,254 张作品卡调整为 5,014 张。1,239 张有儿童 K 分类，另有 1 张虽标一般日本小说 913，作品卡记载初刊为《幼稚園と家庭　毎日のお話》。索引生成时按整张作品卡合并分类和初刊依据，适用于同书多位作者的记录。[《赤い蝋燭》作品卡](https://www.aozora.gr.jp/cards/000121/card627.html)保留 65 张译者已知的作品卡。保留下来的 1,741 张卡缺少初刊资料，按已知分类处理，不从书名推断读者年龄。检索、按读音浏览和按更新时间浏览共用同一份索引。中文维基文库新增《三侠五义》、李百川《绿野仙踪》与《好逑传》，目前为 24 个古典小说版本。[青空索引生成器](../../tools/build_aozora_catalog.py) · [中文新增版本及验收](wikisource-catalog-verification.md)

升级后重新检索会使用当前书目。旧订阅按来源、官方作品卡和已核对的取书地址作判断，其他来源的同名书仍可显示。新订阅在截取前 20 条结果前排除这些版本，部分来源超时时也会检查沿用的旧结果。Android 隔离应用实测从旧搜索全选两个版本，收到排除提示时分组仍为空，返回取消选中已排除版本后成功加入另一部作品。测试使用书目元数据。[订阅快照回归](../../tests/test_discovery_feed.py) · [批量收藏回归](../../tests/test_batch_shelves.py) · [Android 操作](../../android/app/src/androidTest/java/com/webnovel/mobile/SearchBatchShelfEngineUiTest.kt)

在隔离 Android 应用中放入两个退出来源的旧格式本地章节。新版目录对二者均只列出已有章节，通过应用自身图片接口取回的文件与原文件逐字节相同，两份样图均能以预期尺寸解码。[设备回归](../../android/app/src/androidTest/java/com/webnovel/mobile/ArchivedMangaDeviceTest.kt) · [书库、收藏及历史入口回归](../../tests/test_retired_manga_sources.py)

包子漫画《漫客·星期天》按出版资料面向 6–10 岁。在线入口按包子来源和具体作品标识排除该刊。旧目录能读已下载的页，补下载不会重新创建任务。其他来源恰好使用相同标识的作品仍可进入。该站本轮在线搜索返回 403；版本定位来自出版资料，搜索、离线和下载任务回归使用隔离夹具。[出版方资料](https://qccdata.qichacha.com/ReportData/PDF/66d93271d067a1ad06c5eb3ada7bbb60.pdf) · [作品级回归](../../tests/test_baozi_excluded_work.py)

Android 的在线书目验收固定选取塞万提斯《Rinconete y Cortadillo》。实际滚动热门页并翻到第 2 页时书库条目保持一致。随后按书名、作者和官方 EPUB 地址检索选定版本，导入后核对正文开篇及后文。此用例在 API 36 隔离应用通过。[作品页](https://www.textos.info/miguel-de-cervantes-saavedra/rinconete-y-cortadillo) · [设备用例](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

四个内置 OPDS 公共目录按可核实的受众字段、出版分类、专属栏目和版本标识筛选。古登堡计划的儿童图画书架与儿童教学书架、textos.info 的儿童故事标签、Wolne Lektury 出版方标注为小学一至三年级的诗集、Unglue.it 的儿童图画书分类都在复核范围内。打开旧页面中已确认版本的官方取书链接也会检查，返回原因后才能继续选择其他作品。带有研究或评论分类的学术书、综合儿童与青少年的书架和私人 OPDS 都有保留用例。上游缺少明确资料时，普通标题或“适合所有人”不足以认定作品专为低龄读者创作。[儿童图画书架](https://www.gutenberg.org/ebooks/bookshelf/22) · [textos.info 出版分类](https://www.textos.info/cesar-vallejo/paco-yunque) · [波兰站年级说明](https://wolnelektury.pl/katalog/lektura/tuwim-lokomotywa-i-inne-wiersze-dla-dzieci/) · [按目录与版本回归](../../tests/test_opds_preset_audience.py)

2026-11-30 对账记录中，古登堡的 17 个书架共 30 页，确认 1,456 个版本；另保留 24 个研究或混合版本、256 个缺乏佐证的版本。textos.info 三个分类去重后为 434 个版本。Wolne Lektury 确认 2 部小学读物，Unglue.it 的儿童图画书分类核对到 61 个作品标识。上游新增或改版后可用工具重新抓取元数据，对照当前标识，再审核差异。已有证据缓存可以离线复验。[版本快照](../../engine/opds_audience_data.py) · [对账工具](../../tools/check_opds_audience_snapshot.py)

旧书目还可能保留最终下载地址。2026-11-30 用 HTTP HEAD 核对了 Unglue.it 的 61 个已排除取书入口，连同同版发布页中的其他格式，共定位 64 个文件的 128 个 GitHub Release 和 CDN 地址。表内仅保存版本、文件名和稳定路径。古登堡 TXT 镜像则同时核对目录中逐位展开的书号和文件名。两个来源均按已确认版本处理，来自相同平台的其他书仍可选取。[官方别名及续核方法](../../engine/opds_acquisition_aliases.py) · [旧目录与跳转回归](../../tests/test_opds_preset_audience.py)

API 36 隔离模拟器关闭 Wi-Fi 与移动数据，通过应用的取书入口重试五个旧 EPUB/TXT 地址，均在读取正文前收到版本已排除的提示，操作前后的书库键集合一致。测试未导入这些作品。[Android 取书回归](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

内置公共目录有时会在整页作品上使用相同的受众标签。已核实的低龄版本现在同时按作品标识和完整取书地址核对，即使目录标作“一般读者”，也会从结果中移除。用同名评论版本对照，Atom 与 JSON 两种格式均能保留独立的评论条目。测试只使用目录元数据。[公共目录受众回归](../../tests/test_opds_preset_audience.py)

在内置公共书目中，即使整页作品统一标为“一般读者”，仍按该版本的具体年龄范围和出版社分类筛选。用 Atom 和 JSON 两种元数据回放，3 至 6 岁版和儿童出版分类版均被过滤，普通版、9 至 18 岁跨年龄版和明确标注研究者受众的版本可见。仅构造书目字段；另用标有教师受众的教学研究样本核对两种格式。[作品适读年龄字段](https://schema.org/typicalAgeRange) · [受众字段优先级回归](../../tests/test_opds_preset_audience.py)

旧书库中的已知下架版本从「相似作品」推荐中排除。小说按来源与作品地址、漫画按来源与作品标识核对。用同作者、同名的私人版本做对照，私人版本仍会进入推荐，旧书详情和书库文件可以正常访问。此变更只影响推荐候选。[本地书库对照](../../tests/test_related_works.py)

同一适读年龄也可能对应学校用书的不同版本。公共书目只给出受众类型名称或笼统的“学习者”时，继续核对实际年龄；出版者明确列出教师或研究者时，保留该版本。Atom 与 JSON 均核对受众名称和教育角色两项。用六个合成版本比较两种格式，并在断网 APK 中复核 6–9 岁分龄版、教师版和五个已退出目录的旧链接。验收只读取元数据。[受众与教育角色定义](https://schema.org/EducationalAudience) · [跨格式用例](../../tests/test_opds_preset_audience.py) · [Android 目录用例](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

2026-12-01 复核了两个此前会漏收的情况。适读年龄填写 `unknown` 或把上下限写反时，继续检查出版分类。明确标为儿童小说或儿童非虚构的版本退出书目。带空格与短横线的年龄区间也纳入判断。面向教师的手册、儿童文学批评、跨年龄版都有独立对照。另一处来自 Wolne Lektury 的电子墨水站，同一低龄版在该域名有独立的作品页和 EPUB 地址，也需要按版本核对。复核所用材料为出版方书目页及自制字段。[适读年龄与教师教案示例](https://schema.org/typicalAgeRange) · [出版方电子墨水书目页](https://eink.wolnelektury.pl/katalog/lektura/tuwim-zosia-samosia-i-inne-wiersze/) · [书目回归用例](../../tests/test_opds_preset_audience.py)

公共书目也可以把适读年龄写在受众对象中。Atom 和 JSON 现按每个读者群各自的建议年龄上下限筛选版本。只给出上限 9 岁的版本会退出默认结果；明确面向教师的手册和同时面向成年人的版本仍可发现。用八个自制版本的书目字段复验，覆盖缺少上限、范围写反和小数年龄，未取书或下载正文。[建议最低年龄](https://schema.org/suggestedMinAge) · [建议最高年龄](https://schema.org/suggestedMaxAge) · [目录回归](../../tests/test_opds_preset_audience.py) · [Android 目录回归](../../android/app/src/androidTest/java/com/webnovel/mobile/PublicCatalogTest.kt)

公共 OPDS 目录还支持出版方使用完整 Schema.org 字段名和 JSON-LD 数组填写适读年龄、读者类型及教育角色。用同一份合成书目比较两个标准命名空间，均排除了三个明确的低龄版本，同时保留教师版、跨年龄版、开放年龄版和普通调查资料。验收只使用书目字段。[书目回归](../../tests/test_syndication_audience.py) · [适读年龄](https://schema.org/typicalAgeRange) · [JSON-LD 展开形式](https://www.w3.org/TR/json-ld11/#expanded-document-form)


## 2026 年 12 月 11 日补验

本轮基于 4.0.0 开发分支，桌面使用两个临时目录，只读来源配置；手机使用 iQOO V2304A 上的独立 .inboxqa 包。日常 3.0.0 书库未参与测试。

- 桌面以《官場現形記》和《吾輩は猫である》分别检查中文维基文库、青空文库。内置书目搜索返回结果，目录请求均在出站校验阶段被拒绝，因为系统 DNS 返回了 198.18.*.* 非公网地址。另在隔离进程中指定电脑现有系统代理，结果仍在同一阶段被拒绝。本轮没有取得两源的桌面正文。
- 手机的青空文库样章检查实际完成搜索、目录和正文三个阶段，保存的结果为 9,891 字，并包含《走れメロス》的首句。随后读取《吾輩は猫である》目录时，客户端收到 45 秒超时。后续联网仪器测试出现无回执等待，冷启动单项复验仍未取得完整结果，已终止测试并移除独立包。尚不能确定是测试运行、手机运行时还是来源请求造成后续等待。
- 本轮未获得 xkcd 下载完成及真实图像解码回执。11 月 30 日的既有记录保留原日期，不能据此认定当前真机已通过。

后续联网用例会通过仪器输出记录启动引擎、完成正文核对等阶段，并在异常路径关闭其引擎连接，便于区分未开始请求和来源请求失败。待获得当前环境的完整结果后，再更新逐源通过状态。
