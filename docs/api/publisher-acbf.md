# 本地 CBZ 的出版者画格与对白

在书架导入 CBZ，打开章节，在阅读设置中选择「逐格导读」。Android 的本地离线阅读器可从「操作栏布局」打开同一入口。左右翻页沿用作品的阅读方向，每页依次显示出版者在 XML 中列出的画格。选择「书内对白」里的语言可以在当前格查看原句，选择「原图」可以查看底图。对白也以可滚动文字显示。出版者标记为 `show="false"` 的语言只在文字区展示。

支持包内单个 ACBF 描述文件，以及由它相对引用的 CBZ 栅格图页。封面与正文使用相同的规则。画格视口按多边形的外接框缩放，再沿轮廓裁切。对白按出版者的区域和底色排版，使用系统字体。页码、章节、书签和原包身份沿用现有 CBZ 目录。旧版已导入的作品可再次选择同一原包，补建阅读用的索引。

某页缺少所选语言时保留原图并提示。整页没有有效分镜、绑定的图名有歧义，或读者正在查看自己拼接的跨页时，该页显示整页。普通 CBZ 继续使用已有的逐格识别。独立 XML 电子书、内嵌二进制图像及外部依赖不在这个导入入口的范围内。

解析只读取包内元数据和已通过 CBZ 校验的图页。描述文件限 1 MiB 和 16,000 个 XML 节点，禁用 DTD、外部实体与网络解析。每书最多 32 个语言标签，每页最多 64 格，每层最多 64 个对白区域，每个多边形最多 48 个顶点，每段对白最多 4,096 个字符，每章索引最多 4 MiB。对白按纯文本展示。图名及坐标在导入时核对。

## 验收样本

`tests/fixtures/acbf/harbour.cbz` 含三张自绘图和一份 ACBF 1.1 描述，使用 ComicInfo 声明 RTL。第一页面板依次为下方绿格、左上红格、右上蓝格；绿格斜边外有紫色，用于校验裁切。第二页依次为蓝、绿、红三格，第一格含「蓝灯已亮。」与 “Blue lamp lit.”。第三页分镜超出图像边界，用于校验整页回退。导入不会改写样本。

Web 与共享层测试可选择 `tests/test_acbf.py`、`tests/test_acbf_web.py`。Android 仪器化类为 `com.webnovel.mobile.PublisherDialogueDeviceTest`，在应用后缀 `.acbfqa`、名为 `ReaderAcbf167` 的专用 AVD 上执行，包含停止引擎后的本地复读和普通 CBZ 对照。

格式依据见 [ACBF 正文定义](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF/wiki/Body-Section-Definition)与[语言层和阅读方向定义](https://github.com/ACBF-Advanced-Comic-Book-Format/ACBF/wiki/Meta-data-Section-Definition)。
