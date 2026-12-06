# 兼容对象导入：pptx-automizer 补充后端

用于本次模板缺少某个文字框、装饰、图片或原生组合对象，而指定的另一份模板恰好有合适对象。优先完整页复用；不默认替换现有原生填充和组页引擎。

## 安装和检测

`python scripts/workbench.py doctor` 显示可选后端状态。此环境已安装 pptx-automizer 0.9.4。重新安装时在 `backends/automizer` 下运行：

```text
npm ci --ignore-scripts --no-audit --no-fund
```

需要 Node.js 20+。核心文字/图片填充不依赖 Node；此后端缺失时，继续使用核心能力并明确说明对象导入不可用。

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
python scripts/import_objects.py exports/filled.pptx analysis/object-import-plan.json -o exports/with-imported-objects.pptx
python scripts/render_powerpoint.py exports/with-imported-objects.pptx -o validation/imported
```

## 怎样保留原稿

1. 后端在独立临时目录导入对象，原稿不经 pptx-automizer 整体重建。
2. 检查导入对象的样式和几何信息；只把选中对象及其图片资源写回原稿副本，重映射对象 ID 和图片关系。
3. 检查原有对象文字、样式、动画和切换未变；校验后输出新文件与 `.imports.json`。
4. 在实际 PowerPoint 预览中检查原位置是否合适、有无遮挡、颜色字体及图片裁剪是否一致。

原坐标和尺寸默认保留。需要平移时，在导入项内填写 `position_emu: {"x": 6000000, "y": 4800000}` 和目标页 `protect_shape_ids`。执行时复核原生尺寸、页面边界、保护对象及本次已放置的组件。组合内部坐标保持原样。由库检索返回的 `registered_component` 同时校验来源注册修订，配合 schema 的 `props` 填写原有可编辑文字。先核对实际目标页号，页重排时以成稿顺序为准。

## 当前支持与边界

- 支持兼容主题下的顶层普通文字/装饰形状、图片、组合文字与图片，保持原生可编辑对象。
- 默认要求同画幅及一致的有效主题、母版文字、颜色映射和默认文字样式。含嵌入字体的来源模板走完整页路径。
- 需要跨继承环境时，可检索 `allow_explicit_native: true`，或写 `style_policy: "explicit_native"`。该路径只接收自行声明填充、字体、文字颜色和字号的普通形状与组，复核原生尺寸、留白和保护范围。组内文字可通过注册参数或 `child_replacements` 精确绑定。
- 若合适的供体对象依赖主题色或主题字体，可在该导入项加 `materialize_styles: true`，按供体颜色映射解析，并可指定 `latin_font` 与 `ea_font`。这不会修改供体原稿；复杂继承及动画等限制仍适用。导入后用 PowerPoint 核对颜色、字体和文字可编辑性。
- 同一继承环境或显式样式导入都可用 `fill_colors: {"2D72D2": "31567E"}` 替换所选原生形状内的显式 RGB 填充。保留原生文字、线条和其他对象。
- 检索和导入回执的 `style_compatibility` 列出对象的显式填充、字体、字重、线宽、形状预设、圆角调整值、阴影和内边距，以及需要看图比对的属性。当前页缺少有色形状填充时参考整稿。有明确原生主色冲突时，导入前先做颜色映射、换供体，或用 `style_review` 写明保留第二强调色的表达用途。实际预览仍需核对继承样式、文字对比度和组件与主内容的关系。
- 来源对象若有动画、占位符、超链接或外部连接，不自动导入。来源页其他对象的动画不会复制；目标稿的已有动画保留。静态结构检查不等于实际播放测试。
- 组合内连接线如无法通过样式校验，不发布输出；普通连接线、图表、SmartArt、视频、音频和 OLE 对象暂不走单对象导入，优先整页路线。
- 来源对象名不唯一、非标准 slideN.xml 名称或资源无法安全映射时明确失败，不忽略错误继续交付。

pptx-automizer 官方并不保证动画保真，这也是这里只将其作为暂存对象导入器的原因。许可证为 MIT，安装包内保留原许可证，版本与依赖由 lockfile 固定。
