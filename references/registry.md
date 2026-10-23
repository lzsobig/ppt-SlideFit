# 本地模板库与组件参数注册表

先选完整原页，确需补组件时再查询本注册表。它复用模板已有的原生对象，不是新的绘图引擎、主题替换器或 MCP 服务。

## 安装与入库

```text
python -m pip install -r scripts/requirements-registry.txt
python scripts/render_wps.py sources/template.pptx -o validation/template-wps
python scripts/registry.py ingest sources/template.pptx --previews validation/template-wps --annotations analysis/component-labels.json
```

默认库为 `%LOCALAPPDATA%\ppt-SlideFit\library`；非 Windows 默认放用户本地数据目录。需要项目内试验库时，**在子命令前**指定 `--library .work/library`。输入应是用户明确提供的文件，不扫描全盘。

入库存储完整原稿副本、解析结果、页面预览、组件上下文裁图、标注及注册信息。模板以完整 SHA256 标识；同一文件改名或移动不会重复存原稿。重复相同入库使用已有解析，不重跑分析。

每个模板保留不可变的注册修订版本，active 指针原子切换。操作系统锁保护并发入库；进程退出会释放锁，不依赖残留文件的时间戳判断活跃状态。损坏的来源、预览或注册信息会明确报错，不通过覆盖来掩盖损坏。

已有 components.v1 清单可用 `--catalog analysis/components-labeled.json` 重新入库，和 `--annotations` 二选一；只沿用其中的人工/模型语义标注，原生槽位仍从模板重新核实。标为已审阅的注册需要有效的哈希绑定页面预览；无标注可先建立库存，但不会自动推荐未理解的对象。

原文件移动后直接使用入库返回的 template_id；后续填充从缓存原稿执行，不依赖原文件路径。缓存只在本机，不能把用户模板、截图或标注提交到 GitHub。

## 槽位标注与真实变体

语义标注沿用 [组件目录](components.md) 的 source_sha256、component_id、name、content_shapes、item_count 和 review_note，可增加 description、tags、slots 和 variants：

```json
{
  "component_id": "s02_sh2",
  "name": "图文结果卡",
  "description": "短标题、结论和一张证据图",
  "content_shapes": ["result", "image_caption"],
  "item_count": 1,
  "review_note": "看过完整原页及组件裁图，确认阅读顺序与槽位作用",
  "tags": ["结果", "图文"],
  "slots": {
    "text_4": {"name": "结果标题", "role": "title"},
    "text_7": {"role": "decoration", "static": true, "reason": "模板品牌说明，保持不变"}
  },
  "variants": [{"name": "compact", "component_id": "s03_sh2", "description": "同稿已有的窄版卡片"}]
}
```

这只是 annotations.components 中的一项；ID 必须来自真实分析。slots 的键为 `text_<原shape_id>` 或 `image_<原shape_id>`，不是新建框。role 可选 title/body/caption/number/citation/image/decoration/content，仅描述用途，不自动换字体或配色。

未声明 static 的内容槽默认必填；static=true 必须给出 reason，并从可填参数中排除。没有说清楚的旧数字、姓名和项目结论不能默认当装饰保留。空富文本片段也必须保留位置。

特别区分“材料图片框”和“用图片绘制的装饰”：有些漂亮组件的边框、渐变底板本身就是 p:pic。看过原页后，将这类原装饰图片显式标为 static，并记录原因；不能要求 AI 把底板换成材料照片，也不能自动把所有图片认作装饰。

变体只能指向同模板另一份已标注、可复用且内容类型/条目数相符的真实组件。它不会生成新的紧凑布局；选用变体后，以该变体返回的槽位 schema 填写 props。

## 查询与 schema

```text
python scripts/registry.py list
python scripts/registry.py list TEMPLATE_ID
python scripts/registry.py search TEMPLATE_ID --content-shape result --item-count 1 --destination-slide 1
python scripts/registry.py search TEMPLATE_ID --query "图文 结果"
python scripts/registry.py schema TEMPLATE_ID s02_sh2
python scripts/registry.py schema TEMPLATE_ID s02_sh2 --variant compact
```

无 template_id 的 list 列出模板；有 template_id 时列出完整组件库存和审阅状态。search 仅返回已审阅且可复用的组件，支持名称/描述/标签关键词、内容类型和条目数。给出 destination-slide 时还检查不同页面之间的主题继承兼容性。仍由模型看原页和目的页作最终决定，不能把关键词命中当成视觉语义理解。

schema 返回 registry_sha256、实际组件 ID、全部槽位描述及 parameters（JSON Schema 2020-12）。普通文字槽为字符串，段落数保持；富文本槽为 `{ "node_texts": ["普通", "强调", ""] }`，片段数量固定。图片槽为 `{ "path": "../sources/new-photo.png", "crop_center": [0.5, 0.5] }`。不支持安全换图的图片必须明确保留为静态，或换组件；不会假称其可编辑。

## 生成与执行计划

```json
{
  "registry_sha256": "schema返回的当前注册表哈希",
  "material_source": "用户报告第3章与图3-2",
  "slides": [{
    "source_slide": 1,
    "purpose": "保持原页，在留白处补充结果卡",
    "components": [{
      "component_id": "s02_sh2",
      "position_emu": {"x": 5486400, "y": 1828800},
      "props": {
        "text_4": {"node_texts": ["新的", "发现", ""]},
        "text_5": "新的结论",
        "image_6": {"path": "../sources/new-photo.png"}
      }
    }]
  }]
}
```

```text
python scripts/registry.py plan TEMPLATE_ID analysis/bindings.json -o analysis/registered-fill-plan.json
python scripts/workbench.py apply CACHED_SOURCE_PPTX analysis/registered-fill-plan.json -o exports/filled.pptx
```

使用 ingest/plan 返回的缓存原稿路径。图片路径相对 bindings.json，编译时转换为绝对路径并绑定图片 SHA256。未知参数、缺失内容、富文本片段数错误、过期 schema、未知变体、越界位置及不兼容依赖在写计划前拒绝。生成的计划绑定缓存修订、注册信息和图片内容；手工改计划或替换图片后应重新生成。

slides 仍可包含原有 replacements、image_edits、table_edits 和 chart_edits，用于先填目标原页，再补组件。多个 components 可重复选同一组件或使用不同真实变体；执行器会重新分配全部子对象 ID、隔离换图资源，保留原页面和组内相对结构。只能显式平移，不自动缩放、重排或避让。

字数相对原稿增加只产生密度预警，不等于一定爆框；没有预警也不等于通过。生成后必须按原流程实际渲染，检查文字强调、图片裁剪、遮挡、对齐、来源和保真。动画、主题继承、复杂对象的现有限制继续有效。
