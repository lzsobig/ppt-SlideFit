# 填充接口

分析文件提供 source_sha256、slides[].slide_index、slots、objects、tables 和 charts。对象 shape_id 在来源页内稳定；slot_id 格式为 s01_sh2。计划针对来源页的 ID，输出页按 slides 数组排列，可重复使用同一来源页。

```json
{
  "source_sha256": "从当前 analyze 结果原样复制",
  "slides": [
    {
      "source_slide": 1,
      "purpose": "封面：原大标题适合项目名",
      "replacements": [
        {"shape_id": "2", "text": "我们的项目名称"},
        {"shape_id": "3", "node_texts": ["普通前半句", "重点结论", "普通后半句"]}
      ],
      "image_edits": [
        {"shape_id": "5", "path": "../sources/project-photo.jpg", "crop_center": [0.5, 0.4]}
      ],
      "borrow_objects": [
        {"source_slide": 3, "shape_id": "7", "text": "模板已有的补充文字框"}
      ]
    }
  ]
}
```

上例 ID 仅示意，必须使用实际分析结果，不得盲抄。

## 文字

- text 适用于每个有效段落只有一个原生 a:t 的文本框；用换行分隔段落，段落数必须与原框一致，原空白间隔段落保留。
- node_texts 用于富文本，数量必须与 objects[].text_nodes 完全一致，包括空 a:t。先理解原字体与强调层次，再把新内容的语义重点对应到适合的片段，不能机械按原片段字数切句。空片段可用空字符串。不会重建 runs 或修改其属性。
- a:br 是原有手动换行，node_texts 不删除它。段落格式、项目符号、语言和超链接等属性默认保留；如旧超链接语义不再合适，必须单独处理并验证。
- 动态字段不按普通文字替换。不要用 node_texts 改页码字段；选择合适原框或使用 PowerPoint 的明确编辑流程。
- 空白框不自动创建新字体层级，优先复用模板中的有字文本框。不能用已有背景图片上的烘焙文字充当可编辑文字框。

## 整稿一致性

原生填充计划的可选 `consistency` 可同时设置：

- `navigation: {labels: [...], active_by_slide: [...]}`：`labels` 按最终章节顺序设置，数量须与所选页已有导航槽一致。`active_by_slide` 对每个输出页从零编号，封面或过渡页用 `null` 跳过；若模板有唯一可识别的独立高亮标记，也随章节移动。
- `brand: [{fingerprint, image, image_sha256}]`：按画像的重复徽标指纹选择，或用 `targets: [{slide, shape_id}]` 精确指定单页（页码从 1 开始，按输出顺序）。图片路径相对计划文件；可选 `pages` 限定生效页。可将纯矢量徽标等框替换为原生图片；含可编辑文字、链接、嵌套图表或动画的组不作自动替换。
- `typography: {latin_font: "Times New Roman", ea_font: "Microsoft YaHei"}`：显式使用静态字体并将有效字距 `spc >= 150` 清零，不把文字转为图片，也不覆盖模板的原始色阶。仅需修正低对比色时，增加 `color_overrides: [{slide: 7, shape_id: "52", rgb: "465B6B"}]` 精确设置。

回读会验证导航词条与高亮位置、徽标媒体与边框以及文字的有效字体和颜色。`workbench.py audit-deck` 的 `--academic` 可把内部注脚和占位符当作错误，并巡检连续页导航、长标题字距、可变字体粗体以及欠缺定量解读或信息偏少的页面。视觉可读性仍以实际 PowerPoint 全页渲染为准。

## 图片

`image_edits` 可替换带内嵌图片的普通 `p:pic`，也可替换 `p:sp/p:spPr/a:blipFill` 形状填充。用 `analyze` 返回的 `shape_id` 或 `slot_id` 定位，显示名称和编号可能不同。`image_fill_kind` 标明是普通图片还是形状填充。路径相对计划文件，支持绝对路径。每次换图使用独立的媒体关系，形状、圆角、描边、投影和倒影保持原样。

- `fit: "cover"` 默认铺满。普通图片继续沿用原素材尺寸和原裁剪。形状填充按原框宽高比等比裁图，`crop_center` 支持两个 0 到 1 的焦点坐标。
- `fit: "contain"` 完整保留图像，适合科研图。矩形和圆角矩形形状均可用，普通图片用原有矩形框。可选 `pad_color: "transparent"` 或 `"#FFFFFF"`。圆角仍由原框决定，实际图题、轴线和比例尺须看渲染复核。
- `fit: "stretch"` 显式按框比例拉伸，科研证据图使用 `contain`。等比填充遇到非等比缩放的父组时，改用合适的框。
- 链接图、SVG 备用表示、平铺填充、动图和无法解码的矢量底图交给 PowerPoint 手工处理。自定义几何的形状填充需手工处理。

## 同模板对象复用

borrow_objects 从同一源 PPT 的指定页复制顶层 p:sp、p:pic 或普通文字/图片 p:grpSp，默认保留原坐标和原样式，对所有组内对象分配新 ID，并映射图片关系与内容类型。普通文字框可直接提供 text/node_texts；组合文字按来源子对象 ID 在 replacements 中列出，ID 在复制前匹配：

```json
{
  "source_slide": 6,
  "shape_id": "89",
  "position_emu": {"x": 4654528, "y": 5303520},
  "replacements": [{"shape_id": "97", "text": "补充说明"}]
}
```

position_emu 可选，单位为页面 EMU（1英寸=914400），只能指定非负整数 x/y 平移顶层框，不缩放；组内坐标与相对布局保留。超出页面或旋转对象的平移会拒绝。目的页必须有合适留白，不自动避让，因此先选完整页通常更好。来源与目标还须有兼容的主题、颜色映射和母版文字继承，同一 PPT 也不保证每页都能互借。

借入组件还可提供 `image_edits`，结构与普通换图相同，shape_id 使用来源组内图片的原 ID，图片路径相对填充计划。所有图片先按新 ID/关系映射，再更换独立资源，不污染同组件的另一次复用。可选 `image_sha256` 绑定实际读取的图片字节；由注册表生成的计划会自动添加该校验。

注册表生成的计划带 registry_binding，执行前会核对缓存修订、计划及替换图片。不要手工改该计划来绕过错误，修改 bindings 后重新生成。旧的未绑定填充计划接口继续可用，见 [注册表](registry.md)。

带占位符、动态字段、超链接、动画、复杂连接线、图表、SmartArt 或外部依赖的组件不走此接口，优先复制完整页面。动画检查包含组内子对象；不能复制静态外观后假称动画已保留。目标页原有动画保持，新增组件的播放效果需单独验证。组件预览、语义标签及候选检索见 [同稿组件复用](components.md)。

## 表格和图表

table_edits 与 chart_edits 使用固定的上游结构，填在每个 slides 项中：

```json
{
  "source_slide": 2,
  "table_edits": [{"table_id": "s02_tbl4", "cells": [{"row": 0, "col": 0, "text": "新指标"}]}],
  "chart_edits": [{"chart_id": "s02_ch6", "categories": ["甲", "乙"], "series": [{"name": "结果", "values": [12, 18]}]}]
}
```

表格单元格替换仅用于普通单一格式单元格；富文本单元格默认拒绝处理，不能声称强调格式已保留。保持行列与合并结构，只改合并锚点。图表仅操作分析标记为可安全编辑的类别/数值经典图表，散点、气泡、ChartEx 和组合图表不自动替换。底层缓存和嵌入工作簿必须一致，检查实际图表与数据。

## 演讲者备注、跳转和回读

- `slides[].notes` 省略时保留原备注。非空字符串按输出页写入原生备注，空字符串清除对应页原备注。每个复制页独立。
- 保留模板切换。当前页里的原生页内链接按最终页序重绑。旧目标被省略或复制时，用输出页的 `slide_links` 指定关系 ID 与最终页号，例如 `{"rId5": 3}`，用 `{"rId5": null}` 移除。无法唯一确定时填充会报出页号和关系 ID。
- `workbench.py readback final.pptx --plan fill-plan.json --template template.pptx --stale-term "旧项目名" -o readback.json` 核对成稿与计划，并报告常见占位词及指定旧词的页码和对象 ID。回读与 PowerPoint 逐页视觉验收分别执行。
## 多栏与组内对象的填充前置检查

复杂页面先用 `layout.py analyze` 找到真实对象，再用 [布局标注](layout.md) 标出各栏目、原生对象 ID 和保护对象。将独立确认过的标注以 `binding_annotations: {"path":"regions.json","sha256":"..."}` 加进计划根节点，也可加进 storyboard 根节点。每张使用对应源页的计划页填写 `binding_review`，例如 `{"replacements:1":"method-title","replacements:2":"method-body","image_edits:1":"curve"}`。编辑列表按一开始编号。组内槽可在标注填 `shape_path`，记录从顶层组到目标的 ID 顺序。

```text
python scripts/workbench.py check-bindings sources/template.pptx analysis/fill-plan.json -o validation/bindings.json
```

apply 会重验来源、ID、重复目标及标注绑定。带标注的目标须与审阅过的栏目、对象类型、保护范围及幻灯片坐标一致。普通换字可走结构校验；复杂页的栏目语义需由实际看过原页的人或模型确认。
