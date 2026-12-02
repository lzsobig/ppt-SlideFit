# 原页面优先的同稿组件复用

默认先找到能承载内容的完整原页面，再替换文字、图片和受支持的数据。仅当原页缺少确实需要的信息容器、标签或局部图文组件时，才从同一份 PPT 的其他页补充。不要为了使用组件而推翻原页面，也不默认换主题、配色或字体。

## 先想清楚这一页要表达什么

1. 看内容 brief 的听众问题、结论、主证据和转场，再看模板。整页的阅读路径和证据尺寸合适时，直接用原页。流程图解读和两案例并列都可能是图文页，分别用 `composition_pattern`、`page_use` 和实际需要的图框数量向推荐器说明用途。拆成两张子图就按两张数，确保共用图例有位置。
2. 判断页面缺的是一项证据、关系表达，还是一句总结。原页已经说清楚时，留白可以保留。结论、图例和正文避免换三种方式重复同一事实。
3. 按用途选可独立借用的原生对象。流程用有顺序的步骤，对照用共享读法和尺度的并列图，科研结果用足够大的原图与短解读，单个可靠数字才适合数字条。页头、主题和装饰负责保持视觉一致。它们和承载用户材料的部分分开登记。
4. 只登记能独立表达的单元，例如原页的一条总结条或一组原生流程。边框、标题、正文需要共同表达时作为整体入库，仍保留内部可编辑内容。装饰线和孤立文本的结构清单属于库存。查看来源整页和实际槽位后才标为可复用。可写 `use_when` 和 `avoid_when` 说明适用与避用情况。
5. 标出目的页安全区域，保护主图、标题、页脚及已占区域。按推荐结果选择素材，记录它解决哪个缺口，并填入已经核过的内容。多个组件用同一区域时要检查彼此占用，重排之后用 PowerPoint 看阅读顺序、密度和大小。

例如这次 RC 研究，第 5 页的中心是论文方法流程，短导语帮听众理解为什么分三步。第 8 页的中心是两例原曲线，共用图例和一条全曲线指标就能把总体结果与困难算例串起来。它们各自已有合适的视觉，留下的窄空白无需再补卡片。最后看全稿版式变化是否和叙事变化对应。

## 建立可查看的清单

```text
python scripts/render_wps.py sources/template.pptx -o validation/template-wps
python scripts/components.py catalog sources/template.pptx --previews validation/template-wps -o analysis/components.json
```

也可使用 render_powerpoint.py 的预览。新渲染器报告包含实际渲染副本的哈希、画幅及每张图片的哈希；目录只接受与当前模板匹配的预览。不能手工给旧截图补一个新哈希。source_changed_during_render 为 true 时重新确认来源版本。

目录记录每页顶层原生对象、已有组合、图片数量、组内可编辑文字框及原 a:t 片段、字体通道、几何位置、复用限制。组合保持完整，不自动拆散其文字、边框和装饰。嵌套组内单个对象需要先理解父组变换，优先借整个组。

生成的裁图是**带原页背景的上下文裁图**，用于判断风格和内容作用；它不是独立导出或透明组件。原页裁图中还可能包含相邻重叠对象，最终需检查实际借用稿。组件标识如 s06_sh89，来源身份由源文件哈希、页号和 shape ID 共同确定。

## 看预览后标注语义

结构解析不会自动理解“这是三步流程”。模型查看完整原页、组件裁图及实际 XML 槽位后，可写：

```json
{
  "source_sha256": "当前模板的哈希",
  "components": [
    {"component_id": "s06_sh89", "name": "三项并列发现卡组",
     "content_shapes": ["parallel_points"], "item_count": 3,
     "review_note": "已看完整原页及裁图，确认三张平行卡各自有标题与正文，阅读顺序由左到右"}
  ]
}
```

ID 和名称只是示例，不可盲抄。content_shapes 可选 parallel_points/comparison/sequence/single_metric/image_caption/quotation/method/result/equation/citation/other。item_count 表示组件实际承载的观点或项目数量，不能只数图形。不要把装饰图标、页头 logo 或背景纹理认作材料图片位。

```text
python scripts/components.py catalog sources/template.pptx --annotations analysis/component-labels.json -o analysis/components-labeled.json
```

## 按新内容检索

```json
{
  "source_sha256": "当前模板的哈希",
  "material_source": "报告第3章的三项发现",
  "destination_slide": 4,
  "content_shape": "parallel_points",
  "item_count": 3,
  "texts": ["第一项发现", "第二项发现", "第三项发现"]
}
```

```text
python scripts/components.py query analysis/components-labeled.json analysis/component-request.json -o analysis/component-shortlist.json
```

候选仅来自同稿其他页面，要求标签与项目数对应，并检查主题继承是否兼容。文字密度只与原文字量保守比较，不是实际可容纳字数，更不是自动视觉验收。没有标签或没有合适组件时，返回空候选，继续复用完整页、分拆材料或补充真实标注；不能捏造组件。

选择时同时查看目标原页和来源整页，检查目的位置、文字层次、字体、图形边界、遮挡与阅读顺序。多组件组合可在 borrow_objects 列出多个来源对象；借入后仍以目标原页为主，保留其原对象。

## 执行与边界

具体 borrow_objects 接口见 [填充接口](fill-plan.md)。支持同稿顶层文字框、装饰、图片及普通文字/图片组合；所有子对象重新分配 ID，图片关系和内容类型恢复。组内文字可按原子对象 ID 替换，强调片段需对应新内容。可显式平移顶层框，不缩放、改字或移动组内装饰。

来源组件带动画、占位符、动态字段、超链接、复杂连接图或外部依赖时拒绝单独借用。主题继承不同，即使来自同一 PPT 也可能拒绝；优先改用来源完整页。目标页面原有对象及动画保持。此版本不自动重排、避让或重新设计，预览裁图也不会证明位置安全。

执行后必须实际渲染，逐页检查原页和借入组件。原稿及已有输出不覆盖；任何阶段失败都应修正原因，不通过移除保真检查来发布。
