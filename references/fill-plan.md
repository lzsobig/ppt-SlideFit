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

## 图片

image_edits 仅支持带 embed 的普通 p:pic；形状 ID 必填。路径相对计划文件，支持绝对路径。图片转为独立 PNG 媒体并创建独立 relationship，保留原 blipFill、srcRect、xfrm、蒙版与边框。新照片按原底图像素比例裁剪，再沿用原裁剪，因此需查看最终裁剪；crop_center 在 0 到 1 之间。

不自动修改链接图片、SVG alternate representation、动态 GIF、视频、填充在形状里的图片或不可解码的 EMF/WMF 底图。遇到这些情况要说明并使用已验证的 PowerPoint 编辑方法。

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

apply 默认保留 transition 和 notes；不接受新 notes/speaker_notes 或修改 transition。本 skill 不提供强制绕过保真检查的选项。
