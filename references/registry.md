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

逐页版式语义可同时用 `--page-labels analysis/page-labels.json` 入库。它与同次 `--previews` 的源文件、报告及页面图片哈希绑定。使用 `registry.py list` 找到注册返回的 `analysis` 和 `page_catalog`，把它们传给推荐或 storyboard；目录引用的是缓存原稿和预览。页级版式标注用于选完整原页，组件标注用于借原生对象。

原文件移动后直接使用入库返回的 template_id；后续填充从缓存原稿执行，不依赖原文件路径。缓存只在本机，不能把用户模板、截图或标注提交到 GitHub。

## 快速检索和复用

先运行 `python scripts/workbench.py doctor --check-library` 查看当前库的实际份数。已有原件时按完整 SHA-256 复用缓存。已采集的移动云盘文件先在本机检查 `.harvest-manifest.json`。用户只要求套用本地素材时，无需登录或重新下载。

```powershell
py -3 scripts/workbench.py find-assets --profile research --query "鱼骨图" --kind pages
py -3 scripts/workbench.py find-assets --profile research --query "技术路线图" --shape parallel_points --items 3 --tolerance 0 --kind components
```

- `pages` 给出审阅过的原页、页号、版式用途和预览。含图表、复杂连线或动画的框架优先用整页。阅读 `brand_note` 并检查原页、版式和母版，模板名字不能证明校名已全部替换。
- `components` 只列审阅后可复用的组件。`--shape` 检查组件支持的全部内容类型。未传 `--target` 时，`target_required` 只表示有注册信息。跨稿时附加 `--target "目标稿.pptx"`，需要限制尺寸时加 `--region-pt "左,上,宽,高"`，四项均填磅数。
- `style_checked` 表示原生对象、画幅和显式样式通过本次预检。使用非空的 `import_hint` 时仍需量出位置和保护对象，填写 `destination_slide`、`position_emu`、`protect_shape_ids`、`purpose` 和注册 schema 要求的 `props`。表格使用 `table.cells`。实际执行还会校验注册修订、内容、位置、遮挡与配色。替换模板或更新修订后重新检索。
- `use_source_slide` 和 `image_slots` 优先在原稿回填或用原页，查看 `import_note` 了解具体限制。`region_too_small` 需换区域或版式。`source_changed` 或 `missing_source` 先查本地库。画幅不同时不要直接把纵向技术路线组件套到宽屏稿。
- `inventory` 是待确认或不适合直接导入的对象预览，不附导入计划。统计中的 `components_scanned` 是扫描数量，已审阅可用数量见 `reviewed_usable`。

广告、教程、空白和存在明显问题的页面在页标注中加入 `"excluded_pages": [{"slide": 2, "reason": "模板使用教程"}]`。页号不得与 `pages` 重复。用原稿和同一次实渲的哈希绑定标注，再执行 `registry.py ingest`。检索时排除这些页，仍可在原文件中手动查看。仅作组件来源的套件在库根 `template-labels.json` 标为 `donor_only`。旧版标为 `archived`，用户指定旧稿时仍能检查该稿。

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

## 按内容检索整页和组件

用 `python scripts/registry.py discover analysis/request.json` 查询已审阅的本地原页。输入需要 `purpose` 和 `material_source`。可指定 `target_template_id`，用途、构图和容量相当时优先当前稿。

```json
{
  "purpose": "用实测曲线支撑结论",
  "material_source": "项目报告第 4 节",
  "page": {
    "kind": "image-text",
    "page_use": "趋势解读",
    "composition_pattern": "hero-explanation",
    "images": 1,
    "title": "加载后残余位移降低",
    "points": ["给出测量口径", "解释主曲线"]
  }
}
```

没有指定底稿时，可用 `pages` 数组提供多个内容需求。输出按需求列原页候选，`template_families` 给出各家族覆盖的页需求序号。图片、原生表格、图表分别用现有 recommend 的 `kind` 和 `images` 表达。同一份原稿的供体副本可通过库根目录 `template-labels.json` 关联，用完整模板哈希作为键，值可包含 `name`、`family`、`design_source` 和 `purpose`。新入库模板没有该文件记录时仍能按原文件名和已审阅的用途检索。

补局部时，另外提供 `destination_slide`、`content_shape`、`item_count`、`slot_roles`、`region_pt` 和 `protect_shape_ids`。需要区分同类别的用途时，可填写 `purpose_tags`，例如「先后步骤」「关键指标」，匹配已审核的标签、名称或 `use_when`。可用 `preferred_size_pt: [宽, 高]` 指出理想的显示尺寸，实际放置仍保留原生大小。候选先通过槽位、原生尺寸和保护对象检查，再按强调色冲突、用途命中和理想尺寸排序，条件相当时同稿优先。`selection_fit` 会说明匹配到的词和实际尺寸，`excluded` 给出不能放置的原因。最终看原页和试排，核对阅读顺序、正文和图表可读性。

### 接入 storyboard 与跨模板试填

已入库主稿的 `storyboard.py draft` 会读对应的页目录。传 `--discover-library` 还会列库内其他原页。`--library PATH` 可指定项目本地库。整页候选仍需按实际预览确认。

在已审阅的 storyboard 页内，可为 `component_bindings` 填写以下对象。组件尺寸、保护对象和同页其他借件都会复核。编译产物与 storyboard 及其引用的注册修订绑定。

```json
{
  "component_id": "s10_sh142",
  "registry_revision": "<候选返回的 registry_revision>",
  "registry_sha256": "<候选返回的 registry_sha256>",
  "purpose": "补充主图统计口径",
  "material_source": "已核表格",
  "region_pt": [730, 350, 200, 84],
  "protect_shape_ids": ["18", "35"],
  "props": {
    "text_115": {"node_texts": ["累计", "测试时长"]},
    "text_140": {"node_texts": ["12", ".", "5", "小时"]}
  }
}
```

照片类组件的素材需来自 storyboard 中已审阅的图片，路径相对 storyboard。科研证据图走原页的证据图绑定，可用 `contain` 保留坐标、图例和单位。修改注册修订后重新取 schema、复看候选再编译。

跨模板候选的 `plan_hint` 可用于 [对象导入](object-import.md)。加上按 schema 填的 `props`，在底稿完成整页编辑后，用实际输出页号和该文件哈希生成导入计划。当前注册式跨模板填充支持单层文字槽，复杂原生组合继续走同稿或完整源页。

## 按页面缺口筛原生组件

看过目标原页后，写一项确实需要补充的内容。例子是给原页底部空白放一条总结，保护已经使用的图片和文字：

```json
{
  "source_sha256": "原模板 SHA256",
  "destination_slide": 2,
  "purpose": "串起科研问题和试验方案",
  "material_source": "项目资料的研究问题和试验任务",
  "content_shape": "result",
  "item_count": 1,
  "slot_roles": ["body"],
  "region_pt": [30, 451, 901, 37],
  "protect_shape_ids": ["7", "11", "23"]
}
```

```text
python scripts/registry.py suggest TEMPLATE_ID analysis/component-request.json
```

筛选已审阅的同稿组件，核对用途类型、条目数、可编辑槽位、原生大小、主题继承，以及区域左上角的放置位置是否碰到所列保护对象。组件太大、槽位不合适或有冲突时给出排除原因。从输出的来源页和裁图确认适用性。合适的候选可把 `registry_plan_hint` 放进 bindings，再按其 schema 填写 `props`。原有文字量只提供容量线索，实际字量和组件间遮挡仍用最终渲染检查。

目的页没有合适留白时，试另一处真实留白、同稿窄变体或更合适的整页。跨模板有明确表达需要时，单独用 [对象导入](object-import.md) 核对主题和画幅，成稿里查看效果。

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
