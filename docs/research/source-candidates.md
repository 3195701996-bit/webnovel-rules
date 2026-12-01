# 外部书源候选

2026-11-30 核对发布方的索引、源文件或构建文件。列名方便定位代码和安排兼容性验证。相同站点可能有多种配置，同一模块也可能覆盖多个站点。文中的对应关系限于名称、域名和仓库注册表，尚未接入的候选均需单独实测。

内置书源、推荐和演示书目面向一般读者。选源时先查出版方的读者年龄、年级或书目分类，排除专为低龄读者制作的来源。混合书库按版本核对，连同推荐里的单篇和旧目录的下载入口一起检查。核查这类条目只需使用书目资料，阅读和导入测试可选用其他作品。[已核查的来源与版本](source-stage-results.md#内置书目受众调整)

## Venera 漫画及家庭来源

| 名称 | 版本 | 本项目对应情况 | 上游文件 |
|---|---|---|---|
| 拷贝漫画 | 1.4.3 | 已有 copymanga | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/copy_manga.js) |
| 拷贝漫画(多账号) | 1.4.1 | 已有同站；多账号是独立能力 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/copy_manga_multi_accounts.js) |
| Komiic | 1.0.3 | 有 Komiic 源文件，尚未注册 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/komiic.js) |
| 包子漫画 | 1.1.6 | 已有 baozi | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/baozi.js) |
| Picacg | 1.0.6 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/picacg.js) |
| nhentai | 1.1.0 | 已有 nhentai | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/nhentai.js) |
| 紳士漫畫 | 1.0.6 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/wnacg.js) |
| ehentai | 1.1.8 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/ehentai.js) |
| 禁漫天堂 | 1.4.0 | 已有 jm | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/jm.js) |
| MangaDex | 1.2.0 | 已有 mangadex | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/manga_dex.js) |
| 爱看漫 | 1.0.6 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/ikmmh.js) |
| 少年ジャンプ＋ | 1.1.1 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/shonen_jump_plus.js) |
| hitomi.la | 1.1.2 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/hitomi.js) |
| comick | 1.2.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/comick.js) |
| 优酷漫画 | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/ykmh.js) |
| 再漫画 | 1.0.2 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/zaimanhua.js) |
| 漫画柜 | 1.2.1 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/manhuagui.js) |
| 漫蛙吧 | 1.0.2 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/manwaba.js) |
| Lanraragi | 1.1.0 | 家庭服务器 · 候选 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/lanraragi.js) |
| Komga | 1.0.0 | 双端已接入并验证 [Komga 1.30.2](../4.0.0-development.md#连接-komga-家庭漫画书库) | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/komga.js) |
| カドコミ | 1.0.1 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/comic_walker.js) |
| 漫画1234 | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/mh1234.js) |
| CCC追漫台 | 1.0.1 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/ccc.js) |
| GoDa漫画 | 1.2.1 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/goda.js) |
| 18漫画 | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/mh18.js) |
| 漫小肆 | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/mxs.js) |
| 漫画人 | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/manhuaren.js) |
| H-Comic | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/hcomic.js) |
| jcomic.net | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/jcomic.js) |
| 热辣漫画 | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/hot_manga.js) |
| Kavita | 1.0.0 | 家庭服务器 · 086 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/kavita.js) |
| 嗨皮漫画 | 1.0.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/happy.js) |
| MYCOMIC | 1.1.0 | 待核对来源、运行时及可读范围 | [配置](https://github.com/venera-app/venera-configs/blob/a04e05591f7832f7166d6660546613c114d6738a/mycomic.js) |

## XIU2 小说来源

对 URL 主机名做精确比较，统一大小写、忽略 www 前缀。同名但域名不同的配置另行核验。依赖列运行本项目现有的静态判定函数；未检出 JS 仍需完整解析验证。[上游合集](https://github.com/XIU2/Yuedu/blob/426b24f59aa763ee0f2d9cc094612d2ef42c8293/shuyuan)

| 名称 | 上游主机 | 本库同主机 | 静态检查 |
|---|---|---|---|
| 起点中文 | `qidian.com` | 未匹配 | 含脚本依赖 |
| 番茄小说2 | `fqapi.komr.cn` | 未匹配 | 含脚本依赖 |
| 酷我小说 | `appi.kuwo.cn` | 未匹配 | 含脚本依赖 |
| 69书吧.com | `69shuba.com` | 未匹配 | 含脚本依赖 |
| 69书吧 | `69shuba.cx` | 未匹配 | 含脚本依赖 |
| 速读谷 | `sudugu.co` | 未匹配 | 含脚本依赖 |
| 得奇小说网 | `deqixs.com` | 未匹配 | 未检出脚本依赖 |
| 快书网 | `kuaishu5.com` | 未匹配 | 未检出脚本依赖 |
| 天天看小说 | `cn.ttkan.co` | 未匹配 | 未检出脚本依赖 |
| 独步小说网 | `dbxsd.com` | 未匹配 | 含脚本依赖 |
| 手机小说 | `shoujix.com` | 未匹配 | 未检出脚本依赖 |
| 铅笔小说 | `23qb.com` | 未匹配 | 含脚本依赖 |
| 来看文学 | `m.laikan9.com` | 未匹配 | 含脚本依赖 |
| 大文学无错小说网 | `wcxsw.org` | 未匹配 | 含脚本依赖 |
| 和图书 | `hetushu.com` | 未匹配 | 含脚本依赖 |
| 思路客 | `siluke.com` | 未匹配 | 含脚本依赖 |
| 顶点小说 ddxs | `ddxs.com` | 未匹配 | 含脚本依赖 |
| 艾途小说 | `m.aitbooks.com` | 未匹配 | 含脚本依赖 |
| 阅友小说 | `m.suixkan.com` | 未匹配 | 含脚本依赖 |
| 就爱文学 | `92xs.info` | 未匹配 | 未检出脚本依赖 |
| 八一中文 | `81zw2.com` | 未匹配 | 含脚本依赖 |
| 武林中文网 | `50zw.so` | 未匹配 | 含脚本依赖 |

## LNReader 中文目录

| 插件源文件 | 作者标记 |
|---|---|
| [69shu.ts](https://github.com/LNReader/lnreader-plugins/blob/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins/chinese/69shu.ts) | 待实测 |
| [Quanben.ts](https://github.com/LNReader/lnreader-plugins/blob/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins/chinese/Quanben.ts) | 待实测 |
| [ixdzs8.ts](https://github.com/LNReader/lnreader-plugins/blob/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins/chinese/ixdzs8.ts) | 待实测 |
| [lewenn.ts](https://github.com/LNReader/lnreader-plugins/blob/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins/chinese/lewenn.ts) | 待实测 |
| [linovel.ts](https://github.com/LNReader/lnreader-plugins/blob/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins/chinese/linovel.ts) | 待实测 |
| [linovelib.ts](https://github.com/LNReader/lnreader-plugins/blob/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins/chinese/linovelib.ts) | 待实测 |
| [linovelib_tw.ts](https://github.com/LNReader/lnreader-plugins/blob/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins/chinese/linovelib_tw.ts) | 待实测 |
| [novel543.ts](https://github.com/LNReader/lnreader-plugins/blob/9be1056ce95d86eb67726e4ed9cdaf34425afee1/plugins/chinese/novel543.ts) | 待实测 |

## Keiyoushi 中文分类

按上游模块名列出 83 个构建入口，点击可核对实现与模块元数据。此表未启动第三方扩展。

| 模块 | 上游构建文件 |
|---|---|
| acgn | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/acgn/build.gradle.kts) |
| bakamh | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/bakamh/build.gradle.kts) |
| baozimanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/baozimanhua/build.gradle.kts) |
| baozimhorg | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/baozimhorg/build.gradle.kts) |
| bh3 | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/bh3/build.gradle.kts) |
| bikamanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/bikamanhua/build.gradle.kts) |
| bilibilimanga | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/bilibilimanga/build.gradle.kts) |
| bilimanga | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/bilimanga/build.gradle.kts) |
| bookwalkertw | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/bookwalkertw/build.gradle.kts) |
| boylove | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/boylove/build.gradle.kts) |
| budingmanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/budingmanhua/build.gradle.kts) |
| cartoon18 | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/cartoon18/build.gradle.kts) |
| cmanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/cmanhua/build.gradle.kts) |
| comicabc | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/comicabc/build.gradle.kts) |
| creativecomic | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/creativecomic/build.gradle.kts) |
| dm5 | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/dm5/build.gradle.kts) |
| dogemanga | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/dogemanga/build.gradle.kts) |
| dongmanmanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/dongmanmanhua/build.gradle.kts) |
| dumanwu | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/dumanwu/build.gradle.kts) |
| eighteenmanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/eighteenmanhua/build.gradle.kts) |
| favcomic | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/favcomic/build.gradle.kts) |
| guazimanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/guazimanhua/build.gradle.kts) |
| hanabimanga | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/hanabimanga/build.gradle.kts) |
| hanime1 | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/hanime1/build.gradle.kts) |
| hanman18 | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/hanman18/build.gradle.kts) |
| hcomic | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/hcomic/build.gradle.kts) |
| hentaiclub | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/hentaiclub/build.gradle.kts) |
| hikarinagi | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/hikarinagi/build.gradle.kts) |
| ikanmh | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/ikanmh/build.gradle.kts) |
| ikmmh | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/ikmmh/build.gradle.kts) |
| iqiyi | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/iqiyi/build.gradle.kts) |
| jcomic | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/jcomic/build.gradle.kts) |
| jinmantiantang | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/jinmantiantang/build.gradle.kts) |
| jisumanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/jisumanhua/build.gradle.kts) |
| jiuermanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/jiuermanhua/build.gradle.kts) |
| jiulingmanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/jiulingmanhua/build.gradle.kts) |
| kanman | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/kanman/build.gradle.kts) |
| kaobeimanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/kaobeimanhua/build.gradle.kts) |
| komiic | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/komiic/build.gradle.kts) |
| kuaikanmanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/kuaikanmanhua/build.gradle.kts) |
| longjinman | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/longjinman/build.gradle.kts) |
| manben | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manben/build.gradle.kts) |
| mangabz | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/mangabz/build.gradle.kts) |
| mangaxiaosi | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/mangaxiaosi/build.gradle.kts) |
| manhuadui | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manhuadui/build.gradle.kts) |
| manhuagui | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manhuagui/build.gradle.kts) |
| manhuamanga | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manhuamanga/build.gradle.kts) |
| manhuaren | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manhuaren/build.gradle.kts) |
| manhuashe | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manhuashe/build.gradle.kts) |
| manhuawu | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manhuawu/build.gradle.kts) |
| manwa | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manwa/build.gradle.kts) |
| manwamanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manwamanhua/build.gradle.kts) |
| manwame | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/manwame/build.gradle.kts) |
| mh1234 | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/mh1234/build.gradle.kts) |
| mh160 | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/mh160/build.gradle.kts) |
| miaoqu | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/miaoqu/build.gradle.kts) |
| mikagogo | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/mikagogo/build.gradle.kts) |
| mycomic | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/mycomic/build.gradle.kts) |
| nnhanman | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/nnhanman/build.gradle.kts) |
| noyacg | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/noyacg/build.gradle.kts) |
| picacomic | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/picacomic/build.gradle.kts) |
| qimanwu | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/qimanwu/build.gradle.kts) |
| rehanman | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/rehanman/build.gradle.kts) |
| relamanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/relamanhua/build.gradle.kts) |
| roumanwu | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/roumanwu/build.gradle.kts) |
| rumanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/rumanhua/build.gradle.kts) |
| rumanhuaunoriginal | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/rumanhuaunoriginal/build.gradle.kts) |
| sixmh | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/sixmh/build.gradle.kts) |
| tencentcomics | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/tencentcomics/build.gradle.kts) |
| terrahistoricus | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/terrahistoricus/build.gradle.kts) |
| tibiucomics | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/tibiucomics/build.gradle.kts) |
| tongli | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/tongli/build.gradle.kts) |
| toptoon | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/toptoon/build.gradle.kts) |
| utifa | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/utifa/build.gradle.kts) |
| vomic | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/vomic/build.gradle.kts) |
| wnacg | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/wnacg/build.gradle.kts) |
| woaimanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/woaimanhua/build.gradle.kts) |
| xipimanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/xipimanhua/build.gradle.kts) |
| xsnvshen | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/xsnvshen/build.gradle.kts) |
| yiqiqimanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/yiqiqimanhua/build.gradle.kts) |
| zaimanhua | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/zaimanhua/build.gradle.kts) |
| zazhimi | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/zazhimi/build.gradle.kts) |
| zerobyw | [模块](https://github.com/keiyoushi/extensions-source/blob/0793b1b5a0c2946436bb65db2dba3b1cc546a85a/src/zh/zerobyw/build.gradle.kts) |

## 作者和数字图书馆直供的来源

中文规则另补查「书香之家」的 34 项。28 项运行取样，6 项声明需要脚本，当前未列入可用正文来源。[逐条实测](source-stage-results.md#书香之家-34-项规则)

| 来源 | 可用数据和验证 | 本项目状态 |
|---|---|---|
| Pepper&Carrot | 官方将作品定位为全年龄可读、创作重点偏向年轻读者。 | 已退出内置来源和扩源候选，所有译本采用相同处理。[项目受众说明](https://www.peppercarrot.com/xx/documentation/409_Code_of_Conduct.html) |
| 青空文庫 | 从官方作品卡区分一般日本小说与儿童文学，并保留版本和译者。 | 收录一般小说，过滤儿童分类。可检索或按读音、发布日期浏览，进入作品后获取官方正文。[书目入口](https://www.aozora.gr.jp/index_pages/person_all.html) · [作品文件说明](https://www.aozora.gr.jp/guide/nyuumon.html) |
| 悟空和朋友们 | 作者按儿童年龄段组织 37 部绘本。 | 已退出内置来源和扩源候选。[作者书架](https://phg1024.github.io/wukong-and-friends/zh/) |
| Wolne Lektury | 波兰数字图书馆有公开 OPDS 和按书名检索的 OpenSearch。 | 双端书目已接入，Android 验证 EPUB 导入与正文。[官方书目](https://wolnelektury.pl/opds/) |
| Unglue.it | 官方书目提供可获取的 EPUB。 | 双端书目已接入，Android 验证《Lagos_2060》的本地正文。[服务说明](https://unglue.it/api/help) |
| CQD 的 xkcd 中文翻译 | 中文站目录按原作编号识别到 697 项。第 353 幅译图可解码，1036 × 1176 像素。 | 已作为独立繁中源接入，按原作编号对应并显示作者与译者。692 篇进入静态阅读目录，模拟器已完整下载并解码第 353 篇。[验收](source-stage-results.md#xkcd-繁中译本)[翻译项目](https://github.com/CQD/xkcd.tw) · [中文站](https://xkcd.tw/) |

古登堡已有在线书目入口。用两部中文小说复查该入口，OPDS 按书名检索分别返回《吶喊》（27166）和《海上花列傳》（26872），语种为 zh，每部均有独立的 EPUB3 获取链接。先前下载遇到 TLS 连接提前关闭。12 月 1 日再次取到两条官方 OPDS 元数据；当前宿主 DNS 将文件域名解析到保留地址，独立访问目录给出的两个 EPUB 链接均收到 HTTP 503。两部作品的中文正文导入仍待可用网络复验。它们归入现有古登堡目录。[鲁迅作品目录](https://www.gutenberg.org/ebooks/author/26193) · [《海上花列傳》出版记录](https://www.gutenberg.org/ebooks/26872)

12 月 1 日补查了 Gallica 扫描册与小説家になろう书目。在本次环境中，两次来源接口请求均返回 403；标准 IIIF 样例的页序及单页图像已单独核对。两者保留为研究候选。[接口、实际结果与样本](reader-workflows-round-7.md#两个来源样本)
