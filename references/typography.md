# 字体与对齐修正

## 判断与选择

先检查实际 a:rPr、a:defRPr、a:endParaRPr，以及 latin/ea/cs 三个字体通道，并解析主题实际使用的字体。主题引用和原模板内嵌子集字体可能不包含新文字；字体名字存在或 PowerPoint 导出成功不代表 WPS 下没有回退。区分原稿有意的字体组合、缺字体导致的回退、替换时继承错误片段三种情况，不能看到混合字体就全部统一。

**优先恢复原字体。** 核对本机真实字体家族及新字符覆盖，缺失时按 [字体资源](font-resources.md) 查本地库、按需安装，再考虑可靠来源下载。装好后刷新渲染程序并重导原稿与替换稿。只有原字体确实不可获得或不适合新内容时，才选择视觉接近且协调的替代，并记录替代原因。安装字体不等于已取得重新分发或嵌入许可。

以模板原有排版为依据，识别封面展示字、页标题、正文、强调词等角色，保留已有搭配和有意的粗细变化。普通正文的基础字体保持连续；强调按新句子语义映射，不能按旧 a:t 的字数或位置机械套用。没有合理强调意图的短语，不要每几个字切换字体。字体选用由内容、模板气质和实际视觉效果决定，不预设统一字体清单、固定数量或固定宋黑/行楷搭配。模板已经协调时只做必要修复。

区分段落水平居中、文本框垂直居中、文字框在装饰框中的位置；只设置 algn 不足以修复全部问题。胶囊、徽标、圆内标签检查横纵居中和留白，正文按阅读需要左对齐。组合对象的局部坐标必须先通过父组变换换算，不能把局部坐标当页面坐标。多行标题和标签检查视觉基线。空段落、旧项目符号和固定行距也会使居中失效。

## 显式修正接口

用户允许局部字号适配时，优先用比例规则而非整框统一 size，以保留原有大小层次：

```json
{"slide": 1, "shape_id": "6", "scale": 0.95, "role": "body"}
```

scale 支持 0.85–1.10，role 为 title/body/caption，默认下限分别为 24/18/12 pt；minimum_size_pt 只能设得更严格。不能与绝对 size 混用。按各 run 原字号同比例调整，保留字体、字重和颜色；已解析的段落默认和结尾字号同步调整，并关闭自动适应以避免 PowerPoint 二次偷偷缩字。未解析到 run 或段落默认字号、字段、公式及上下标会拒绝，不猜主题继承。若原模板已经小于下限，不继续缩小，保留原样检查或换页/拆页。该保护仅适用于新 scale 入口；旧的显式 size 接口保持兼容，不把它当自主缩字的绕过方式。实际投影可读性仍需看图确认。

apply 的原样式保留审计仍保留；修正另存一个阶段，审计明确记录有意改变的字体、段落和局部框。不要在原保真审计里假称字体未改。只列出需要修复的对象。`typography.py` 的一条 shape 规则会将该框内所有文字的 latin/ea/cs 通道统一成所选字体，因此仅适用于本来就应该统一的框；原稿存在有意字体组合的框应定点修改对应 run，保留其他 run 的强调格式，不能直接对整个框调用统一规则。

上述字体统一只在显式提供 `font` 时发生。只修居中、换行或位置时可省略 `font`，保持现有各 run 的字体通道。多栏归属和组坐标修复优先使用 [区域绑定布局流程](layout.md)，不要为了调用修正接口而重新指定一套字体。

```json
{
  "source_sha256": "填充稿的实际sha256",
  "shapes": [
    {"slide": 1, "shape_id": 42, "font": "原模板中已核实可用的实际字体家族", "size": 20,
     "bold": false, "italic": false, "spacing": 0,
     "align": "ctr", "valign": "ctr", "line_spacing": 110,
     "fixed_box": true, "remove_empty_paragraphs": true}
  ]
}
```

`slide` 为输出稿中的 1-based 顺序，`size` 为 pt，`line_spacing` 为百分数。显式指定 font 时同时写入 latin/ea/cs 和段落默认/结尾格式。未声明的粗体、斜体、上下标和字距应保留；只有确认整句需要重置时显式设置 `bold/italic/baseline/spacing`。科研公式、单位上下标不要被普通正文重置覆盖。`remove_bullets`、`remove_empty_paragraphs` 可清理已无语义的旧占位；不得删去字段或有用空白。可选 `margins` 使用 EMU 的 lIns/rIns/tIns/bIns；`box` 使用当前父组的局部整数 x/y/cx/cy，仅用于已确认的排版修正。

```text
python scripts/typography.py exports/filled.pptx analysis/typography-plan.json -o exports/typography-fixed.pptx
python scripts/render_powerpoint.py exports/typography-fixed.pptx -o validation/powerpoint-fixed
python scripts/render_wps.py exports/typography-fixed.pptx -o validation/wps-fixed
```

脚本不改变文字和其他ZIP部件，保留图片、母版、动画和切换，但这些结构保证不等于视觉验收。每次重新导出、逐页查看。用户使用 WPS 且本机可自动化时，用 WPS 辅助核对字体与换行；不可用时写明未验证。WPS 渲染器只打开临时只读副本，恢复应用安全设置，不关闭已有用户演示文稿。两端静态导出均不能证明动画播放已测试。
