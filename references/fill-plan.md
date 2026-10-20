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
- node_texts 用于富文本，数量必须与 objects[].text_nodes 完全一致。用原片段位置表达重点，空片段可用空字符串。不会重建 runs 或修改其属性。
- a:br 是原有手动换行，node_texts 不删除它。段落格式、项目符号、语言和超链接等属性默认保留；如旧超链接语义不再合适，必须单独处理并验证。
- 动态字段不按普通文字替换。不要用 node_texts 改页码字段；选择合适原框或使用 PowerPoint 的明确编辑流程。
- 空白框不自动创建新字体层级，优先复用模板中的有字文本框。不能用已有背景图片上的烘焙文字充当可编辑文字框。

## 图片

image_edits 仅支持带 embed 的普通 p:pic；形状 ID 必填。路径相对计划文件，支持绝对路径。图片转为独立 PNG 媒体并创建独立 relationship，保留原 blipFill、srcRect、xfrm、蒙版与边框。新照片按原底图像素比例裁剪，再沿用原裁剪，因此需查看最终裁剪；crop_center 在 0 到 1 之间。

不自动修改链接图片、SVG alternate representation、动态 GIF、视频、填充在形状里的图片或不可解码的 EMF/WMF 底图。遇到这些情况要说明并使用已验证的 PowerPoint 编辑方法。

## 同模板对象复用

borrow_objects 从同一源 PPT 的指定页复制顶层 p:sp 或 p:pic，保留原坐标和原样式，分配新的对象 ID，必要时映射图片关系。可以同时提供 text/node_texts。目的页必须有空余位置且与原对象坐标匹配；不能自动避让或缩放，因此先选完整页通常更好。带 p:ph 的占位符依赖来源版式，禁止单独借用，应复制完整页面。

不支持带超链接的对象、组合对象、连接线、图表和 SmartArt 的单对象借用；这些优先复制完整页面。借用对象不复制来源页动画，新页原有动画保持不变，需要新动画时另行明确处理。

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
