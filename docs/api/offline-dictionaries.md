# 阅读器离线词典 · #053

小说阅读器从正文选区打开查词面板，查询所选文字。管理入口接受用户有权使用的本地 StarDict 文件。服务端和 Android 使用同一份词典索引。

## 安装与删除

- `GET /api/offline-dictionaries` 返回 `{ok:true,dictionaries:[{id,name,word_count,synonym_count}]}`。按名称、ID 排序。
- `POST /api/offline-dictionaries/import` 使用 multipart/form-data，重复字段名为 `files`，每项带原文件名。同一次选择同基名的 `.ifo`、`.idx` 或 `.idx.gz`、`.dict` 或 `.dict.dz`，可附 `.syn`。支持 StarDict 2.4.2、3.0.0 和 32/64 位索引偏移。上传上限 256 MiB，展开的数据文件上限 512 MiB。
- 完成返回 `{ok:true,created:true,dictionary:{id,name,word_count,synonym_count}}`，状态 201。相同内容重试返回同一 ID、200 和 `created:false`。ID 是 64 位小写十六进制内容摘要。文件改名或改用压缩形式保留身份。内容不同的同名版本独立安装，可先选新版验证，再删除旧版。
- `DELETE /api/offline-dictionaries/<id>` 返回 `{ok:true,removed:true}`。重复删除返回 200 和 `removed:false`。一次事务发布整本词典或删除全部关联，导入出错、中断可用原文件重新提交。
- 错误返回 `{ok:false,error:"原因"}`，格式或查询错误 400，指定词典不存在 404，超限 413，存储不可用 503。沿用书库鉴权，所有内容为用户私有。

## 查询

`GET /api/offline-dictionaries/lookup?q=...&id=...&offset=0`。省略 id 查全部，每页 20 条。返回 `{ok:true,query,results:[{dictionary_id,dictionary_name,ordinal,word,definition}],next_offset:null|整数}`。无结果返回 200、空数组。释义为纯文本，可含换行。相同词头保留每个索引项，一个索引项经多个匹配词命中只出现一次。

匹配键为去两端空白、Unicode NFKC、与语言环境无关的小写转换。保留原词头和重音；词典自带的异体、别名从 .syn 解析。查询限 1–255 个 Unicode 码点。按词典名称、ID、原始索引序号排序。词典选择属于客户端。HTML、XDXF 和 Pango 标记提取为文字；图片、声音、脚本和资源链接均不加载。只有二进制资源的词条会显示缺少文字释义的提示。

## Android 脱离服务读取

文件为 `<DATA_DIR>/offline-dictionaries.sqlite3`，SQLite `user_version=1`。文件缺失时显示未安装。以只读连接打开，按以下表和列读取，安装和删除经服务事务完成。

```sql
SELECT id,name,word_count,synonym_count FROM dictionaries ORDER BY name,id;
SELECT d.id,d.name,e.ordinal,e.word,e.definition
FROM terms t JOIN entries e USING(dict_id,ordinal)
JOIN dictionaries d ON d.id=t.dict_id
WHERE t.term=? AND d.id=?
ORDER BY d.name,d.id,e.ordinal LIMIT 21 OFFSET ?;
```

全词典查询可省略 ID 条件。最多展示 20 条，第 21 条表明还有下一页。ordinal 从 0 开始。terms 主键为 (term,dict_id,ordinal)，含原词头和别名。客户端只将释义作为文字显示。

## 浏览器断网副本

`GET /api/offline-dictionaries/<id>/entries?offset=0` 按 ordinal 返回 `{ok:true,entries:[{ordinal,word,definition,terms:[规范化匹配键]}],next_offset:null|整数}`。浏览器从管理面板保存整本副本，全部页接收完毕才可用于断开书库后的查询。删除某词典时清理本浏览器的该副本，其他离线设备在重新连接并打开面板后核对书库。已打开的正文页可以断开服务继续查词；从未加载过的网页仍需由书库提供。中断的浏览器复制可在管理面板重试。

格式依据项目维护的 [StarDict 文件规范](https://github.com/huzheng001/stardict-3/blob/master/dict/doc/StarDictFileFormat)。
