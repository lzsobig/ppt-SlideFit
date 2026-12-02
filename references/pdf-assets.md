# 从本地 PDF 选取科研图表

PDF 检查和裁图使用可选的本地依赖 PyMuPDF。使用同一 Python 环境运行以下命令。一般 PPTX、DOCX 和位图提取不需要安装 PyMuPDF。

```text
python -m pip install "PyMuPDF>=1.24.4"
python scripts/pdf_assets.py inspect sources/paper.pdf -o analysis/paper-pages
```

检查目录必须是新目录，里面有每页 PNG 和 `inspection.json`。索引记录 1 起算的 PDF 文件页序、页面旋转、预览尺寸和哈希，以及可提取文字中的 `Fig.`、`Figure`、`Table`、`图` 和 `表` 等图注候选。`caption_bbox` 定位的是候选文字行。看完整页确认真实图号与边界。仍可手动选取无图注页面、扫描页、轮廓文字页面和未识别的图注。

目测原页确定选区，保存为 `analysis/pdf-regions.json`。`crop` 以预览图左上角为原点，值为 `[x,y,width,height]`，各值按预览宽高归一化。对旋转页，按预览中看到的方向取坐标。整页为 `[0,0,1,1]`。从索引复制真实 `source_sha256` 可阻止误用更新后的 PDF。示例省略这一可选字段。

```json
{
  "regions": [
    {"page": 3, "crop": [0.08, 0.22, 0.84, 0.48], "figure": "Fig. 2", "panels": ["a", "b"]},
    {"page": 5, "crop": [0.12, 0.37, 0.76, 0.28], "figure": "Table 1", "label": "试验条件"}
  ]
}
```

只有一份 PDF 时可省略 `source`。有多份时，每条用绝对路径、相对于选区 JSON 的路径或唯一文件名指定 `source`。`figure`、`panels` 和 `label` 由人根据原页填写；图号未知时可省略 `figure`。看图时同时核对面板、坐标轴、单位、比例尺、图例和图注。本流程需要明确选区，未选区的 PDF 会在清单中留下提示。

```text
python scripts/media_assets.py sources/paper.pdf sources/photo.png -o analysis/media/assets.json --pdf-regions analysis/pdf-regions.json --atlas
```

裁图以 300 DPI 为目标渲染所选区域，超大区域会降低 DPI 来限制像素量，实际 DPI 记录为 `render_dpi`。PNG 保留原 PDF 的图表和矢量线条在当前分辨率下的外观，省略 PDF 批注覆盖层。原图为低分辨率扫描件时，实际清晰度仍由扫描质量决定。

产物沿用 `ppt-slidefit-material-assets.v1`。核对整页和裁图后填写库存中的 `reviewed`、`usage` 和 `description`，证据清单仍使用同一份 PNG 的路径和 SHA256。若证据清单的 `crop` 描述 PNG 自身的使用范围，完整使用此 PNG 时填 `[0,0,1,1]`。原始 PDF 页坐标保留在资产 `contexts[].crop`，其 `crop_space` 为 `displayed_pdf_page`。同一上下文还记录 PDF 文件路径及 SHA256、实际文件页序、旋转角、所填写的图号和面板，以及 PNG 的 `asset_sha256`。最终仍需核对 PPT 图片框是否遮掉图表内容。


## 按成品大小检查拆出的证据图

拆子图时先对照 PDF 原图逐张查看裁图。上下左右留足空白，核对子图编号、坐标轴边线、刻度、轴名、单位和数据边界。单独摆放共用图例时，把图例和各子图一起核对，确保每条线型、颜色和标记都能读懂。

再用 PowerPoint 按最终页面实际摆放尺寸导出整页，按放映尺寸读一遍图例和轴。单看素材原图或联系表容易漏掉截边和小字。发现问题先重新裁、加大证据图或换框。把已检查的图片对象 ID、证据 ID 和具体观察写入最终交付记录。结构图若原本无统计坐标轴或图例，在备注里说明。
