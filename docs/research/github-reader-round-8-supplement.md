# 第八轮封顶查询补充分片盘点

2026 年 12 月 2 日。目的只有一个：补掉第八轮 75 组查询里三个封顶查询（`S14 网文`、`S33 topic:text-to-speech`、`S47 书源`）在 GitHub 1,000 条翻页上限之外的部分，并核对 `S45 topic:epub3` 的 1 条残差。原文的 75 组查询、总命中与去重统计不改写，本页只记补充动作和补集名录；主表见 [github-reader-round-8.md](github-reader-round-8.md) 与 [github-reader-round-8.tsv](github-reader-round-8.tsv)。

做法：沿用原查询文本，在原星级区间内按不重叠的 `stars:` 分片；单星值仍超过 1,000 的（`书源 stars:1`）再按 `created:` 年、月、日逐层切片，直到每片命中 ≤1,000。每片按星降序翻到末页。补充查询针对可能漏掉的区间，返回集仍与首表有交集；先按数字 ID 去重，再与历史仓库全名核对。下表保留了 7 月整月片和后续日片，因此各片取回条数不可直接相加为唯一仓库数。

## 分片与取回

| 组 | 片数 | 命中合计 | 取回合计 | 封顶片 |
|---|---:|---:|---:|---:|
| S14 网文 | 9 | 4,482 | 4,482 | 0 |
| S33 topic:text-to-speech | 2 | 50 | 50 | 0 |
| S47 书源 stars:2..29 | 4 | 1,092 | 1,092 | 0 |
| S47 书源 stars:1 按创建年份 | 9 | 370 | 370 | 0 |
| S47 书源 stars:1 按创建日期 | 16 | 3,261 | 3,045 | 1 |
| 合计 | 40 | 9,255 | 9,039 | 1 |

### S14 `网文 in:name,description stars:>=3 fork:false`（原命中 5,476，首次只取星数前 1,000）

| 分片 | 命中 | 取回 | 边界 |
|---|---:|---:|---|
| `网文 in:name,description stars:10..19` | 892 | 892 | — |
| `网文 in:name,description stars:20..29` | 366 | 366 | — |
| `网文 in:name,description stars:3..3` | 872 | 872 | — |
| `网文 in:name,description stars:30..39` | 334 | 334 | — |
| `网文 in:name,description stars:4..4` | 572 | 572 | — |
| `网文 in:name,description stars:40..49` | 158 | 158 | — |
| `网文 in:name,description stars:5..5` | 399 | 399 | — |
| `网文 in:name,description stars:50..50` | 13 | 13 | — |
| `网文 in:name,description stars:6..9` | 876 | 876 | — |

### S33 `topic:text-to-speech stars:>=30 fork:false`（原命中 1,040，首次只取 1,000）

| 分片 | 命中 | 取回 | 边界 |
|---|---:|---:|---|
| `topic:text-to-speech stars:30..31` | 34 | 34 | — |
| `topic:text-to-speech stars:32..32` | 16 | 16 | — |

### S47 `书源 in:name,description stars:1..29 fork:false`（原命中 3,507，首次只取 1,000）

| 分片 | 命中 | 取回 | 边界 |
|---|---:|---:|---|
| `书源 in:name,description stars:2..2` | 281 | 281 | — |
| `书源 in:name,description stars:3..3` | 177 | 177 | — |
| `书源 in:name,description stars:4..6` | 216 | 216 | — |
| `书源 in:name,description stars:7..29` | 418 | 418 | — |
| `书源 in:name,description stars:1..1 created:2018-01-01..2018-12-31` | 33 | 33 | — |
| `书源 in:name,description stars:1..1 created:2019-01-01..2019-12-31` | 37 | 37 | — |
| `书源 in:name,description stars:1..1 created:2020-01-01..2020-12-31` | 45 | 45 | — |
| `书源 in:name,description stars:1..1 created:2021-01-01..2021-12-31` | 32 | 32 | — |
| `书源 in:name,description stars:1..1 created:2022-01-01..2022-12-31` | 43 | 43 | — |
| `书源 in:name,description stars:1..1 created:2023-01-01..2023-12-31` | 21 | 21 | — |
| `书源 in:name,description stars:1..1 created:2024-01-01..2024-12-31` | 35 | 35 | — |
| `书源 in:name,description stars:1..1 created:2025-01-01..2025-12-31` | 73 | 73 | — |
| `书源 in:name,description stars:1..1 created:<2018-01-01` | 51 | 51 | — |
| `书源 in:name,description stars:1..1 created:2026-01-01..2026-01-31` | 8 | 8 | — |
| `书源 in:name,description stars:1..1 created:2026-02-01..2026-02-28` | 4 | 4 | — |
| `书源 in:name,description stars:1..1 created:2026-03-01..2026-03-31` | 8 | 8 | — |
| `书源 in:name,description stars:1..1 created:2026-04-01..2026-04-30` | 21 | 21 | — |
| `书源 in:name,description stars:1..1 created:2026-05-01..2026-05-31` | 29 | 29 | — |
| `书源 in:name,description stars:1..1 created:2026-06-01..2026-06-30` | 413 | 413 | — |
| `书源 in:name,description stars:1..1 created:2026-07-01..2026-07-31` | 1216 | 1000 | CAP |
| `书源 in:name,description stars:1..1 created:2026-07-01..2026-07-07` | 574 | 574 | — |
| `书源 in:name,description stars:1..1 created:2026-07-08..2026-07-15` | 620 | 620 | — |
| `书源 in:name,description stars:1..1 created:2026-07-16..2026-07-23` | 12 | 12 | — |
| `书源 in:name,description stars:1..1 created:2026-07-24..2026-07-31` | 10 | 10 | — |
| `书源 in:name,description stars:1..1 created:2026-08-01..2026-08-31` | 91 | 91 | — |
| `书源 in:name,description stars:1..1 created:2026-09-01..2026-09-30` | 95 | 95 | — |
| `书源 in:name,description stars:1..1 created:2026-10-01..2026-10-31` | 79 | 79 | — |
| `书源 in:name,description stars:1..1 created:2026-11-01..2026-11-30` | 77 | 77 | — |
| `书源 in:name,description stars:1..1 created:2026-12-01..2026-12-31` | 4 | 4 | — |

`S47-1-202607`（2026 年 7 月整月，1,216 条）单片超过 1,000，已按 1–7 日、8–15 日、16–23 日、24–31 日再切成 574 / 620 / 12 / 10 四片，四片合计 1,216 条，与该月总数一致；整月片的 1,000 条只是冗余取回，不构成漏项。

## 去重与补集规模

| 项目 | 条数 |
|---|---:|
| 分片取回并按仓库 ID 去重 | 8,003 |
| 已在主表（不重复取证） | 1,211 |
| 补集新增 | 6,792 |

补集按与主表相同的名称/主题规则分流：直接 119、周边 11、排除 260、未判 6,402。未判比例远高于主表，因为 `书源`、`网文` 的尾部大量仓库名称是随机串、主题为空，只在简介里出现中文关键词；这批没有逐条打开，不能据此判断用途。

## README 初筛覆盖

对补集 6,792 个新增全部尝试按固定提交取根目录 README（GraphQL 每批 30 个）：

| 结果 | 条数 |
|---|---:|
| 取到正文 | 6,279 |
| 根目录无 README 或取文失败 | 513 |
| 有正文且抽到至少 1 条功能行 | 1,163 |
| 记录到固定提交 SHA | 6,767 |

抽行规则与主报告一致：跳过代码块、标题、徽章、TODO/计划/“不支持”行；通用方向要求同一行出现书/阅读等域词；每仓最多 4 条。方向计数（同一仓库可属多方向）：

| 方向 | 仓库数 |
|---|---:|
| 批注与笔记 | 442 |
| 离线缓存 | 313 |
| 清洗与去广告 | 163 |
| 导入迁移与备份 | 138 |
| 有声与TTS | 104 |
| 本地文件导入 | 92 |
| 导出 | 72 |
| 搜索与发现 | 71 |
| 元数据与封面 | 68 |
| 追更与更新检查 | 68 |
| 进度与书签同步 | 61 |
| 书源与源扩展 | 38 |
| 词典与翻译 | 37 |
| 无障碍与读屏 | 35 |
| 阅读统计 | 28 |
| 竖排与排版 | 27 |
| 漫画归档 | 13 |
| OPDS | 3 |

## 残差与限制

- `S45 topic:epub3 stars:>=5 fork:false`：服务端仍报 85 条，重取仍只返回 84 个不同仓库 ID，与已存 84 个完全一致，未定位到第 85 项。原因未知：无法从现有返回判断是计数漂移、结果过滤还是仓库状态变化，未作推断。
- `S33` 补集 50 条（30–31 星 34 条、32 星 16 条）已全部取回；该查询主体是 TTS 模型与语音工具，只有少数与电子书阅读相关，补集沿用主表的分流标签，未做功能判断。
- 补充只覆盖这三个封顶查询的星级区间，不改变主报告“18,074 命中 / 11,050 取回 / 8,915 唯一 / 8,154 新增”的原始统计；补集单独计数，未并入主表分母。
- 仍有未覆盖区域：`网文` 的 50 星整段共 13 条已单独取回，但主表首次在第 1,000 条边界处截断，边界上的并列星数是否完整未逐一核对；`书源` 的 `stars:0` 不在原查询范围（`stars:1..29`）内，未补。
- 所有 README 结论仅代表默认分支根目录单文件的文字表述，不代表功能可用；`书源` 尾部大量仓库的 README 极短或无 README，抽行覆盖天然偏低。
