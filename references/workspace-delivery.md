# 多版本工作区与交付

```text
python scripts/workbench.py workspace init template.pptx --dir _slidefit_work
python scripts/workbench.py workspace revise _slidefit_work analysis/fill-plan.json --render
python scripts/workbench.py workspace publish _slidefit_work -o exports/final.pptx
```

每个修订计划填写对应父版本的哈希。默认从当前修订继续，`--from base` 或 `--from r01` 可指定分支起点。相对素材路径继续以原计划目录为准。工作区保存一份基稿、每轮输出、计划快照与审计。`--render` 按计划定点渲染并在有上一轮截图时生成对比。

有明确交付体积限制时，在发布时用 `--max-mb 50`，或单独运行以下命令。

```text
python scripts/workbench.py gc input.pptx -o cleaned.pptx
python scripts/workbench.py export input.pptx -o delivery.pptx --max-mb 50
```

清理移除可确认无引用的媒体和附件。可编辑导出只重采样能确定显示尺寸的位图，保留原生文字、图表和字体。审计列明主要占用部件，`limit_not_met` 为真时需要另做交付决策。应急纯图版需明确用 `--mode rasterized-4k`，需 PowerPoint、pywin32 和 python-pptx，保留原页面比例，审计标明不可编辑。

归档仅整理用户明确指定的目录，使用 `workspace archive <目录> --keep <需保留的文件名> ...`。指定所有需要留在顶层的文件和工作区名称。锁定、冲突或无法移动的项目会列出，归档过程移动文件。
