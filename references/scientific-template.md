# 科研 PPT：保持模板的证据表达

用于论文汇报、组会、研究方法、实验结果、答辩等任务。模板复用和原生编辑仍是主路线，不因为“科研”就切换配色、重做所有页面或把整页生成成图片。

## 从材料组织到模板匹配

先判断这是自己的研究、他人论文解读、综述还是研究计划，明确报告时长与听众。提炼研究问题、方法、主要结果、机制或解释、局限和后续工作；以材料本身支持的论证顺序为准，不强行套固定页数。

每个结果单元记录原文页码/章节、图表号或数据文件、要表达的结论，以及能够支持的范围。新稿标题应表达该页要证明的具体问题或结论。区分“作者报告”“我们的分析”“尚未验证的设想”，不能把相关性写成因果，也不能把计划写成成果。术语、缩写、模型名、材料名、单位和样本量全稿一致。

## 科研调研与证据梳理

直接读本机 `scientific-slides/SKILL.md` 的 Integration with Other Skills 中 Research Lookup 原文来做科研调研，再用 [蓝白科研 Skill · outline.md 原文](https://raw.githubusercontent.com/dminghao12-dotcom/bluewhite-ppt-skills/50ebd9584e261081dc7ac2e35eaa0a9bf4e46a30/research-ppt-skill/references/outline.md) 第一至第三节的原始提示词及表格来列大纲。用当前会话读取用户材料并执行提示词。用户给定模板时，页型候选从该模板的实际原页取得，由 SlideFit 完成选页和原生填充。

用已有 `evidence-manifest.json` 和逐页 `evidence_basis` 对应关键结论及证据。每组定量比较核对指标、对象、单位、样本量、数据划分、对照基准和适用条件；原研究结果、本任务的核算或解释、外部文献分别写清。只在比较口径相容时直接对照数值。有更贴切的证据或发现口径有冲突时，改标题、页序或比较方式。

大纲定好后，优先把研究内容放入模板已有的合适整页：方法对应流程页、实验设计对应结构图文页、结果对应大图/图表页、对照对应比较页。局部不足时再用同稿组件；科研的 method/result/equation 标签同样需要看预览后确认，不能按单个词自动分类。

## 排版前先顺讲一遍

给各页的 content brief 消息增加 `narrative`，记下 `question`（听众此时想知道什么）、`answer`（这一页能回答什么）、`evidence_basis`（支撑回答的图表、数据、来源和口径）、`transition`（自然引出的下一问，尾页写怎样收束）。沿着最终页序只讲这些要点一遍。能进一页就进一页：除封面、章节与致谢外，正文页应尽量同屏闭合“主图或数据表 + 关键量化差值与口径 + 机理或适用边界”，避免“上一页放图、下一页写解读”或“整页只有两张曲线图配两行短注”；必要时先合并重复页或补关键证据，再开始排版。

方法页先让听众理解要解决的困难，再给术语和流程。结果页要有能回答主问题的总体结果，代表案例用来解释结果或适用边界。总体指标与案例来自不同数据集时，把各自口径放在同页。精修后同步更新这几项，避免交付版和内容审计各说一套。

把蓝白大纲原文的图位净尺寸与宽高比直接填入现有 `min_picture_frame_pt` 和 `main_image_aspect_ratio`，再按 [蓝白 P04](research-info-style.md) 的实际图文关系完成同尺度实渲。

## 行动标题与页面对象

科研页面标题应是该页证据能够支持的结论句，不写“结果分析”“方法介绍”“讨论”等栏目名。弱标题是“产量结果”，可辩护标题是“处理组产量提高 23%，但单点试验仍限制外推”。标题不能夸大样本、因果或适用范围。

每个科研页面在 `analysis/content-brief.json` 中记录：

```json
{
  "id": "yield-result",
  "kind": "chart",
  "role": "result",
  "title": "处理组产量提高 23%，但单点试验仍限制外推",
  "so_what": "该结果支持扩大试验，但尚不足以宣称区域普遍增产",
  "source": "sources/paper.pdf 第 8 页 Fig. 3",
  "evidence_ids": ["fig3-yield"],
  "layout_family": "result",
  "layout_variant": "result-evidence-v1",
  "narrative_job": "展示主要产量证据并明确外推边界",
  "expected_objects": ["title", "main-figure", "caption", "source", "so-what"],
  "design_commitments": [
    {
      "id": "preserve-fig3",
      "statement": "Fig. 3 使用论文原图，不重绘曲线和面板",
      "object_ids": ["main-figure", "caption"],
      "acceptance_check": "原图完整、图注可定位、裁切未丢失坐标轴或图例"
    }
  ]
}
```

`design_commitments[].object_ids` 必须来自 `expected_objects`。`so_what` 不能超出证据支持范围；如果无法写出可辩护的 SO WHAT，先补证据或改写标题。

科研汇报/答辩标题实操规范：序号使用中文大数字（`一、二、三、四、`）或沿用原模板学术层级，不强加 `01`/`04` 装饰性两位数字前缀；标题色彩取模板强调色、校徽/院徽或主图同系沉稳深色，与下方卡片/正文拉开区分；数字、英文与变量下标走 `Times New Roman`，中文保持统一清晰家族并注意将母版继承的宽字距收紧为 `spc="0"`。

高密度科研版式（16 种页型 `P01`–`P16`、顶部一句话核心结论 + 底部结论收束条）、文献精读与 Word 讲稿导出见 [蓝白高密度科研版式](research-info-style.md) 与 [文献精读与讲稿导出](paper-close-reading.md)。

## 证据 manifest

正式科研稿使用 `analysis/evidence-manifest.json` 记录原图和数据的来源。资产路径相对 manifest 文件。

```json
{
  "items": [
    {
      "id": "fig3-yield",
      "kind": "figure",
      "source": "sources/paper.pdf",
      "source_page": 8,
      "figure": "Fig. 3",
      "asset": "figures/fig3-yield.png",
      "asset_sha256": "64位小写SHA256",
      "crop": [0.08, 0.12, 0.84, 0.72],
      "panels": ["a", "b", "c"],
      "supports": ["处理组产量提高 23%"],
      "limitations": ["单点试验，样本量有限"],
      "redrawn": false
    }
  ]
}
```

- `crop` 为 `[x, y, width, height]`，取值在 0-1 之间，裁切后必须保留坐标轴、图例、单位、误差条、比例尺和必要面板。
- `asset_sha256` 证明资产与制作时一致，不证明图被完整裁取或科学解释正确。仍要查看完整 PDF 页与最终成稿。
- `redrawn: true` 的科研原图不通过。只有用户明确要求且有源数据核对时，才可另做改绘版并保留原图对照。
- `kind: figure` 必须有非空 `figure` 标识；所有 figure/table/image/screenshot 资产必须显式填写布尔值 `redrawn`，原图填写 `false`，不能省略。多面板图还要记录 `panels` 并人工核对，单面板可省略；脚本不自动识别面板。
- 结果页的 `chart` 和 `table` 必须有 `evidence_ids`。没有证据 ID 的定量结论不能进入正式稿。
- 论文原图是独立图片，内部文字和曲线不承诺可编辑；标题、正文、图注、来源和新增标注保持原生对象。

## 图、表和公式

- 上下双子图按版式选用其一：左图右解读宽框优先用 `python scripts/workbench.py trim-margins 原图.png --out analysis/panels --restack-horizontal`（生成 `*_horiz.png`，顶部只保留一份居中共享图例 + 左右并排，原地放回 `P04` 等宽图位）；独立双栏对比页才用 `--split-panels`（生成 `_p1`/`_p2`，共用图例默认复制到双图，`--separate-legend` 则单独输出）；批量组稿前也可用 `--auto-layout auto --target-ratio 1.7` 自动去白边，并在竖图进宽框且存在安全白带时自动横拼、无安全白带时保留原图并提示改用窄竖框。确认分割带没裁掉坐标、单位或面板标签；没有合格白带时不切，改用窄竖框。保留用户模板，蓝白高密度版式只按需借用。

- 从原论文或用户资料提取真实图表，记录来源、页码、图号、面板含义和裁切范围。保留坐标、图例、单位、误差条、比例尺和必要面板标签，检查裁剪后是否改变结论。多面板拆分时保留对应关系；无法辨认的标签先回原图核对。
- 原图是图片就明确其图片属性；不要把可移动的图片说成可编辑图表。用户提供了原始数据、图表结构又受支持时，可填原生图表；仅有截图不能凭视觉猜数重建。
- 有源数据且模板支持时优先更新原生图表和表格，保留类别、系列、单位、精度和来源。原生图表能编辑不等于数据已被核对；图表缓存、嵌入工作簿和页面显示必须一致。
- 公式优先保留模板已有的原生公式，并核对上下标、希腊字母、矩阵和特殊符号。工具没有验证过 OMML 创建/修改时，不宣称支持；可借助已安装的数学工具准备公式，再用明确方式置入原框。图片/SVG 公式需如实标记其编辑限制。
- typography.py 不应对数学文字框整体归零 baseline 或移除斜体。数字和变量的上下标是语义，字体美化不能破坏它们。只修改有证据需要修正的 run，核实符号字体覆盖。
- 图注与引用使用模板中清晰可读的脚注框或短引用框。仅在引用他人论文图表或外部数据时才在页面标注简短出处；**本人研究成果的演讲与答辩 PPT 画面上不要打印“来源：稿件 §x.x · 图 x”等内部溯源字样**（内部溯源信息留在 `evidence-manifest.json` 或备注中）。至少能定位到论文/数据来源，不编造 DOI、作者、年份或实验数值。没有合适引用位置时，在材料规划阶段解决，不把脚注塞得无法阅读。

## 验收

先运行 profile 审计：

```text
python scripts/profile.py analysis/content-brief.json --evidence analysis/evidence-manifest.json --design analysis/design-brief.json -o analysis/profile-audit.json
```

再执行模板分析和填充。除通用保真、字体、对齐、溢出检查外，逐页核对：

- 标题是否是可被本页证据支持的结论，`so_what` 是否超出证据范围。
- 结果图表是否有 evidence ID，资产哈希、页码、图号、裁切和面板是否一致。
- 原图是否完整，坐标、图例、单位、样本量、误差条和比例尺是否保留。
- 原生图表、表格和公式是否实际可编辑，显示值与底层数据是否一致。
- 引用是否可定位，作者、年份、DOI 和图号是否与来源一致。
- `expected_objects` 和 `design_commitments` 是否在成稿中存在并可验收。
- 信息密度是否满足充要性：正文页无单要点空页或“纯双大图 + 极短图注”的低密度页，同一论证的主图、量化差值、口径与边界尽量同屏闭合并保持投屏可读。

实际静态渲染无法验证公式对象编辑、动画播放或完整演讲时长；对应验证未做时直接说明。

## 借鉴边界

参考 ScholarFlow 的原图硬指标、哈希与裁切追溯，scientific-slides 对“定量结果和精确公式适用可编辑幻灯片”的区分，nature-paper2ppt 的证据主线，以及 ppt-master 的原生图表、表格和公式边界。未复制源码，不要求额外模型 API、整套科研环境或统一 Nature 风格。完整生成流程不自动叠加到本 skill；科研任务仍以用户模板、具体材料和实际验证为准。
