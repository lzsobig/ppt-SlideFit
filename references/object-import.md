# 跨模板原生对象导入

按每页要表达的判断选择原生文字、组合或表格。一份计划可指定多个供体，分别保留来源页号和对象 ID。标题、导航、证据图与讲述关系已经合适的页面可沿用。

## 安装和检测

无外部部件依赖的普通形状、组合和表格直接写入原生对象。带图片关系的兼容对象使用可选后端，`python scripts/workbench.py doctor` 会显示安装状态。在 `backends/automizer` 安装：

```text
npm ci --ignore-scripts --no-audit --no-fund
```

可选后端需要 Node.js 20+。

## 输入合同

先 analyze 目标稿和来源模板，确认原生对象 ID、名称、位置及主题。编写 `analysis/object-import-plan.json`：

```json
{
  "source_sha256": "目标稿的当前 SHA256",
  "imports": [
    {
      "from_pptx": "../sources/another-template.pptx",
      "source_sha256": "来源模板的当前 SHA256",
      "source_slide": 3,
      "shape_id": "7",
      "destination_slide": 4,
      "purpose": "目标页底部留白 使用另一份兼容模板的原有说明标签",
      "text": "我们的说明"
    }
  ]
}
```

text/node_texts 可选，沿用核心富文本替换规则，不能同时把组合对象当作普通文字框替换。路径相对计划文件。来源与目标页号均为界面中的 1 起始顺序，适配器会转换成后端使用的实际 slideN.xml 编号，不要求用户手动改对象名称。

```text
python scripts/workbench.py import-objects exports/filled.pptx analysis/object-import-plan.json -o exports/with-imported-objects.pptx
python scripts/render_powerpoint.py exports/with-imported-objects.pptx -o validation/imported
```

## 怎样保留原稿

逐项检查样式、几何和关系，写入对象及必需的图片资源，重新分配对象 ID。通过 `remove_shapes: ["41"]` 显式替换目标页的旧对象，配合 `position_emu` 和 `protect_shape_ids` 检查保护对象和边界。验收回执 `.imports.json` 记录新对象 ID、移除的 ID 和输出哈希。

原坐标和尺寸默认保留。用 `position_emu: {"x": 6000000, "y": 4800000}` 定位，页重排时按成稿页号填写。`registered_component` 绑定已审核的供体修订，用 `props` 回填注册文字槽。显式样式导入还可用 `shape_styles` 按供体文字对象 ID 指定 `size`、`text_rgb`、`spacing`、`align` 或局部 `box`。

## 借用可编辑表格

- 从注册库选表时，使用 `registry.py discover`，请求写明 `content_shape`、`item_count`、`table_grid: [行数, 列数]`、`region_pt` 与目标保护对象。`table_layout` 可预先提供 `column_widths_emu` 和 `row_heights_emu`，让检索按实际使用尺寸判断能否放下。查看候选预览，取 `plan_hint` 填入导入计划。
- 在导入项的 `table.cells` 里回填，例如 `{"row": 1, "col": 2, "text": "95.0%", "font_size_pt": 18, "align": "ctr"}`。下标从 0 开始。保留合并结构，合并的单元格从左上锚点填入。需保留分段强调时用 `node_texts`。旧表内有文字的单元格都需填充，明确照搬时用 `retain_source_cells: true`。
- 跨主题表格需要各单元格的填充、四边框、文字颜色、字号和字体可明确解析。此时使用无样式网格底板承载原表的局部样式，避免套上目标稿的默认表样式。自定义样式在同继承环境且定义一致时可保留。最后在 PowerPoint 检查表头、数据、列宽、行高和可编辑性。

## 当前支持与边界

- 支持兼容主题下的顶层普通文字/装饰形状、图片、组合文字与图片，保持原生可编辑对象。
- 默认要求同画幅及一致的有效主题、母版文字、颜色映射和默认文字样式。含嵌入字体的来源模板走完整页路径。
- 跨主题可用 `style_policy: "explicit_native"`。若供体依赖主题色或主题字体，再加 `materialize_styles: true`，可指定 `latin_font`、`ea_font`、`default_text_rgb`。检索在 `allow_explicit_native: true` 时可通过 `materialize_options` 提前试解析相同选项。
- 用 `fill_colors: {"2D72D2": "31567E"}` 或 `line_colors` 映射对象范围内的显式 RGB 填充或描边。组内文字通过注册参数或 `child_replacements` 绑定。
- 检索和导入回执的 `style_compatibility` 列出对象的显式填充、字体、字重、线宽、形状预设、圆角调整值、阴影和内边距，以及需要看图比对的属性。当前页缺少有色形状填充时参考整稿。有明确原生主色冲突时，导入前先做颜色映射、换供体，或用 `style_review` 写明保留第二强调色的表达用途。实际预览仍需核对继承样式、文字对比度和组件与主内容的关系。
- 来源对象若有动画、占位符、超链接或外部连接，不自动导入。来源页其他对象的动画不会复制；目标稿的已有动画保留。静态结构检查不等于实际播放测试。
- 组合内连接线如无法通过样式校验，不发布输出；普通连接线、图表、SmartArt、视频、音频和 OLE 对象暂不走单对象导入，优先整页路线。
- 需要可选后端时，对象名须唯一且部件名为标准 `slideN.xml`。资源无法安全映射时明确失败。

pptx-automizer 官方并不保证动画保真，这也是这里只将其作为暂存对象导入器的原因。许可证为 MIT，安装包内保留原许可证，版本与依赖由 lockfile 固定。
