# 浏览器网页收藏（008）

Web 入口为 `/web-capture`。浏览器书签工具在用户点击时把当前页的选段或文章文本交给预览页。只有网址时默认选「仅链接」。站内表单和 Android 分享入口使用同一组需要站点管理权限的 JSON 接口。

| 操作 | 请求 | 成功响应 |
| --- | --- | --- |
| `POST /api/web-captures/preview` | `{url, title?, scope, text?}` | `{ok, url, title, scope, text, revision, existing, versions}` |
| `POST /api/web-captures` | 原样回传预览中的 `{url,title,scope,text,revision}` | `{ok,key,created,reader_url,detail_url}`。新建为 201，复用为 200 |

- `link` 只保存链接，`text` 留空。`selection` 必须提供选中的纯文本。`article` 可提供已显示的正文，也可在预览时省略 `text`，由服务读取这一页。后两种范围的正文上限为 20 万 Unicode 码点，标题上限为 300 码点。
- `url` 为公网 HTTP(S) 来源。规范化统一主机、默认端口和空路径，保留查询参数，移除普通页面锚点；保留以 `#/` 或 `#!` 标识的连载页面。确认保存使用预览文本，来源此时断网仍可入库。预览无写入。
- `versions` 是同一来源已在书库的版本数，`existing` 表示此预览已入库。相同来源、标题、范围和规范化文字生成相同 TXT 原件，复用普通本地导入的版本键。内容或范围有变时另存，旧版的批注、进度和正文继续绑定旧键。保存会将对应版本加入「稍后读」。
- 格式或地址错误为 400，空正文或无法解析为 422，在线获取失败为 502。预览修订不符为 409，须重新预览。若本地版本写入成功但加入稍后读失败，503 返回 `key`，修复后重试同一请求即可。错误响应含 `ok:false,error`。
- 本地阅读入口为响应中的 `reader_url`。`GET /api/books/<key>` 对网页收藏返回 `web_capture:{url,label}`。普通 TXT 原件中也保留范围与来源，备份或转移后仍可查阅。

网页全文通过书签或网址导入时，普通段落按照网页显示折叠空白，分行诗句保留显式换行，预排版文字保留行内空格、缩进与段间空行。装饰性的标题锚点会从正文移除。用 Rust Book 引言和 Python 教程实测网页预览，在阻断再次取网后确认保存、取回原始 TXT 并从本地目录打开；重复保存复用同一版本。[实际采样页：Rust Book](https://doc.rust-lang.org/book/ch00-00-introduction.html) · [Python 教程](https://docs.python.org/3/tutorial/introduction.html) · [双入口格式测试](../../tests/test_web_capture_browser.py)
