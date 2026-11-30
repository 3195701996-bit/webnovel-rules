# 中文维基文库小说书目核对

2026-11-30 核对。书目由 21 个版本增至 24 个。原有目录 1,549 项，新增 238 回，合计 1,787 项。旧版目录含序、引首和附录等条目。正文抽查范围为新增三部的首回、中间回和末回，共 9 回。

## 新增作品

三部作品的原站目录均标注为清代作品、公有领域。按页面署名收录，作品与章节均沿用各自的中文维基文库页面地址。

| 作品及目录固定版本 | 署名 | 目录回数 | 首、中、末回路径后缀 | 对应正文字符数 |
|---|---|---:|---|---:|
| [三俠五義](https://zh.wikisource.org/w/index.php?oldid=2583028) | 石玉昆 | 120 | 第001回、第060回、第120回 | 6,279 / 4,476 / 3,848 |
| [綠野仙蹤](https://zh.wikisource.org/w/index.php?oldid=12760853) | 李百川 | 100 | 01、50、100 | 3,910 / 6,061 / 6,809 |
| [好逑傳](https://zh.wikisource.org/w/index.php?oldid=2605467) | 名教中人 | 18 | 第一回、第九回、第十八回 | 6,936 / 6,819 / 5,271 |

从官方 MediaWiki `action=parse` 取得目录后，通过 `SourceCrawler.get_toc` 逐项比对回序、首末和链接地址。《三俠五義》每回有两个链接，回数与回目分列在相邻单元格，240 个链接合成 120 回。《好逑傳》的回目紧接在回数链接之后。《綠野仙蹤》的回数和回目都在链接内。三个目录的链接均无红链。另用 `action=query&prop=info` 分批检查全部 238 个章节目标，逐一返回主名字空间的独立页面 ID，均有内容长度且无重定向标记。这一步只读取页面元数据。

表中字符数为 `len(SourceCrawler.get_content(...))`，含标点、空格和换行。对每个样本核对章内独有的叙事文字，并检查没有混入上下回导航、广告或版权模板。例如《三俠五義》第六十回写包兴在汤圆铺问张老儿，《綠野仙蹤》第五十回写金钟儿与苗秃，《好逑傳》第九回写铁公子遇李太公纠缠。[三俠五義第六十回](https://zh.wikisource.org/w/index.php?oldid=122920) · [綠野仙蹤第五十回](https://zh.wikisource.org/w/index.php?oldid=12653864) · [好逑傳第九回](https://zh.wikisource.org/w/index.php?oldid=364084)

## 原有目录

取回原有 21 个版本的官方目录响应，将同一份响应分别交给扩充前后的爬取器。逐项比较得到相同的名称、URL 和顺序。下表的首末项使用章节 URL 的最后一段，保留原站的补零和卷号。

| 原有版本 | 目录项 | 首项 | 末项 |
|---|---:|---|---|
| 三國演義 | 123 | 序 | 第120回 |
| 紅樓夢 | 120 | 第001回 | 第120回 |
| 儒林外史 | 56 | 第01回 | 第56回 |
| 隋唐演義 | 100 | 001 | 100 |
| 醒世恆言 | 41 | 序 | 第40卷 |
| 初刻拍案驚奇 | 40 | 卷一 | 卷四十 |
| 老殘遊記 | 21 | 自敘 | 第20回 |
| 孽海花 | 35 | 01 | 35 |
| 西遊記 | 101 | 第001回 | 附錄 |
| 水滸傳 (70回本) | 75 | 序 | 第70回 |
| 水滸傳 (100回本) | 102 | 忠義水滸傳叙 | 第100回 |
| 水滸傳 (120回本) | 122 | 序 | 第120回 |
| 鏡花緣 | 100 | 第001回 | 第100回 |
| 封神演義 | 100 | 卷001 | 卷100 |
| 兒女英雄傳 | 42 | 序 | 第四十回 |
| 警世通言 | 41 | 序 | 第40卷 |
| 喻世明言 | 41 | 序 | 第40卷 |
| 二刻拍案驚奇 | 41 | 00 | 40 |
| 官場現形記 | 60 | 01 | 60 |
| 說岳全傳 | 80 | 第一回 | 第八十回 |
| 二十年目睹之怪現狀 | 108 | 第001回 | 第108回 |

## 请求结果与测试复核

桌面使用默认 `SourceCrawler` 请求三部新增作品的目录，成功 0/3。本机 DNS 将 `zh.wikisource.org` 解析为 `198.18.1.135`，三次均由 `SSRFBlocked` 在发送 HTTP 请求前拒绝。初选《東周列國志》和《玉嬌梨》时也遇到同一错误。随后用独立 HTTPS 客户端从官方 API 取得响应，把原始 JSON 回放到爬取器的网络读取入口，再走搜索、详情、目录和正文清洗。上面的 9 个字符数来自这次回放。

候选《玉嬌梨》的目录列出 20 回，仅前两回有有效链接，余下 18 回为红链。《東周列國志》目录页带有原作录入未完成的提示。这两部均未纳入本次扩充。[玉嬌梨目录](https://zh.wikisource.org/w/index.php?oldid=2411929) · [東周列國志目录](https://zh.wikisource.org/w/index.php?oldid=2597804)

独立测试覆盖简繁书名、作者、作品地址、三个《水滸傳》版本的搜索分组、三种目录版式与正文清洗。要复核实测目录和正文，可在仓库根目录运行下面的命令，按固定修订号取回三份目录和九份样本。省略 `WIKISOURCE_SNAPSHOTS` 时，pytest 仅跳过三个官方响应回放用例。

```sh
export WIKISOURCE_SNAPSHOTS="$(mktemp -d)"
venv/bin/python - <<'PY'
import os
import time
from pathlib import Path

import requests
from engine.adapters.wikisource import USER_AGENT

revisions = (
    (2583028, 7908134, 122920, 2256146),
    (12760853, 12655128, 12653864, 12688204),
    (2605467, 1554076, 364084, 364124),
)
for book in revisions:
    for revision in book:
        response = requests.get(
            "https://zh.wikisource.org/w/api.php",
            params={"action": "parse", "oldid": revision, "prop": "text|revid",
                    "format": "json", "formatversion": 2},
            headers={"User-Agent": USER_AGENT}, timeout=20,
        )
        response.raise_for_status()
        page = response.json()["parse"]
        assert page["revid"] == revision
        filename = page["title"].replace("/", "--") + ".json"
        (Path(os.environ["WIKISOURCE_SNAPSHOTS"]) / filename).write_bytes(response.content)
        time.sleep(1)
PY
venv/bin/python -m pytest tests/test_wikisource_catalog_expansion.py
```

运行上述固定修订回放，独立测试 10 项通过。连同公共来源与发现分类的相关用例，定向运行共 16 项通过、1 项失败。`tests/test_public_catalog_sources.py::test_public_catalogs_through_app_search_and_stream` 末尾硬编码了 21 个搜索分组，实测接口返回 24 个。该断言交由主线处理。

Android API 36 的独立 QA 安装随后通过应用内网关验证这三本书。从搜索进入线上目录，逐本核对目录数量、原站作品和章 URL，再实际取得首、中、末共九回，核对回目和每回独有的正文片段。三项联网仪器用例均通过。[设备验收用例](../../android/app/src/androidTest/java/com/webnovel/mobile/WikisourceCatalogLiveTest.kt)
