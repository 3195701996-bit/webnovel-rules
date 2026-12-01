# 第七轮 GitHub 逐仓检索快照

2026 年 12 月 1 日。18 组查询返回 172 次命中，取到 171 个不同的仓库 ID。与前六轮 1,587 个候选按数字 ID 合并，重合 55 个，增加 116 个，索引累计 **1,703 个**。检索结果有 2 个已归档仓库。外部手册以及按名称补查的参考项目用于论证读者任务，不叠加到本次查询并集。[本轮功能研究](reader-workflows-round-7.md) · [原候选索引](github-reader-index.md)

通过 GitHub REST 仓库检索接口，按 stars 降序、每页 100 条，读取至每个查询的末页，并核对总数及 incomplete_results。记录星数下限使检索可复做；仓库改名沿用数字 ID。169 项定位到固定提交的根 README，其中 169 项读取到内容（每项最多 512 KiB）。逐仓行提供可复查的来源；词表命中只用于定位，功能结论与验收依据见研究正文。两项根目录无 README。中文查询的资源合集与韩文阅读字体也保留在此；开源仓库数、产品数与验收项采用各自口径。

| 编号 | 当日查询 | 完整取回 |
|---|---|---:|
| R01 | `topic:fanfiction-downloader stars:>=5 fork:false` | 0 |
| R02 | `topic:comic-management stars:>=5 fork:false` | 3 |
| R03 | `topic:calibre-plugin stars:>=20 fork:false` | 24 |
| R04 | `topic:read-it-later stars:>=100 fork:false` | 12 |
| R05 | `topic:audiobook-player stars:>=30 fork:false` | 24 |
| R06 | `topic:reading-tracker stars:>=20 fork:false` | 9 |
| R07 | `topic:comicbook stars:>=50 fork:false` | 7 |
| R08 | `topic:parallel-text stars:>=5 fork:false` | 3 |
| R09 | `小説 ダウンロード in:description stars:>=3 fork:false` | 3 |
| R10 | `小说下载器 in:name,description stars:>=50 fork:false` | 37 |
| R11 | `topic:feed-reader topic:self-hosted stars:>=80 fork:false` | 5 |
| R12 | `topic:book-scanner stars:>=10 fork:false` | 1 |
| R13 | `전자책 리더 in:description stars:>=1 fork:false` | 2 |
| R14 | `fanfic downloader in:name,description stars:>=20 fork:false` | 0 |
| R15 | `topic:iiif topic:viewer stars:>=10 fork:false` | 5 |
| R16 | `topic:read-along stars:>=5 fork:false` | 6 |
| R17 | `narou downloader in:name,description stars:>=1 fork:false` | 8 |
| R18 | `topic:opml stars:>=50 fork:false` | 23 |

## 逐仓证据

「措辞命中」链接定位到 README 的原行，单个词可能出现在依赖说明或对其他应用的描述中。空缺、未取到或没有产品行为依据的项目均未用于推断缺失功能。

| 仓库及固定快照 | GitHub ID | 此前索引 | 查询 | 初筛线索 |
|---|---:|---|---|---|
| [404-novel-project/novel-downloader](https://github.com/404-novel-project/novel-downloader/blob/615089cbe854ecff86bee11f52bfb0ff23ef1c66/README.md#L475) | 355598049 | 新增 | R10 | 章节下载（措辞命中） |
| [Acumane/lectern](https://github.com/Acumane/lectern/blob/47b31c9abfa834dc9b74687cf93c9dfbfbb4fc41/README.md) | 649914507 | 新增 | R16 | 已取说明 |
| [ad-si/awesome-scanning](https://github.com/ad-si/awesome-scanning/blob/b455ba9b825ecbfa6409e4e524d19734700cca34/readme.md) | 59402818 | 新增 | R12 | 组件或邻近领域 |
| [Aerdelan/MirrorNovel](https://github.com/Aerdelan/MirrorNovel/blob/ea0ae7d6943fcae0e39f0dba640fd744b745d38b/README.md#L208) | 1248323006 | 新增 | R10 | 导出（措辞命中） |
| [agrmohit/omnivore-epub](https://github.com/agrmohit/omnivore-epub/blob/1c60b701edcd7a30fbc51619a3b3f6315a9f84a6/README.md) | 689273775 | 新增 | R04 | 已取说明 |
| [allaboutduncan/clu-comics](https://github.com/allaboutduncan/clu-comics/blob/9e98ca9b9a76b892c6c2906f132cfb0977c112f5/README.md#L184) | 910532129 | 已有 | R02 | 元数据（措辞命中） |
| [amrbody71-commits/spring-bloom](https://github.com/amrbody71-commits/spring-bloom/blob/fc00a30b8f76aef83eb3b500951af264ebfa0453/README.md) | 1373119852 | 新增 | R16 | 非产品样本 |
| [an1nf/cal-annas](https://github.com/an1nf/cal-annas/blob/79b48191b392ff01012b926603fa47d0333de12c/README.md) | 1148046660 | 新增 | R03 | 已取说明 |
| [Anyway-Design/Leon-Gao-RSS](https://github.com/Anyway-Design/Leon-Gao-RSS/blob/4e0b13be92736485e9e6a9b4ace6b97b8d2d477a/readme.md) | 84274597 | 新增 | R18 | 组件或邻近领域 |
| [arch3rPro/SecurityRSS](https://github.com/arch3rPro/SecurityRSS/blob/9e508aec8f0bacff0aba655167de34a7964e473e/Readme.md) | 588484498 | 新增 | R18 | 组件或邻近领域 |
| [asciimoo/omnom](https://github.com/asciimoo/omnom/blob/01c45510ab06c51bc952901514735b457a492f10/README.md#L10) | 359514956 | 新增 | R11 | 书签（措辞命中） |
| [avinashvarna/audio_alignment](https://github.com/avinashvarna/audio_alignment/blob/959c8a70d5d80ff68480b3c79d4c7ad68c6659ea/README.md) | 345396671 | 新增 | R16 | 组件或邻近领域 |
| [baroxyton/parallel-translation-generator](https://github.com/baroxyton/parallel-translation-generator/blob/7a4ae1fc0137f3e29cf78c6d29a18db610b78a8a/README.md) | 625560592 | 新增 | R08 | 已取说明 |
| [blue-idea/linkit](https://github.com/blue-idea/linkit/blob/9b9589169962da752aae1d25384dd0153530e977/README.md#L155) | 1318914813 | 新增 | R04 | 续读（措辞命中） |
| [bookfere/Ebook-Translator-Calibre-Plugin](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/blob/250967fc4fcabe8b762f5b7b9f0a2302d3a3e87c/README.md) | 619059435 | 新增 | R03 | 已取说明 |
| [bookorbit/bookorbit](https://github.com/bookorbit/bookorbit/blob/dc73b86a845de0ae843dd986061aabffc921f0d8/README.md#L120) | 1233418417 | 已有 | R05 | 书签（措辞命中） |
| [boxcreate/boxlore](https://github.com/boxcreate/boxlore/blob/e07ca5ffc8f41a7c5ed527290083223d0d9b47a0/README.md#L133) | 1138058683 | 新增 | R18 | 订阅迁移（措辞命中） |
| [Casvt/Kapowarr](https://github.com/Casvt/Kapowarr/blob/c191dda6617929c81292483a8cc07f631111dae2/README.md) | 521043428 | 新增 | R07 | 已取说明 |
| [Chevron7Locked/kima-hub](https://github.com/Chevron7Locked/kima-hub/blob/b927e307e451c208d03a9509595af57ba399f28e/README.md) | 1106802552 | 已有 | R05 | 已取说明 |
| [cirosantilli/china-dictatorship](https://github.com/cirosantilli/china-dictatorship/blob/dc9884711356ebfe3da729c516dd7e2e555b4419/README.adoc) | 33331247 | 已有 | R10 | 非产品样本 |
| [cirosantilli/china-dictatroship-7](https://github.com/cirosantilli/china-dictatroship-7/blob/dc9884711356ebfe3da729c516dd7e2e555b4419/README.adoc) | 397523094 | 已有 | R10 | 非产品样本 |
| [cirosantilli/cirosantilli](https://github.com/cirosantilli/cirosantilli/blob/50739dade7f2bccbec4888463e6ccbf437b514d0/README.adoc) | 279828064 | 已有 | R10 | 非产品样本 |
| [cirosantilli/x86-bare-metal-examples](https://github.com/cirosantilli/x86-bare-metal-examples/blob/528ab2becc4992218ca0b7e297f3e1f1674268de/README.adoc) | 42005280 | 已有 | R10 | 非产品样本 |
| [codebude/librislog](https://github.com/codebude/librislog/blob/9400af195fb0e3549ff53c8382a4a8cf3cf47f43/README.md#L81) | 1234479317 | 新增 | R06 | 续读（措辞命中） |
| [d-flood/triiiceratops](https://github.com/d-flood/triiiceratops/blob/9a027553c9d99930d9e4da74c1d32e768b7396c1/README.md#L113) | 1110665010 | 新增 | R15 | 批注（措辞命中） |
| [Daniel-KM/Omeka-plugin-UniversalViewer](https://github.com/Daniel-KM/Omeka-plugin-UniversalViewer/blob/5f0e5b4156f9a933d1d3daf63054f736a6b21e3c/README.md) | 43547508 | 新增 | R15 | 组件或邻近领域 |
| [dddinmx/MangaDock](https://github.com/dddinmx/MangaDock/blob/4bb89f82bafa030b29396b6aec6737fa684eeb08/README.md#L127) | 941498952 | 已有 | R10 | 续读（措辞命中） |
| [denho/faved](https://github.com/denho/faved/blob/c21fd89270c8471c4cc02e8c2efb022663bc7d8e/README.md#L5) | 995300772 | 新增 | R04 | 书签（措辞命中） |
| [DieselTech/Comic-Management-Scripts](https://github.com/DieselTech/Comic-Management-Scripts/blob/281a65f1a0dbedc228ba596fa83b2fdc0ec0afb8/README.md) | 634029877 | 新增 | R02 | 已取说明 |
| [Dlmily/Tomato-Novel-Downloader-Lite](https://github.com/Dlmily/Tomato-Novel-Downloader-Lite/blob/5ec083ce5678f585a82028182bc16ce3f852e11d/README.md) | 943861132 | 新增 | R10 | 已取说明 |
| [dobrosketchkun/bionic-reading-epub-converter](https://github.com/dobrosketchkun/bionic-reading-epub-converter/blob/0898e264617a4b20ffef0b82561ba3140b2bfe8e/README.md) | 497289317 | 新增 | R03 | 已取说明 |
| [DoiiarX/NLCISBNPlugin](https://github.com/DoiiarX/NLCISBNPlugin/blob/9674bef529d1afb2afbddacef0c54fafb8e460b7/README.md#L32) | 731499402 | 新增 | R03 | 元数据（措辞命中） |
| [donkevlar/Bookshelf-Traveller](https://github.com/donkevlar/Bookshelf-Traveller/blob/64e0da424edb2e45528903e4a9775fa1a6fb5670/README.md#L258) | 749940766 | 已有 | R05 | 同步（措辞命中） |
| [dqsq2e2/ting-reader](https://github.com/dqsq2e2/ting-reader/blob/8de663f854a76f5fc9dea3d074e205bb29f03ca3/README.md#L3) | 1148114502 | 已有 | R05 | 续读（措辞命中） |
| [Dr-Blank/Vaani](https://github.com/Dr-Blank/Vaani/blob/fc28771472490fb4f9e2319897d8c96ebe017457/README.md) | 797655935 | 已有 | R05 | 已取说明 |
| [drdilips1/Audiohub](https://github.com/drdilips1/Audiohub/blob/2b40e3950d7c4410484687ee93ec88174605b60c/README.md#L45) | 1392510896 | 已有 | R05 | 订阅迁移（措辞命中） |
| [Dujltqzv/Some-Many-Books](https://github.com/Dujltqzv/Some-Many-Books/blob/511c22bacb5a08d446456eeac07a4e25997c2720/README.md) | 403254193 | 已有 | R10 | 非产品样本 |
| [fallaciousreasoning/CalibreLibgenStore](https://github.com/fallaciousreasoning/CalibreLibgenStore/blob/36f9abb406a6ed8dc66ec65f803a262266626bd4/README.md) | 91144516 | 新增 | R03 | 已取说明 |
| [fighting41love/funNLP](https://github.com/fighting41love/funNLP/blob/29f4ac896f11058e87e10968569f999c69679b6f/README.md) | 145553672 | 已有 | R10 | 非产品样本 |
| [flackbash/AudioAnchor](https://github.com/flackbash/AudioAnchor/blob/06e9bc83bdf4b68a99b1d8d298d06f7b5147216e/README.md#L22) | 172927874 | 已有 | R05 | 书签（措辞命中） |
| [Fripix/Frirss](https://github.com/Fripix/Frirss/blob/4e56f327d931ff1b15bffbe3f4013a46da8f990b/README.md#L90) | 1244427120 | 新增 | R11 | 离线（措辞命中） |
| [fuxiaoai/tidings-rss](https://github.com/fuxiaoai/tidings-rss/blob/f749ce999dcde583dfb2b7972e1d17b853648e9e/README.md) | 1314446438 | 新增 | R18 | 组件或邻近领域 |
| [GabrieleTrovato01/KoreShelf](https://github.com/GabrieleTrovato01/KoreShelf/blob/889b4055c3d613a108fe1989c33dc82564e21d07/README.md#L163) | 1224523920 | 已有 | R06 | 续读（措辞命中） |
| [gargakshit/unpaprd](https://github.com/gargakshit/unpaprd/blob/8a558efd6077cb1e0da06e23d2616273a8ae991f/README.md) | 231245957 | 已有 | R05 | 已取说明 · 已归档 |
| [Gavin-2023-tech/Fanqie-Tomato-Downloader](https://github.com/Gavin-2023-tech/Fanqie-Tomato-Downloader/blob/dd5606097c15350163b8252c437df10406308e00/README.md) | 952873751 | 新增 | R10 | 已取说明 |
| [gege-circle/.github](https://github.com/gege-circle/.github/blob/411e203937adac5e60f1df135db10581019c075e/README.md) | 297003752 | 已有 | R10 | 非产品样本 |
| [gildas-lormeau/SingleFile](https://github.com/gildas-lormeau/SingleFile/blob/3b7679f0ef9046638c336580fda72471d4d93a5d/README.MD#L153) | 906022 | 新增 | R04 | 书签（措辞命中） |
| [glanceapp/glance](https://github.com/glanceapp/glance/blob/287788a31b84e2c71996b8b0aa0f3f398b794dd1/README.md) | 792861139 | 新增 | R11 | 组件或邻近领域 |
| [goniszewski/grimoire](https://github.com/goniszewski/grimoire/blob/cd375db9132158f1a97b95684fc65fcc199c75a1/README.md#L14) | 657204276 | 新增 | R04 | 书签（措辞命中） |
| [guohuiyuan/go-novel-dl](https://github.com/guohuiyuan/go-novel-dl/blob/fa5f177406609094ec6abb6b2e455ea485d2787b/README.md#L76) | 1185921647 | 已有 | R10 | 章节下载（措辞命中） |
| [hang333/HbookerAppNovelDownloader](https://github.com/hang333/HbookerAppNovelDownloader/blob/0cf8925cde842f31c2bb47ac4c6241518bbe5f72/README.md) | 132341909 | 新增 | R10 | 已取说明 |
| [hankscafe/omnibus](https://github.com/hankscafe/omnibus/blob/a1dbfe94c662d94cc92e80d29288c38668f7ebfa/README.md#L558) | 1154525873 | 已有 | R07 | 离线（措辞命中） |
| [Henryyy-Hung/Web-Crawler-of-Chinese-Fiction](https://github.com/Henryyy-Hung/Web-Crawler-of-Chinese-Fiction/blob/315a576e47273c606e9ed8ec78ec91fa47f141dd/README.md#L17) | 503314263 | 新增 | R10 | 离线（措辞命中） |
| [hhuua123/Book_Reader](https://github.com/hhuua123/Book_Reader/blob/b537bfa7cf6318413e040e31b3f97f60fec3b30d/README.md) | 138527567 | 已有 | R10 | 已取说明 |
| [Hieu-379-iiiiii/Narou-Novel-Downloader](https://github.com/Hieu-379-iiiiii/Narou-Novel-Downloader/blob/35b63fb8cc56f49605988a8e6ea76daa067bf6f9/README.md#L21) | 1272978973 | 新增 | R17 | 章节下载（措辞命中） |
| [hk-vk/unabridged](https://github.com/hk-vk/unabridged/blob/0ef233b00320eef8172f7d4032bf03928875495b/README.md#L36) | 1459146174 | 已有 | R16 | 章节下载（措辞命中） |
| [hkjinlee/calibre-ridibooks-plugin](https://github.com/hkjinlee/calibre-ridibooks-plugin/blob/6d1907b6090af5390c44322689d6d2fa78997e31/README.md) | 36600257 | 新增 | R03 | 已取说明 |
| [HuangAntimony/Hoshi-Reader-Android](https://github.com/HuangAntimony/Hoshi-Reader-Android/blob/4ff821035ef5bda930b48cec68fcf0adc68704ca/README.md#L117) | 1223703779 | 已有 | R05 | 续读（措辞命中） |
| [HuangAntimony/narou-py](https://github.com/HuangAntimony/narou-py/blob/d7d894c8e78179ac490e28cdae585faefcdc979f/README.md#L38) | 1162351886 | 新增 | R17 | 章节下载（措辞命中） |
| [hugobatista/intellireading-calibre-plugins](https://github.com/hugobatista/intellireading-calibre-plugins/blob/1b74725d3913a958651ebd3a84a5214eeb53b97d/README.md) | 567358238 | 新增 | R03 | 已取说明 |
| [iamwillbar/calibre-plugin-readwise](https://github.com/iamwillbar/calibre-plugin-readwise/blob/d2f421380feaa4826d73393fbf4e82c7d57e306a/README.md#L23) | 338931980 | 新增 | R03 | 批注（措辞命中） |
| [imdj/opml-editor](https://github.com/imdj/opml-editor/blob/95d58e0d1d3a9269fc19ed59b50455db72cd8bc6/README.md) | 808998068 | 新增 | R18 | 组件或邻近领域 |
| [itoho/NAROU_downloader](https://github.com/itoho/NAROU_downloader/tree/cdc3322f8de5f950550c100eea8f8af7e0da337b) | 163784001 | 新增 | R17 | 根目录 |
| [jeb5/YouTube-Subscriptions-RSS](https://github.com/jeb5/YouTube-Subscriptions-RSS/blob/34c701cf0e6b17a3739c40f74af6a916fc5ea1a7/README.md) | 647569288 | 新增 | R18 | 组件或邻近领域 |
| [JeffersonQin/calibre-web-bgm](https://github.com/JeffersonQin/calibre-web-bgm/blob/25a84490384526154784aeb4607ede2aa496bc76/README.md#L8) | 817122568 | 新增 | R03 | 元数据（措辞命中） |
| [jgog2/MangaAnka-calibre](https://github.com/jgog2/MangaAnka-calibre/blob/0a8c74f2d0f05be2c425360e847de948c0deb092/README.md#L10) | 1348186221 | 新增 | R03 | 章节下载（措辞命中） |
| [JimmXinu/FanFicFare](https://github.com/JimmXinu/FanFicFare/blob/639a1fefbd9fbd9c04b109715f9e360620fe9369/README.md#L14) | 33266451 | 已有 | R03 | 章节下载（措辞命中） |
| [juanvillacortac/audiofilus](https://github.com/juanvillacortac/audiofilus/blob/2350f7cf139a3f00dcc29656ebcbb055d72bdbfb/README.md#L47) | 1424894378 | 已有 | R05 | 同步（措辞命中） |
| [karakeep-app/karakeep](https://github.com/karakeep-app/karakeep/blob/c95ec8a7264289e7fd021a286f4ffb109bf689fd/README.md#L32) | 753589979 | 新增 | R04 | 离线（措辞命中） |
| [kbarni/LARKPlayer](https://github.com/kbarni/LARKPlayer/blob/f73cb573d8924a0e3acd4650f83e817233c2fe6e/README.md#L20) | 1126956785 | 已有 | R05 | 书签（措辞命中） |
| [kei-xoox/NovelBind](https://github.com/kei-xoox/NovelBind/blob/4ff88a85ac0e298c9e5976065f3ca9afdc82e1d6/README.md) | 1145997592 | 新增 | R09 | 已取说明 |
| [kerivin/bilingual-book-builder](https://github.com/kerivin/bilingual-book-builder/blob/be6c5a7e339544403eef1ded0ce5c459fbcbd288/README.md#L128) | 1283263833 | 新增 | R08 | 目录（措辞命中） |
| [KNITIPKA/frog-reader](https://github.com/KNITIPKA/frog-reader/blob/c1bddb0c8617eb0c454fa5cbe44a88a2e3636aeb/README.md#L40) | 1312391634 | 已有 | R06 | 离线（措辞命中） |
| [kurtmckee/listparser](https://github.com/kurtmckee/listparser/blob/61270aae1103c325145280427a2be923aa0f318c/README.rst) | 221762 | 新增 | R18 | 组件或邻近领域 |
| [kxdebug/Timbre](https://github.com/kxdebug/Timbre/blob/d5b0e60bae07fa442edb2885a35a3a700c499662/README.md#L23) | 1370804522 | 已有 | R05 | 续读（措辞命中） |
| [Lallassu/gorss](https://github.com/Lallassu/gorss/blob/7d015be25ad1a8eebeb1f436b8d826e88f7081b3/README.md#L45) | 209380442 | 新增 | R18 | 批注（措辞命中） |
| [LanluZ/diyibanzhu-download](https://github.com/LanluZ/diyibanzhu-download/blob/273b36bd77f07101235ebdc29f5c0a7ec139b4e1/README.md) | 487691873 | 新增 | R10 | 已取说明 |
| [larrykollar/tines](https://github.com/larrykollar/tines/blob/58446ac5755004106d76d6517a36c9ff66b77448/README.md) | 48551132 | 新增 | R18 | 组件或邻近领域 |
| [lemon24/reader](https://github.com/lemon24/reader/blob/f45ca2fb1d05220fcbb6022513fcbf1ce10243a1/README.rst#L113) | 115272183 | 新增 | R18 | 批注（措辞命中） |
| [Leseratte10/acsm-calibre-plugin](https://github.com/Leseratte10/acsm-calibre-plugin/blob/c3f50909d20a6eac59cf22a6ccd783600c230820/README.md) | 408145724 | 新增 | R03 | 已取说明 |
| [linkwarden/linkwarden](https://github.com/linkwarden/linkwarden/blob/fa6c47a35100a6ba6a6ddb7d9b43613b570fc468/README.md#L4) | 479657569 | 新增 | R04 | 书签（措辞命中） |
| [LordZero25/Syosetu-Downloader](https://github.com/LordZero25/Syosetu-Downloader/blob/a78f1c05436bb7266775664b59d1d87ec6f33c5c/README.md#L2) | 37715725 | 新增 | R17 | 章节下载（措辞命中） |
| [lotosbin/opml-list](https://github.com/lotosbin/opml-list/blob/692421220b37ae7be18bc85e5a2387dae2a48c07/README.md) | 226282492 | 新增 | R18 | 组件或邻近领域 |
| [mangapress/mangapress](https://github.com/mangapress/mangapress/blob/b2023c94725c4e157924ab848d2f67983d1882c5/README.md) | 7472839 | 新增 | R02 | 组件或邻近领域 |
| [MarkMindCkm/Mark-Mind](https://github.com/MarkMindCkm/Mark-Mind/blob/df776c4a059271411c49c97569377803f74c5795/README.md) | 314164685 | 新增 | R18 | 组件或邻近领域 |
| [masonfox/tome](https://github.com/masonfox/tome/blob/b0fcbaff6b1623e80418bda2167594cf154d88e0/README.md#L10) | 1098332048 | 新增 | R06 | 续读（措辞命中） |
| [mcnorton/ridibatang-9](https://github.com/mcnorton/ridibatang-9/blob/1b03aaabeb2183826339174bd81cf57485cadc9d/README.md) | 1039795004 | 新增 | R13 | 组件或邻近领域 |
| [meehow/2read](https://github.com/meehow/2read/blob/86cdaabf13f327dde8a6b501bad1944d1b5a9a6b/README.md#L1) | 166540957 | 新增 | R04 | 书签（措辞命中） |
| [Messiahhh/wenku8-downloader](https://github.com/Messiahhh/wenku8-downloader/blob/7945ad30c542e8f9e293013f7b5eff4f0684b1fd/README.md) | 105147818 | 已有 | R10 | 已取说明 |
| [Metron-Project/metron](https://github.com/Metron-Project/metron/blob/a106ec9605005bf3ded6cbc8db469e64fa434ad7/README.md) | 154966115 | 新增 | R07 | 已取说明 |
| [miniflux/v2](https://github.com/miniflux/v2/blob/a5ff7e7430ac37b1586fc1497ce640cf74ac258c/README.md#L18) | 111364256 | 新增 | R18 | 书签（措辞命中） |
| [minouejapan/narou-downloader](https://github.com/minouejapan/narou-downloader/blob/45d95cc44cbcbac20b16b7c7fd5ce03f033f9085/README.md) | 821605265 | 新增 | R17 | 已取说明 |
| [minouejapan/narou-downloader.py](https://github.com/minouejapan/narou-downloader.py/blob/2095188d02f793b05d4e7764444690918c8dcd1b/README.md) | 1031628693 | 新增 | R17 | 已取说明 |
| [minouejapan/narouweb-downloader](https://github.com/minouejapan/narouweb-downloader/blob/92f05295e693d254772343c8b0d3d0f5c1b74154/README.md) | 919856297 | 新增 | R17 | 已取说明 |
| [ml87124909/MaliStore](https://github.com/ml87124909/MaliStore/blob/8aeaeb017fe2aaff0533fd26f8fdd5b526c62638/README.md) | 162118504 | 新增 | R10 | 已取说明 |
| [ml87124909/SmallStore](https://github.com/ml87124909/SmallStore/blob/5114cb4c61bed2f73cd12b11b7bbca3f14b3a01f/README.md) | 204467388 | 新增 | R10 | 已取说明 |
| [mmdi1/Book-Flutter](https://github.com/mmdi1/Book-Flutter/blob/039f7b93d96ee778510a0d3c8a8c7420bc50cb32/README.md) | 204820773 | 已有 | R10 | 已取说明 |
| [Moonweave-Research/zotero-reading-flow](https://github.com/Moonweave-Research/zotero-reading-flow/blob/dd99c5d7a128a43e3e0e6e5108bb5f485b9afd9d/README.md#L15) | 1218605931 | 新增 | R06 | 书签（措辞命中） |
| [mRFWq7LwNPZjaVv5v6eo/cihna-dictattorshrip-8](https://github.com/mRFWq7LwNPZjaVv5v6eo/cihna-dictattorshrip-8/blob/dc9884711356ebfe3da729c516dd7e2e555b4419/README.adoc) | 456507653 | 已有 | R10 | 非产品样本 |
| [msimonides/homerplayer](https://github.com/msimonides/homerplayer/blob/7d39b693d2d116220d63afb2b11d76b733016c4d/README.md) | 33007526 | 已有 | R05 | 已取说明 |
| [narratarr/narratarr](https://github.com/narratarr/narratarr/blob/02b9e8e388a8d59767d3b4ea692951a8efef7c80/README.md) | 1437476500 | 已有 | R05 | 已取说明 |
| [ncarlier/feedpushr](https://github.com/ncarlier/feedpushr/blob/639fdb39f3b1ee1be240491152441e0fe837e5af/README.md#L80) | 123714714 | 新增 | R18 | 订阅迁移（措辞命中） |
| [ncarlier/readflow](https://github.com/ncarlier/readflow/blob/cb54d23f402f786a0c19ac05caf3cfc7d55fd0f7/README.md#L14) | 179956515 | 新增 | R04 | 离线（措辞命中） |
| [new-usemame/Calibre-Web-NextGen](https://github.com/new-usemame/Calibre-Web-NextGen/blob/e30e32a0ee38ac0e54386f5ce324735391514492/README.md#L347) | 1226965601 | 已有 | R03 | 续读（措辞命中） |
| [notlibrary/CalibreLibgenSci](https://github.com/notlibrary/CalibreLibgenSci/blob/9f419a48d406cbe5b7bb7db1e44bed985730884e/README.md) | 448032964 | 新增 | R03 | 已取说明 |
| [nsapa/fanfictionnet_ff_proxy](https://github.com/nsapa/fanfictionnet_ff_proxy/blob/3cedfe5e7f552b95f7d7ff67ce517e6eedf82df5/README.md) | 351803262 | 新增 | R03 | 已取说明 |
| [omnivore-app/omnivore](https://github.com/omnivore-app/omnivore/blob/bc8edc97a36008f1c77a3f278fcb75a6ae4a9373/README.md#L20) | 458094748 | 新增 | R04 | 批注（措辞命中） |
| [openaudible/openaudible](https://github.com/openaudible/openaudible/blob/2ad1facc5b207fab7e21aaa8ddc73d575e240ee8/README.md) | 114699273 | 已有 | R05 | 已取说明 |
| [openseadragon/openseadragon](https://github.com/openseadragon/openseadragon/blob/bc76c9a0a5989d2937c67313554a0539bc379271/README.md) | 7941882 | 新增 | R15 | 组件或邻近领域 |
| [ora-io/opml](https://github.com/ora-io/opml/blob/2fa43311a4a95bcd96f5092d0a3b34e84da49eb0/README.md) | 663320778 | 新增 | R18 | 非产品样本 |
| [panbinibn/OpenPacketFix_](https://github.com/panbinibn/OpenPacketFix_/blob/9fd7feed1119a1eea5ba843591a5e1e0dbcf8029/README.adoc) | 531115591 | 已有 | R10 | 非产品样本 |
| [pauljoda/Prismedia](https://github.com/pauljoda/Prismedia/blob/913f257c4b607dc8134d08e0f1026e6ad4735bf7/README.md) | 1247834503 | 已有 | R05 | 已取说明 |
| [PaulWoitaschek/Voice](https://github.com/PaulWoitaschek/Voice/blob/b73ea773de047b6e3f525f3f86f0f91fe0847b70/README.md#L8) | 22558387 | 已有 | R05 | 书签（措辞命中） |
| [plenaryapp/awesome-rss-feeds](https://github.com/plenaryapp/awesome-rss-feeds/blob/9ab2482cae9031a5a39635c887fcfc8ece7e130a/README.md) | 382113082 | 新增 | R18 | 组件或邻近领域 |
| [Podginator/KoboOmnivoreConverter](https://github.com/Podginator/KoboOmnivoreConverter/blob/7e7742f2c7c2db037a04eb3e6de97db1667fc783/ReadMe.md) | 657820424 | 新增 | R04 | 已取说明 |
| [POf-L/Fanqie-novel-Downloader](https://github.com/POf-L/Fanqie-novel-Downloader/blob/fe649f19e4b6c61087b0aaaff292bdecae07d8e4/README.md#L7) | 952836028 | 新增 | R10 | 离线（措辞命中） |
| [porinkey/narou_rust](https://github.com/porinkey/narou_rust/blob/2936b0b18bba6b5dab1057578e7e479eea1ccfcb/README.md) | 1204936426 | 新增 | R17 | 已取说明 |
| [ProjectMirador/mirador](https://github.com/ProjectMirador/mirador/blob/1d75ecf76f170517daed835ed43cd8b3fb783ccd/README.md) | 19078059 | 新增 | R15 | 已取说明 |
| [ptbsare/anx-calibre-manager](https://github.com/ptbsare/anx-calibre-manager/blob/e9ad2b30f653a28c489309124e3f429fc8a7ea16/README.md#L27) | 1035380384 | 已有 | R05 | 续读（措辞命中） |
| [ptbsare/anx-reader-calibre-plugin](https://github.com/ptbsare/anx-reader-calibre-plugin/blob/180c82ad80e3ec87c570de52560fbd501d701162/README.md#L7) | 1023064774 | 已有 | R03 | 批注（措辞命中） |
| [pullboxapp/pullbox](https://github.com/pullboxapp/pullbox/blob/ff8ebd54381121fbb6e2bfe3bc0db3f2a770c917/README.md#L187) | 1264638089 | 已有 | R07 | 元数据（措辞命中） |
| [pxvr-official/1](https://github.com/pxvr-official/1/blob/910769af281f9324ef18ad5dba55c52d32a67ad4/README.md) | 347977662 | 已有 | R10 | 非产品样本 |
| [rainyautumn1/FanqieNovelDownloader](https://github.com/rainyautumn1/FanqieNovelDownloader/blob/a75e7a40a2d0b2c4e4e18a14481bcf85a3f8b241/README.md#L16) | 1114860899 | 新增 | R10 | 离线（措辞命中） |
| [readest/readest](https://github.com/readest/readest/blob/efea4f66599f1997936f90e4c426d7c4ef51cd52/README.md#L66) | 871781831 | 已有 | R03 | 续读（措辞命中） |
| [readium/kotlin-toolkit](https://github.com/readium/kotlin-toolkit/blob/89b96c20c447d0aec17db57a06456b7decffde4c/README.md#L39) | 409576806 | 已有 | R05 | 批注（措辞命中） |
| [readium/mobile](https://github.com/readium/mobile/blob/c90836db044236c8e4165ccbf0dac9fd4367074c/README.md#L21) | 266106321 | 已有 | R05 | 批注（措辞命中） |
| [readium/swift-toolkit](https://github.com/readium/swift-toolkit/blob/6f420eaec3a19f6d34963e7d18af39d99001acdf/README.md#L51) | 423789305 | 已有 | R05 | 批注（措辞命中） |
| [remsky/Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI/blob/b59f648ba180460f7768c523d277d3c3c9c5a3a9/README.md) | 910061041 | 新增 | R16 | 组件或邻近领域 |
| [remyhonig/elfeed-org](https://github.com/remyhonig/elfeed-org/blob/34c0b4d758942822e01a5dbe66b236e49a960583/README.md) | 16252862 | 新增 | R18 | 组件或邻近领域 |
| [RiccardoSilva42/Kobo-Hacks-Comp](https://github.com/RiccardoSilva42/Kobo-Hacks-Comp/blob/91f5acc93879b1c61de21f6a327515cf38f8e6e4/README.md) | 899963295 | 新增 | R03 | 组件或邻近领域 |
| [RobinDoom/omni-verse-reader](https://github.com/RobinDoom/omni-verse-reader/blob/0196cf5ac193efa614ed757032466409765b04b6/README.md) | 1283345053 | 已有 | R07 | 已取说明 |
| [Rongronggg9/RSS-to-Telegram-Bot](https://github.com/Rongronggg9/RSS-to-Telegram-Bot/blob/654e172a117dfdb396d165e31b5e26747b267340/README.md#L62) | 288476601 | 新增 | R11, R18 | 订阅迁移（措辞命中） |
| [roxycon-dev/Ciallo-Reader](https://github.com/roxycon-dev/Ciallo-Reader/blob/53a5e4c35012c80e6a44f4a3985e455b39c0b722/README.md#L131) | 1316127843 | 已有 | R10 | 章节下载（措辞命中） |
| [saad-ibra/gray-matter](https://github.com/saad-ibra/gray-matter/blob/ae476eca9839f677ba82f46d817663c1499c09a6/README.md#L37) | 1176801675 | 新增 | R06 | 书签（措辞命中） |
| [sagarchaulagai/aradia](https://github.com/sagarchaulagai/aradia/blob/fb44af3b8d118bffc396bea9b6f6ed07f8347a46/README.md#L55) | 901801059 | 已有 | R05 | 书签（措辞命中） |
| [sandraschi/calibremcp](https://github.com/sandraschi/calibremcp/blob/1f1710ec78e92b1f3393e83fd0e4d7b51d88a21e/README.md#L93) | 1026384657 | 新增 | R03 | 离线（措辞命中） |
| [ScottBot10/calibre_annas_archive](https://github.com/ScottBot10/calibre_annas_archive/blob/dde0dc4ac929a30a539140958945da50e2e42bb6/README.md) | 713946456 | 新增 | R03 | 已取说明 |
| [semk/Org2OPML](https://github.com/semk/Org2OPML/blob/11027b08415605f735a9e0a13493f4a92e3118d0/README.md) | 11817112 | 新增 | R18 | 组件或邻近领域 |
| [sergenes/runandread-audiobook](https://github.com/sergenes/runandread-audiobook/blob/93b2c88eac7b496c46d4df3cecbd0d2c8a7ff922/README.md) | 941337071 | 已有 | R05 | 已取说明 |
| [sheldonrrr/ask_grok](https://github.com/sheldonrrr/ask_grok/blob/2c35ba9be352141b0c9743bdccc773ff56279d4f/README.md) | 945675485 | 新增 | R03 | 已取说明 |
| [shengchina1125/spring-boot-base](https://github.com/shengchina1125/spring-boot-base/blob/429dff8ceb59dabf41a14646b73e2ab9a91e2ba8/README.md) | 246795387 | 新增 | R10 | 非产品样本 |
| [shing-yu/7mao-novel-downloader](https://github.com/shing-yu/7mao-novel-downloader/blob/1d46a312ddfd7bc14f71cbb9e97523ace732c93d/README.md) | 714257871 | 新增 | R10 | 已取说明 · 已归档 |
| [ShqWW/bilinovel-download](https://github.com/ShqWW/bilinovel-download/blob/4e2da652767f8137383a8fae83dc0a00e631b11a/README.md) | 675903197 | 新增 | R10 | 已取说明 |
| [shreyashkadam/bookify](https://github.com/shreyashkadam/bookify/blob/f23352ce0b4ae0475b04a4637f5ea31f6e853954/README.md#L50) | 549642563 | 已有 | R05 | 目录（措辞命中） |
| [story-apps/starc](https://github.com/story-apps/starc/blob/1caa60f03b2f907ceaf3a9772b9f1596151eae10/README.md) | 198455391 | 新增 | R07 | 组件或邻近领域 |
| [subev/libratory](https://github.com/subev/libratory/blob/4780eed859d6986887c85000d960024f6e71ce48/README.md#L21) | 1290112926 | 新增 | R16 | 批注（措辞命中） |
| [superleeyom/my-feed-OPML](https://github.com/superleeyom/my-feed-OPML/blob/83b66887b6e134e5edcd4f7106c0e5d4c4bea00b/README.md) | 475312364 | 新增 | R18 | 组件或邻近领域 |
| [t21dev/turbo-reader](https://github.com/t21dev/turbo-reader/blob/710fca8983598e9dd94d1d3daa81e37a8b00d40a/README.md#L183) | 1401525080 | 新增 | R18 | 订阅迁移（措辞命中） |
| [theKAKAN/CalibreCSS](https://github.com/theKAKAN/CalibreCSS/blob/166b96c0244c0afcfd330552a921e190850ea58c/README.md) | 117671274 | 新增 | R03 | 组件或邻近领域 |
| [Tiendil/feeds.fun](https://github.com/Tiendil/feeds.fun/blob/dea3888290955cefddee1b2727883d8634755594/README.md) | 620996861 | 新增 | R11 | 已取说明 |
| [tinygodsdev/bitext-word-alignment](https://github.com/tinygodsdev/bitext-word-alignment/blob/72598b7515604259e9c329ba4b1006ee03886b0e/README.md) | 1213949207 | 新增 | R08 | 组件或邻近领域 |
| [tn3w/Shelf](https://github.com/tn3w/Shelf/blob/e69e98b3490ff5ff57dab0a95d8d8a0c51a915d3/README.md#L58) | 1369971458 | 已有 | R06 | 批注（措辞命中） |
| [UniversalViewer/universalviewer](https://github.com/UniversalViewer/universalviewer/blob/1f1f728785ff9550c737a1dc783d6a4deb7f6ae7/README.md) | 30561727 | 新增 | R15 | 已取说明 |
| [uttam-salamander/koreader-life-tracker](https://github.com/uttam-salamander/koreader-life-tracker/blob/e2a5b78250bf0d0652d3058ed770042bcdfa9bcd/README.md#L28) | 1130105987 | 新增 | R06 | 续读（措辞命中） |
| [vayoa/castadi](https://github.com/vayoa/castadi/blob/3481095b29e427a5e382d77fda748f21e9d29bc9/readme.mkd) | 661000339 | 新增 | R07 | 组件或邻近领域 |
| [venvk/obsidian-library-plugin](https://github.com/venvk/obsidian-library-plugin/blob/d8d16d6e3afbdbb93eec76f3ebe3a37393f09085/README.md) | 1170018076 | 新增 | R06 | 已取说明 |
| [wallabag/wallabag](https://github.com/wallabag/wallabag/blob/2f3ff7047cb19dda134fe32ca674be0f171c33ca/README.md) | 9193949 | 新增 | R04 | 已取说明 |
| [wordsandpics/Extract-fanfic-metadata](https://github.com/wordsandpics/Extract-fanfic-metadata/blob/70febcf5e38c2efec7ab848bb7646930ddc78703/README.md) | 1301348651 | 新增 | R03 | 已取说明 |
| [xiangyugongzuoliu/awesome-rss-feeds-list](https://github.com/xiangyugongzuoliu/awesome-rss-feeds-list/blob/3dc9b3637bf707e06effb707fced21932421830e/README.md) | 1226983284 | 新增 | R18 | 组件或邻近领域 |
| [xuejianxianzun/PixivBatchDownloader](https://github.com/xuejianxianzun/PixivBatchDownloader/blob/0d44190f0f4b4b99044ae6afffe54529ab021244/README.md#L36) | 139961348 | 新增 | R10 | 书签（措辞命中） |
| [xxyzz/WordDumb](https://github.com/xxyzz/WordDumb/blob/475b33072792cc010ba740e4c745949fed143169/README.md) | 306246039 | 新增 | R03 | 已取说明 |
| [yama-natuki/alpha-novel-dl](https://github.com/yama-natuki/alpha-novel-dl/blob/17f4342dba6bee73a4705a55a55f921025075164/README.md) | 94501044 | 新增 | R09 | 已取说明 |
| [yama-natuki/kakuyomu-dl](https://github.com/yama-natuki/kakuyomu-dl/blob/73719fe48bf9c15677791ca9802816e71e31b0f5/README.md) | 95669871 | 新增 | R09 | 已取说明 |
| [Yamoon-jjang/Yamoon-CleanReader](https://github.com/Yamoon-jjang/Yamoon-CleanReader/blob/9f703e88abcc579d14b8b4e20e7765bb28c33681/README.md#L188) | 1419962689 | 已有 | R13 | 续读（措辞命中） |
| [yjqiang/novel-downloader](https://github.com/yjqiang/novel-downloader/blob/c33b4bc493e4fa05828e94e0dbc99725085c8d72/README.md) | 390903317 | 新增 | R10 | 已取说明 |
| [youshen2/Sine-NovelDownloader](https://github.com/youshen2/Sine-NovelDownloader/blob/5028d04ee77504e97a6c92f34dc616640ece30dc/README.md) | 1083091986 | 新增 | R10 | 已取说明 |
| [zaohmeing/21-](https://github.com/zaohmeing/21-/tree/42de05338193f39981b1a820873a990c959fd6ec) | 218431167 | 已有 | R10 | 非产品样本 |
| [ZGMFX01A/OrigRead](https://github.com/ZGMFX01A/OrigRead/blob/5a29452f1b98fc9c60fc23c123576d1beb146204/README.md#L72) | 1315917939 | 新增 | R18 | 订阅迁移（措辞命中） |
| [zhongbai2333/Tomato-Novel-Downloader](https://github.com/zhongbai2333/Tomato-Novel-Downloader/blob/3d9d904462eca4c72f95a7738030ba7615466fec/README.md#L324) | 957523416 | 新增 | R10 | 章节下载（措辞命中） |
| [zpc1314521/PCL2](https://github.com/zpc1314521/PCL2/blob/bf19e001055b4f6c4898e22a2fe1a9f449b11bc0/README.adoc) | 527445421 | 已有 | R10 | 非产品样本 |
| [zsakvo/hbooker-extractor](https://github.com/zsakvo/hbooker-extractor/blob/3743bd783bf6bb6ef9d008cc4a1ad71a0d415098/README.md) | 230726767 | 新增 | R10 | 已取说明 |
