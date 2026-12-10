# 逐页规划与主动配图

用于整套科研汇报、路演或多页材料填充。用户已给目标与材料时，模型自主完成规划、选图和复核，不逐页询问。明确的一两处替换无需创建额外规划文件。

本流程吸收 ppt-master 的页面 roster、逐图来源选择、资源准备先于执行的思路，适配 SlideFit 的原模板对象：不转 SVG、不重新生成母版。用户允许时可按 [构图与视觉验收](composition-and-review.md) 适度调整大小，保持整体构图，不为塞材料制造小字。

## 从材料到每页的论证

通用整稿先读取并直接按以下原文章节规划，使用其中的大纲格式：

- [PPT Master · Planning Core 原文](https://raw.githubusercontent.com/hugohe3/ppt-master/5e8856be0da8e6bc85c4aa28acc614478f7b7137/skills/ppt-master/references/plan-core.md) 的 Communication Contract、Content、Roster and Rhythm，按 Quick 路径处理已有目标与材料。
- [Humanize PPT · SKILL 原文](https://raw.githubusercontent.com/LearnPrompt/humanize-ppt/ff96752c04ce4902d9a714da9fb72db6c1fb4f4b/SKILL.md) 的 Recommended OPC workflow 中 O 段，配合 [AST Outline Schema 原文](https://raw.githubusercontent.com/LearnPrompt/humanize-ppt/ff96752c04ce4902d9a714da9fb72db6c1fb4f4b/contracts/ast-outline.schema.md)。

SlideFit 的通用稿偏好：和听众目标一起定**立意**，写成一句「这件事值得讲在哪，观众从具体的人或事情里会明白什么」。结尾如果只剩口号或复述，主动搜索一两个相关概念、关系或真实案例，找到能接回开场的具体含义后再定稿。通用稿按需要轻量查阅，画面默认省去出处、拍摄地和来源脚注。科研整稿走 [科研调研与证据梳理](scientific-template.md#科研调研与证据梳理)。

把上游大纲直接接入现有 `analysis/content-brief.json` 的逐页 message 和 `narrative`，接下来由 SlideFit 挑原生页和组件。用户指定模板时先用该稿已有原页或同稿组件，未指定时按 [整稿选页与多模板检索](#整稿选页与多模板检索)。材料充分时继续做，用户要求先审大纲时才停在大纲。

文案保留用户材料里的叫法、具体对象和有辨识度的讲法。用动作、变化和比较写标题，正文保留支撑判断、帮助读懂主图的细节。模型可以提出新对照、调整顺序、合并两页或挑更合适的证据，并根据材料核实。精简空泛结论、例行总结和每页机械复述标题的横条。设计判断落在原生页的图文关系、阅读顺序和空间分配上，沿用用户模板的视觉语言。

## 从填好内容的成稿学习讲法

遇到已经填好内容的答辩稿或汇报稿，先看章节次序及一组相邻正文，再看结尾。选出一段能独立讲通的连续页面，记下原页号、听众的问题、该页给出的证据或例子、如何引出下一问。用实际渲染核对标题、图组与解读是否对应。看到正文特别长、图过小、不同研究混用或留有占位词的页，把问题记在本次材料审阅里。

将能迁移的讲法写进现有 `content-brief.json` 的 `narrative`。成稿的原页和形状另外用 `selection_reason` 或组件的 `purpose` 记录。讲法可来自一份成稿，实际承载内容的原页或组件可来自更合适的模板。例稿的事实、图表数据、研究结论和署名不进入新稿材料。

- **论文解读或科研汇报**：先明确论文要回答的研究问题，再解释为什么采用这组对照或这套方法。先给能回答主问题的结果，再用消融、第二种证据或典型案例解释贡献和适用边界。结尾回扣开场问题。
- **工作汇报、课堂或一般介绍**：先确定听众听完需要理解、决定或做什么。用真实案例、证据和对比支持重点，末尾交代选择或下一步。课堂可以从一件具体的事进入概念，再用另一场景说明能否迁移。
- **压缩和拆分**：大纲阶段先做合页压缩——能进一页就进一页。相邻页面若回答同一子问题、共用同一数据集或实验口径且同屏可读，优先合为一页复合版式（如「多面板主图 + 关键定量对比 + 机制/边界」），禁止拆成“一页图 + 一页字”、“单页只放一个孤立要点”或“一页只甩两张大图配两行短图注”的低信息量页。有新的推论或证据尺度发生变化时再另起一页，并说清前一页留下的问题。按投影尺寸复核，避免靠缩字增加信息密度。

## 读懂原模板再选页和选件

看整稿缩略图和几张代表性正文原页，区分页眉、标题锚点、字号层级、强调色和留白等共同规律，以及流程、对照、主图、数据和总结各自的构图。记下原页号和可编辑对象。连续几页用了相似的读法时，从同一套设计中找能适配不同内容关系的页。

| 当前页面的情况 | 决定与检查 |
| --- | --- |
| 原页已有合适的图文关系和容量 | 沿用整页，在原对象里填内容，检查正文、要点和主证据在实际画面中都读得清。 |
| 原页成立，只缺一个有明确作用的部件 | 说清部件负责哪条证据或哪步讲述，再量留白、查槽位和保护对象。优先看同稿，同时允许选风格相近且更贴切的跨稿原生件。仅需调底色时映射目标稿颜色，实际渲染确认它有表达作用。 |
| 需要反复缩字、主图明显变小，或颜色、字体和线条都要改 | 优先换能承载同一论点的原页或供体，再看相关薄页能否合并。 |
| 原页已经讲清，或是局部修改授权之外的页或对象 | 直接保留。保持整稿节奏时可换原版式，有助于比较的同尺度对照可以保留相同构图。 |

用现有 `selection_reason` 或组件的 `purpose` 记录原页和取舍。局部改稿按 [局部改稿的交付核对](verification.md#局部改稿的交付核对) 比较未改页的 PowerPoint 画面和改动页的对象。整稿填充核对受保护的原生部件，并由 [统一交付门禁](verification.md#统一交付门禁) 把实际渲染、对象与成稿哈希对应起来。

## 材料图片库存

```text
python scripts/media_assets.py sources/report.docx sources/example.pptx sources/photo.jpg -o analysis/media/assets.json --atlas
```

支持 DOCX/PPTX 中实际引用的普通嵌入位图及单独 PNG/JPEG/WEBP，按图片 SHA256 去重，保留全部出现位置。PPT 按演示顺序记录页和 shape_id；Word 记录段落序号及附近文字，不虚构页码。没有视觉审阅的图片默认 `reviewed: false`。矢量图、链接图等未提取对象会报告限制。

`--atlas` 输出分页联系表及 `previews/atlas.json` 标签映射。先看联系表筛选，再看候选原图和上下文；不能用附近文字、文件名或尺寸推断图的科学含义。联系表不是科研图清晰度验收。

看图后在资产条目记录：

```json
{
  "reviewed": true,
  "usage": "evidence",
  "description": "用户材料中的试件及探头实物照片",
  "tags": ["试件", "探头", "实验装置"]
}
```

`usage` 可为 evidence / illustration / identity / decoration。原材料图片不是天然证据，背景、Logo、截图、照片、曲线图必须区分。图片内部已有图注、坐标轴、比例尺、公式或图例时，先保留完整原图。

## 自主补图

需要查找公开资料、原图或完整视频时，按[素材搜索与交接](media-sourcing.md)整理实际文件和来源。逐图决定来源，不按整稿风格一刀切：

1. 用户材料中有真实照片、论文图、项目截图时，优先原图。
2. 需要真实地点、产品、设备或人物，但材料没有时，优先用联网图片搜索找候选，再用网页搜索回查原始发布页、图注、作者与使用条件。图搜召回偏题时，从官方或项目原始报道、资料或论文的图注反查。仅用公开搜索词，不把用户的保密材料交给搜索服务。
3. 只用于非事实概念、氛围或艺术字时，可用当前可用生图工具自主生成；禁止冒充实验、论文图、测量结果和真实身份。不得因缺 API key 默认取消必要图片；先尝试已有工具，仍缺时保留未完成请求。
4. 没有配图必要时保留原生文字、流程、图表，不补无关风景或装饰填满留白。

新取得的图片先保存到任务 sources，再和原材料一起重新 extract，保留新旧清单版本。将对应条目的 `source_kind` 明确标为 `web` 或 `generated`，不能因为本地已有文件就写成用户原图。web 记录 `source_url`、`license`（已核实的使用条件）；generated 记录提示词、工具和参考来源；不在清单中存密钥。脚本不负责联网或生图，不新增模型服务依赖。

决定上网搜图前，写清这张图要让观众看见什么，以及原图框的大小、横竖比例和正文所在一侧。查询用可见的主体、动作和环境，比如「检查人员在桥底观察混凝土梁」比「智慧巡检」更容易找到可用场景。看候选原图及来源说明，先排除场景或对象错误、清晰度不足以及带无关水印的图；再把最合适的候选按实际框尺寸和裁切预览，比较主体是否完整、构图是否挤正文，以及色调和明暗能否融入模板。普通示意图通过裁切适配，涉及事实的原图保住标注、轴和图例。网图若只说明背景，在页面与素材记录中按背景示意使用。没有合适候选时沿用原生图表、流程或文字表达。

## 从草稿到原生填充

```text
python scripts/storyboard.py draft analysis/library.json analysis/content-brief.json analysis/media/assets.json --evidence analysis/evidence-manifest.json --design analysis/design-brief.json -o analysis/storyboard.json
```

general 可省略 evidence/design。research/roadshow 在编译前仍会执行原 profile 校验；资产、证据、设计或材料改动后重新生成草稿或显式更新绑定并重审，不能只改缓存哈希绕过检查。

草稿含原模板候选页与资产清单引用，不是自动批准的结果。模型看原页及选中图片后填写每页：

```json
{
  "message_id": "specimen",
  "title": "试件与检测方法",
  "takeaway": "说明检测对象与探头布置",
  "composition": "左侧方法说明，右侧实物照片",
  "source_slide": 3,
  "selection_reason": "原页左右图文结构与本页论证相符",
  "reviewed": true,
  "title_shape_id": "6",
  "text_bindings": [{"shape_id": "6", "node_texts": ["试件与", "检测方法"]}],
  "retained_images": {"2": "原页品牌 Logo，已确认保留"},
  "visual": {
    "mode": "evidence-image",
    "reason": "实物照片交代试件与装置",
    "images": [{"asset_id": "img-完整SHA256", "shape_id": "12", "purpose": "真实试件照片", "reviewed": true, "evidence_id": "fig1", "crop_center": [0.5, 0.5]}]
  }
}
```

ID 仅示例，必须取自真实对象。visual.mode 可选 evidence-image / photo-explanation / comparison / process / text-only / native-data。图片模式必须实际选图；无图片时写出表达方式与理由。存在 `acquisition_requests` 时不能编译为已完成稿。

标题槽内实际文字必须等于 brief 标题。富文本用原 node_texts 精确对应，不切碎新句子。每张原图片都必须替换或在 retained_images 中写明保留理由；不能漏换旧项目照片。每个原图表/表格也必须通过 chart_edits/table_edits 更新，或在 retained_data_objects 中按真实 shape_id 说明保留理由；原生数据接口仍用 [填充接口](fill-plan.md)。暂不支持新增原生数据对象或改变表格行列结构。

科研/路演的 evidence 图片需填写本页 evidence_id，且选图 SHA256 与证据 manifest 相同。辅助插图不代替证据。脚本只能核对声明与字节一致，原图是否完整、解释是否成立还要看来源和最终渲染。

```text
python scripts/storyboard.py check analysis/storyboard.json -o validation/storyboard-audit.json
python scripts/storyboard.py compile analysis/storyboard.json -o analysis/fill-plan.json
python scripts/workbench.py apply sources/template.pptx analysis/fill-plan.json -o exports/filled.pptx
```

照片等普通图片沿用原框与裁切规则，crop_center 调整焦点。证据图通过 contain 在矩形框中等比完整显示。图例或子图太小就换原页或图片框。组内图片使用来源子对象 ID。

执行前再次核对 storyboard、brief、证据、图片与填充计划哈希。未绑定文字会出残留检查警告；逐一确认标题、栏目、旧数据及图注，不把警告当通过。最后实际渲染整稿，看图片清晰度、裁切、文字关系和连续页面节奏，最多按原定位流程修两轮。script check 通过不等于视觉通过。
## 整稿选页与多模板检索

1. **按任务找模板**：优先用用户指定的模板；没指定且本地没有贴题的，就联网找免费的可编辑 PPTX。按主题和使用场景搜索，例如「长征纪念 主题团日 PPTX」，不要只搜「红色 PPT」。查看封面和关键内页，不把网页缩略图当作可编辑模板。
2. **按内容挑原页**：下载后记下来源并检查原页。路线图要有足够大的图框和独立解读区，系列事件要有合适的流程页或图文页。颜色相近但用途不合的原页直接换掉，不靠缩字、缩图或把字压在图上凑。
3. **先实渲再铺开**：用实际材料试做封面和代表性正文页；在 PowerPoint 的放映尺寸检查字号、对比度和图文遮挡。课堂正文从 20 磅起试，按 [放映字号](verification.md#放映字号) 结合整页效果微调。保留关键事实和必要解读，次要细节放讲稿备注。

陌生模板可直接进入选页，不必添加到注册表：

```powershell
python scripts/workbench.py portrait sources/new.pptx -o analysis/portrait.json
python scripts/workbench.py recommend analysis/portrait.json --brief analysis/content-brief.json -o analysis/recommendation.json
python scripts/storyboard.py draft analysis/portrait.json analysis/content-brief.json analysis/index.json -o analysis/storyboard.json
```

画像绑定原 PPTX 的 SHA-256，包含每页的推断角色、可绑定图框宽高比、估算文字容量、重复位图或矢量徽标、侧栏或顶栏和高亮项，以及有效字距、可变字体加粗与未识别形状扩展提示。推断不是确认；请先看原版和倡议选页的实渲。未知容量不等于无限容量。

整稿 brief 可选填 `"narrative_arcs": [{"type":"research","messages":["gain","mechanism","boundary"]}]`，令三条已定义消息按“改善幅度 → 机理来源 → 适用边界”相邻出现。通用汇报用 `general`，按“人物或场景 → 事实证据 → 观点升华”。一条消息只能属于一个骨架，不能隔页，draft 和最终审核都会校验顺序。

先确定每页要回答的问题、主证据和前后关系。`composition_pattern` 表达需要的阅读结构，`page_use` 匹配人工审核过的原页用途。复杂证据图可以指定 `min_picture_frame_pt: [宽, 高]` 初筛原图框，再查放映画面里的实际图例和坐标。连续比较确需同构时填写 `compare_series`。同一论点有多页时可用 `argument_id` 帮助定位可合并位置。

整稿方案、`--pool` 的候选和库内原页共用角色检查。遇到封面、目录或结束版式与本页用途不符，查看 `excluded_role_pages`。`independent` 保留原独立评分作为对照，实际选页看 `proposed` 和候选列表。分析器按原页位置等线索推断页面角色。摘录的模板若首尾实际都是正文，可在审核页目录中用 `page_role: "content"` 确认。也可用 `cover`、`toc`、`chapter` 或 `ending` 确认其他角色。

```text
python scripts/workbench.py recommend analysis/library.json --brief analysis/content-brief.json --page-catalog analysis/pages.json -o analysis/outline.json
python scripts/workbench.py recommend analysis/library.json --brief analysis/content-brief.json --pool --template sources/secondary.pptx --components analysis/gaps.json -o analysis/pool.json
```

`independent` 是各页独立取首个可承载候选，`proposed` 会比较全稿相邻页面，只在适配程度相同的候选中降低连续同构。缺少可承载页就保留缺口。`findings` 提示可能合页、转场或视觉重复，仍需查看原页与实际产物。`storyboard.py draft --plan-global` 可把方案附进草稿，最终版式仍需填写 `source_slide` 和选择理由。

`--pool` 缺省读取现有注册库，可跟自定义目录。`--template-id` 或 `--template` 可重复，限定供候选的注册模板或新增本地 PPTX。未标注原页以结构候选列出，需打开原稿确认。每个全稿组合用一个原生底稿承载整体样式。对同一个讲述任务，可以同时比较完整页和组件方案。组件可以来自兼容的同稿或其他模板。`--components` 接收 [现有组件放置请求](registry.md#按内容检索整页和组件) 的数组，每项加 `message_id`。同一输出给出整页、不同模板的备选、可用组件、拒绝原因、兼容信息和来源哈希。

候选整页按已审核用途、构图、特殊页角色和容量统一排序。`primary_pages` 同时保留适合当前底稿的原页，供需要沿用用户指定模板时选择。`base_options` 按整稿能覆盖的页数、确认的用途和构图比较各套模板。已有原页足够表达时直接沿用，只有真实缺口才试排排序靠前的组件。
