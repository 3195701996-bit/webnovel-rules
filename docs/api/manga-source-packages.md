# #005 手机漫画源声明包 v1

## 使用与实现

首个可安装包是 [Cleveland CC0 版画](../../static/manga-sources/cleveland-prints.manga-source.json)。Web 从“内容来源 → 安装与管理漫画源包”进入，Android 从“设置 → 打开网页诊断页 → 管理内容来源”进入同一页面。选择 UTF-8 JSON，核对包标识、版本、目录与图片主机后确认。可取消预览、停用或重新启用；升级沿用原启用状态。移动端使用 Android 系统文件选择器。安装与升级均由本机引擎执行。[管理页面](../../templates/manga_source_packages.html) · [Android 文件选择](../../android/app/src/main/java/com/webnovel/mobile/MangaSourceFileChooser.kt)

引擎已实现通用 `single-image` 映射。搜索结果来自声明指定的公开 JSON 目录，详情再次核对作品身份与授权字段，每件作品生成一章 `main` 和一张图。支持馆方给出的总行数或总页数、分页查询、描述与署名映射。包 ID 决定来源键，同名包可同时安装。版本号必须递增，同一包更换详情地址、查询、根字段或作品 ID 映射会返回冲突；这类变更应使用新包 ID。现阶段可保留原 JSON 供再导入，配置备份 ZIP 尚未收录源包注册表。多页 IIIF 仍是后文的设计方案。[解释器与注册表](../../engine/manga/source_packages.py) · [下载协调](../../engine/manga/download_manager.py)

## 已实现的管理接口

以下路径基于 `/api/manga-source-packages`。所有有效变更生成新的本地 revision。摘要为引擎返回的不透明值，确认时原样回传。

| 方法与相对路径 | 请求 | 成功结果 |
|---|---|---|
| `GET` 集合 | 无 | `{ok,items}`，含已停用包。每项含 `source,packageId,name,version,digest,revision,enabled,hosts`。 |
| `POST /preview` | `{package}` | `{ok,source,action,digest,currentRevision,addedHosts}`。首次安装的 revision 为 null。 |
| `POST /install` | `{package,digest,expectedRevision,enabled}` | `{ok,item}`。首次安装 201，升级或原样重放 200。 |
| `POST /<source>/state` | `{enabled,expectedRevision}` | 200，`{ok,item}`。停用后搜索退出该来源，已下载图片保留。 |

错误格式为 `{ok:false,code,error}`。同版本异内容或降级返回 409 `version_conflict`，更换身份返回 409 `identity_conflict`，过时写入返回 409 `conflict`。同一源正在回源、有排队或执行中的下载时，变更返回 409 `source_busy`，保留原配置；结束请求或取消任务后可重试。注册表损坏返回 503，保留原文件。首次安装、升级和停用均可离线操作。[管理路由](../../server/manga_source_packages.py) · [生命周期及冲突回归](../../tests/test_manga_source_packages.py)

## 首包验收

API 35 独立模拟器从馆方搜索 Hokusai，打开作品 111654《凯风快晴》，读取 `main` 并解码出 900 × 617 的 JPEG（249520 字节）。升级后同一来源返回新的每页条数。永久下载后停用来源，强停应用、开启飞行模式并确认无活动网络；冷启动读回同一作品、章节和图片，SHA-256 一致。文件导入另走实际设置页和系统选择器，核对选择后取消、等待确认、停用状态下升级、身份冲突后原 revision 保留。[馆方作品记录](https://openaccess-api.clevelandart.org/api/artworks/111654) · [在线及断网回归](../../android/app/src/androidTest/java/com/webnovel/mobile/MangaSourcePackageTest.kt) · [系统选文件回归](../../android/app/src/androidTest/java/com/webnovel/mobile/MangaSourceFileChooserTest.kt)

### 复跑源包验收

在仓库根目录用 `python -m pytest -q tests/test_manga_source_packages.py tests/test_baozi_excluded_work.py` 复跑隔离服务和浏览器用例。Android 使用 API 35 ARM64 专用模拟器和独立 debug 包。将下段保存为临时 `qa.init.gradle`；在 `android/` 执行 `./gradlew -I /实际路径/qa.init.gradle :app:assembleDebug :app:assembleDebugAndroidTest`，把两个 APK 安装到该模拟器。

```groovy
allprojects {
    plugins.withId("com.android.application") {
        androidComponents.finalizeDsl { dsl ->
            dsl.buildTypes.debug.applicationIdSuffix = ".source005qa"
        }
    }
}
```

测试 runner 为 `com.webnovel.mobile.source005qa.test/androidx.test.runner.AndroidJUnitRunner`。用 `adb -s "$avd" shell am instrument -w -e class <类或方法> <runner>` 运行；下表类名均位于 `com.webnovel.mobile`。联网实测使用首次安装的空测试库。

| 顺序 | 类或方法 | 条件 |
|---|---|---|
| 1 | `MangaSourcePackageTest#realPublicPrintSurvivesUpgradeAndDisable` | 模拟器可访问馆方目录和图片 CDN，在 runner 前加 `-e live005 true`。 |
| 2 | `MangaSourceFileChooserTest` | 系统 Downloads 可用；选档、升级和冲突使用每次新建的包 ID。 |
| 3 | `MangaSourcePackageTest#coldOfflineReadAfterForceStop` | 保留第一步的包数据。强停测试应用，开启飞行模式、关闭 Wi-Fi 与移动数据，加 `-e offline005 true`。 |

## 原设计与研究边界

下文记录 `ba1c5996` 上的原始设计、公开接口探测和后续验收条件。接口字段与当前支持范围以本文前两节为准。

## 现有调用链

| 入口 | 已有行为 | #005 接入点 |
|---|---|---|
| 注册与发现 | `register_adapter` 按类的 key 覆写，`get_adapter` 每次新建实例，`adapter_meta` 读类属性；公开枚举过滤私有 Komga 及手机上的桌面通道。服务与下载各有内置适配器加载入口。 | 增加共享的声明包注册快照，首次装载与热切换都由它合并内置源和已启用包。展示能力只读元数据，安装不能覆盖内置、退役或本地身份。[注册表](../../engine/manga/manager.py) · [服务初始化](../../server/state.py) · [下载初始化](../../engine/manga/download_manager.py) |
| 搜索、详情与阅读 | 普通和阅读实例分别缓存在 `_manga_adapter_instances`、`_manga_read_instances`，连查不到的实例也会缓存。全源搜索、按源搜索、详情单飞及后台刷新各有缓存；图片下载器按作品缓存并持有适配器。 | 普通读取、阅读、批量搜索、目录、验证和预取都从同一代注册表取实例。升级或停用要使旧搜索结果、失败冷却、在线目录、图片 URL 清单、封面预热与图片下载器失效。[服务单例](../../server/state.py) · [搜索与图片路由](../../server/manga_api.py) · [来源目录](../../server/manga_catalog.py) · [源校验](../../engine/manga/verify.py) |
| 下载与取消 | 下载管理器按传输源保留 `_adapter_pool`，任务按作品排队，`_worker_alive` 处理同键旧工人。运行中取消走检查点，图片预取可先于写盘完成。收藏追新有独立的幂等回执和调度入口。 | 源级门禁须覆盖手动开始、续传、失败重试、任务恢复、自动追新与已经排队的工人；旧源响应提交前再验代际。[下载调度与工人](../../engine/manga/download_manager.py) · [追新分发](../../server/manga_auto_download.py) |
| 已下载与旧媒体 | 退役源已有 `local_only_work` 分流；详情支持 `catalog=local`，图片支持本机已下载及阅读缓存范围。磁盘页号可能稀疏。 | 扩展停用后仍以原 `(source, comic_id, chapter_id)` 查本地目录、图片、封面、进度和书签。磁盘快照与可联网的 URL 清单分别处理。[本机目录与图片](../../server/manga_api.py) · [下载快照](../../server/state.py) |
| 备份 | 服务报告配置备份的范围；Android 的实际 ZIP 有路径白名单、容量限制、校验和与恢复事务。小说源文件、漫画书库和阅读记录已有相应路径。 | 同步扩展服务范围报告和 Android 归档白名单、校验及恢复计划。现有小说源导入导出继续使用原格式。[范围报告](../../server/storage.py) · [Android 归档](../../android/app/src/main/java/com/webnovel/mobile/Backup.kt) |

## 可移植包

建议文件后缀 `.manga-source.json`。一包一源。以下两份可读示例使用同一套输入语法。解释器只执行引擎内置的 HTTPS GET、JSON 字段映射、图像解码和下述两种章节投影。

```json
{
  "schema": 1, "packageId": "org.example.wellcome-plates", "version": 1,
  "name": "Wellcome 公版图册", "pageSize": 5,
  "hosts": {
    "catalog": ["api.wellcomecollection.org"],
    "manifest": ["iiif.wellcomecollection.org"],
    "image": ["iiif.wellcomecollection.org"]
  },
  "search": {
    "url": "https://api.wellcomecollection.org/catalogue/v2/works",
    "query": {"query":"{q}","page":"{page}","pageSize":"{limit}","items.locations.locationType":"iiif-presentation","include":"items"},
    "rows": "results[]", "id": "id", "title": "title", "totalPages": "totalPages"
  },
  "detail": {
    "url": "https://api.wellcomecollection.org/catalogue/v2/works/{id}",
    "query": {"include":"items"}, "root": "", "id": "id", "title": "title"
  },
  "chapters": {
    "profile": "iiif", "rows": "items[].locations[]", "href": "url",
    "where": {"locationType.id":"iiif-presentation","license.id":"pdm","accessConditions[].status.id":"open"}
  }
}
```

```json
{
  "schema": 1, "packageId": "org.example.cleveland-prints", "version": 1,
  "name": "Cleveland CC0 版画", "pageSize": 3,
  "hosts": {
    "catalog": ["openaccess-api.clevelandart.org"], "manifest": [],
    "image": ["openaccess-cdn.clevelandart.org"]
  },
  "search": {
    "url": "https://openaccess-api.clevelandart.org/api/artworks/",
    "query": {"q":"{q}","skip":"{offset}","limit":"{limit}","has_image":"1","cc0":"1"},
    "rows": "data[]", "id": "id", "title": "title", "totalRows": "info.total"
  },
  "detail": {
    "url": "https://openaccess-api.clevelandart.org/api/artworks/{id}",
    "query": {}, "root": "data", "id": "id", "title": "title",
    "attribution": {"creator":"creators[].description","credit":"creditline","link":"url","rights":"share_license_status"}
  },
  "chapters": {
    "profile": "single-image", "rows": "", "href": "images.web.url",
    "where": {"share_license_status":"CC0"}
  }
}
```

两份示例的 `org.example` 表示读者自建包。它们使用馆方公开接口，馆方未签发这些包。

接口对接时，`search` 提供 `Comic` 行，`detail` 和章节投影提供 `ComicDetails` 及稳定的 `Chapter`，`images` 提供有序图片地址。各源的 `totalPages` 或 `totalRows` 均相对搜索响应根读取，按该包的 pageSize 求下一页。总量是上游结果数，权限过滤后的精确总量可标未知。单幅画和单卷属于完整作品，详情页现有“仅收录一两话”的提示须看作品类型；卷序不应被通用话号排序改写。声明包需要显式的“图片走服务代理”能力，区分图像传输和图像解混淆。现有普通适配器的 `/urls` 会直接给 CDN 链接。[引擎数据模型](../../engine/manga/base.py) · [章节排序](../../server/state.py) · [详情与图片清单](../../server/manga_api.py)

- **映射与分页。** 空路径代表当前对象，点号取命名字段，`[]` 按原顺序展开数组。`where` 在同一候选记录上逐项相等匹配，数组字段至少一个值相等。只支持上述固定占位，`page` 从 1 起，`offset=(page-1)×limit`，`limit=pageSize`。查询值交给 URL 构造器编码，路径占位只接受一个安全作品 ID。若一页经权限过滤后为空而上游给出后续页，保留下一页；不以过滤后的行数伪造总数。搜索候选也执行章节位置的权限过滤，详情再次验证作品 ID、权限和图像位置；搜索不逐条请求详情。
- **章节与页。** `iiif` 接受唯一授权位置。独立 Manifest 投影成稳定章节 `main`，按 Canvas 顺序阅读。一级 Collection 的每个子 Manifest 按原顺序投影为一章，章名来自子 Manifest 的 label，章 ID 为 `m_` 加完整子 Manifest 标识的 SHA-256 小写十六进制；用服务端保存的映射查回 URI。v2 读唯一 Sequence 的 canvases 与 painting 图片，v3 读 Manifest.items 的 Canvas、AnnotationPage 与 painting 的 Image body。每个 Canvas 须有一张可用整页图，保留页标识及次序。重复章标识、未支持的嵌套集合、分页外置注释、Choice、多图叠加、权限不明或不完整目录返回明确原因。Range 仅作导航信息，不用不完整的 Range 覆盖全书页序。Cleveland 的 `single-image` 把单幅作品投影为一章 `main`、一页，标题沿用作品名；同一系列的其他馆藏保持独立作品。公共格式依据见 [IIIF Presentation 2.1](https://iiif.io/api/presentation/2.1/) 和 [IIIF Presentation 3.0](https://iiif.io/api/presentation/3.0/)。
- **身份与兼容。** `packageId` 为稳定的小写 ASCII 反向域名式 ID，版本为单调递增正整数。`source` 建议用 `ext_` 加包 ID 的 SHA-256 前 32 位小写十六进制，查表同时比对完整包 ID。内置、退役和保留前缀均拒绝占用。作品 ID 只接受稳定的上游字符串或十进制整数，保留合法字符串的前导零，禁止目录分隔符、点路径和超长值。版本升级须沿用同一作品/章节 ID 体系；换目录或换身份体系须另发新包。页序变化时用保存的 Canvas 或页标识核对旧下载，无法对应就保留独立本地快照，禁止把新页混入旧章。
- **权限与边界。** 示例分别要求 PDM 且开放访问、CC0 且确有图像。父记录和卷、页声明冲突时采用更严格范围。Cleveland 从详情的 attribution 映射读取署名等信息；IIIF 同时保留 v2 attribution/license/related、v3 requiredStatement/rights/homepage。外部链接在用户选择后打开。展示作者、馆藏来源、原作链接、权利标志和来源要求的署名。仅接受精确 HTTPS 主机，按目录/清单/图片区分用途，各跳重定向重新校验主机、公开网络地址及连接目标。扩展的正文图片和封面均走同源服务路由，以便执行源状态、图像类型、字节上限和并发约束。包不能指定代码、脚本、动态模块、任意表达式、凭据或自定义请求头。建议首版本地包 128 KiB、每页最多 50 条、单清单 4 MiB、单卷最多 5000 页、每源同时回源最多 2 个；JSON 与图片均有读取、解码及超时上限。失败时给出阶段和原因，429 尊重 Retry-After。公开样本依据见 [Wellcome Catalogue](https://developers.wellcomecollection.org/docs/catalogue) 和 [Cleveland Open Access API](https://openaccess-api.clevelandart.org/)。

## 原设计中的并发、离线和恢复目标

1. **更新发布。** 管理写操作串行比较 revision、校验包、原子落盘，再发布新的不可变注册快照。验证与落盘失败继续使用旧版；进程重启以最后完整记录为准。工作请求取 `(source,generation)`，所有联网入口先验启用状态，写缓存、发图及晋升永久下载前再验代际。全源搜索键纳入注册快照版本，按源结果纳入对应代际。磁盘在线详情、章节 URL 清单和失败冷却也必须区分代际。旧搜索单飞的迟到响应不能回填或唤醒为新结果。
2. **任务边界。** 升级遇到该源已排队、运行、预取中的下载或仍存活的旧工人返回 `409 source_busy`，保留旧版。用户可停用并等排空。停用先封住入队和调度，再取消该源运行/排队任务、后台刷新、预热、自动追新；已发请求允许收尾，旧结果不得提交。取消、续传及删除沿用作品锁、工人槽位和已有检查点，不在持锁期间等网络；其他源继续运行。停用原因随任务保存，重启不自动续跑，部分下载和已确认完成的章节保留。驱逐旧图片下载器时要唤醒单飞等待者。升级后恢复此前暂停的部分章，须对齐章节和每页身份；缺证据时重新暂存该章，完整校验后替换。
3. **旧库与深链。** 停用从在线搜索、浏览、验证、预取和自动下载移出；直接指定已停源的在线动作返回 `source_disabled`。详情可从原目录与下载清单进入，返回本机可读状态。已下载入口只采信永久副本证据；曾读缓存可在其原有范围使用。缺页明确显示本机缺失，保留真实页号；停用时不回源、不移除书架记录。仅配置备份还原到空设备时显示“尚无本机图片”。
4. **备份。** 建议仅新增一个受限的 `manga/_source_packages.json`，保存规范包、完整 digest、版本、启用选择及已授权主机；原包与状态同一事务写入。排除阅读缓存、下载图片、传输实例、任务线程和临时授权。服务范围报告与实际 ZIP 同步计数。恢复先逐包重验、比对本机版本/主机、预览冲突，再与既有恢复事务一并提交；同内容幂等，已安装较新版本保留，未确认的新增主机先停用。恢复要刷新注册快照，重新生成 revision，绝不自动发起来源校验或下载。旧备份没有该文件即跳过。数据损坏报告可恢复错误并保留原始记录。

## 公开样本与实测边界

2026-12-01 在独立临时目录对两馆公开接口做只读探测。宿主原型直接读取上面两段 JSON，依次搜索、取作品详情、选择章节、枚举图片，用 Pillow 完整解码抽样页并记录 SHA-256。两组的目录搜索、授权字段和图片主机均由包指定。

| 来源与授权 | 作品及章身份 | 图片实测 |
|---|---|---|
| Wellcome，PDM、开放访问 | 搜索 `British ferns` 得到 `cczmrje5`；单卷 `main` 有 222 页。v2、v3 返回的 222 个 Canvas 标识和图片地址逐一相同。 | 第 1、222 页为 JPEG，分别为 657×1024、664×1024。[作品](https://wellcomecollection.org/works/cczmrje5) · [IIIF 清单](https://iiif.wellcomecollection.org/presentation/v2/b21498271) |
| Wellcome，PDM、开放访问 | 搜索 `Medical botany Woodville` 得到 `zw3te65d`；Collection 列出 5 卷，按第二卷 URI 生成章 ID，读出 358 页。 | 第二卷第 1、358 页为 JPEG，分别为 704×1024、733×1024。[作品](https://wellcomecollection.org/works/zw3te65d) · [第二卷清单](https://iiif.wellcomecollection.org/presentation/v2/b24923485_0002) |
| Cleveland，作品图像 CC0 | 搜索 `Hokusai` 得到 `111654`，《凯风快晴》，章 `main` 共 1 页。详情再次返回 `share_license_status=CC0`。 | 第 1 页为 900×617 JPEG，259461 字节。[馆藏记录](https://www.clevelandart.org/art/1930.189) · [详情 API](https://openaccess-api.clevelandart.org/api/artworks/111654) |

另将同一个宿主适配器临时注入固定提交的进程内注册表，用 Flask 测试客户端、专用空书库和关闭后台预热的环境核验。Wellcome 五卷本和 Cleveland 版画均从真实搜索路由进入详情，再从各自的章节 `/urls` 获取清单。普通适配器返回的首图位于馆方 CDN。独立调用服务 `/img/0` 时，两馆图像主机在本机分别解析到 `198.18.2.137`、`198.18.2.138`，下载器拒绝后路由返回 500。后续需在具有真实公网解析的手机测试网络验证整条受控代理通道，并给目标被拒绝的响应补充可识别的错误原因。现有网络防护保持开启。

同一固定提交的 38 项既有隔离回归通过，覆盖退役源发现与本机阅读、下载取消及重试、重启任务恢复、配置备份范围。新包安装、升级、停用和恢复仍需新增生命周期回归。

## 完整方案的验收条件

- 两个合法包在同一引擎完成安装→按源搜索→详情→选卷→打开实际图片；断言源、作品、章节身份与图片解码。Android 后续用独立模拟器验证系统文件选择、进程重启、升级和停用。公开实测与合成 CI 分开记录。
- 用可阻塞的合成源确定性覆盖四个窗口：搜索单飞返回前升级、图片下载临时文件写完前停用、工人退出前重启同作、停用与自动追新并发。断言无旧结果覆盖、无额外回源、无任务重复、另一来源继续。
- 文件系统样本覆盖完整章、稀疏章、仅缓存、旧深链和仅恢复配置。停用后断网逐页读回曾下载的像素，检查书架、历史、书签和缺页原页号；备份前后核对包摘要及真实 ZIP 条目。
- 拒绝内置 key 冲突、未知动作、超限输入、跨域重定向、非图片响应和不明确的权限；校验失败前后比对原配置、旧任务与永久媒体。服务的外部探测显式发起，日常 CI 使用同结构固定样本。
