"""Refresh the existing local SlideFit gallery from reviewed registry data."""
import argparse
import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from PIL import Image
import workbench as w
from asset_finder import find_assets, render_contact_sheet


def refresh(folder, library=None):
    html = folder / '本地选版.html'
    markup = html.read_text(encoding='utf-8-sig')
    match = re.search(r'(<script id="data" type="application/json">)(.*?)(</script>)', markup, re.S)
    if not match:
        raise ValueError('Expected a SlideFit gallery snapshot')
    model = json.loads(match[2])
    def search(query='', mode='default', kind='pages'):
        return find_assets(library=library, query=query, profile='research', mode=mode,
                           top_k=1000000, kind=kind, use_preferences=False)
    hits = search(kind='both')
    pages = hits['pages']
    def key(p):
        return f"{p['template_id']}@{p['source_slide']}"
    by_key = {key(p): p for p in pages}
    if not pages or len(pages) != len(by_key):
        raise ValueError('Missing or duplicated catalog entries')
    topics = {}
    tags, components = defaultdict(list), defaultdict(list)
    for name in dict.fromkeys(['论文插图', '数学建模', '研究框架', '多分支', '闭环', *model['topics']]):
        if name == '论文插图':
            ids = dict.fromkeys(key(p) for q in ('数学建模','技术路线图','研究框架','流程图','时间轴','架构图')
                                for p in search(q, 'paper-figure')['pages'])
        else:
            mode = 'paper-figure' if name in ('数学建模','研究框架','多分支','闭环','流程图','时间轴','技术路线图') else 'default'
            ids = [key(p) for p in search(name, mode)['pages']]
        topics[name] = list(ids)
        for k in ids:
            tags[k].append(name)
    for c in hits['components']:
        if key(c) in by_key:
            components[key(c)].append([c['name'], c['component_id'], Path(c['preview']).as_uri(), c['import_status']=='image_slots'])
    roles = {'cover':'封面','toc':'目录','chapter':'章节','content':'正文','ending':'结束',None:''}
    decks, rows = {}, []
    for k, p in by_key.items():
        tid, img = p['template_id'], Path(p['preview'])
        if tid not in decks:
            source = Path(p['source_pptx'])
            if w.sha(source) != tid:
                raise ValueError(f'Changed source {tid}')
            decks[tid] = dict(id=tid,n=p['template_name'],src=source.as_uri(),url=str(source),
                              b=p.get('brand_note') or '',donor=p['donor_only'])
        with Image.open(img) as im:
            aspect = im.width/im.height
        rows.append(dict(id=k,n=p['source_slide'],d=tid,name=p['purpose'],src=img.as_uri(),
                         use=p['uses'] or [],role=roles[p['page_role']],comp=components[k],tags=tags[k],
                         dir='竖版' if aspect < 1 else '宽屏' if abs(aspect-16/9)<.015 else '其他横版',
                         style=p['pattern'] or ''))
    picks = [k for k in topics['数学建模'] if by_key[k]['source_slide'] in (12,16,18,21)]
    featured = list(dict.fromkeys(picks+[k for k in model['featured'] if k in by_key]))[:24]
    model.update(decks=decks,pages=rows,topics=topics,featured=featured)
    data = json.dumps(model,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c').replace('&',r'\u0026')
    markup = markup[:match.start(2)]+data+markup[match.end(2):]
    stats = f"{len(decks)} 套模板　{len(rows)} 页　{sum(len(c) for c in components.values())} 个组件"
    markup = re.sub(r'\d+ 套模板\s+\d+ 页\s+\d+ 个组件',stats,markup)
    markup = re.sub(r'本机快照 · [^<]+',f'本机快照 · {date.today()}',markup)
    if 'const paperMode=' not in markup:
        markup = markup.replace("  const body=['请用 $ppt-slidefit", """  const paperMode=['论文插图','数学建模','研究框架','多分支','闭环'].includes(tab);
  const body=[paperMode?'请用 $research-diagram-workbench 和 $ppt-slidefit 制作论文插图。按以下选页借用配色与布局，依据科研逻辑重组连线，交付可编辑源文件和高清图。':'请用 $ppt-slidefit""")
    index = folder/'本地选版索引.md'
    lines = ['# 本地 PPT 选版索引','',f'[按图选版](本地选版.html) · {date.today()} · {stats}','','| 用途 | 命中页数 | 预览 |','|---|---:|---|']
    for name, ids in topics.items():
        if ids:
            path = folder/'预览'/f'{name}.png'
            tmp = path.with_suffix('.new.png')
            render_contact_sheet([by_key[k] for k in ids[:9]],tmp)
            tmp.replace(path)
            lines.append(f'| {name} | {len(ids)} | [查看](预览/{name}.png) |')
    for tid, meta in sorted(decks.items(),key=lambda a:(a[1]['donor'],a[1]['n'])):
        lines.extend(['', '### '+meta['n'],'','[查看源稿]('+meta['src']+')','','| 预览 | 版式 | 组件裁图 |','|---|---|---|'])
        for row in rows:
            if row['d']==tid:
                links='　'.join(f'[{n} {i}]({url})' for n,i,url,_ in row['comp'])
                lines.append(f"| [第 {row['n']} 页]({row['src']}) | {row['name']} | {links} |")
    index.write_text('\n'.join(lines)+'\n',encoding='utf8')
    html.write_text(markup,encoding='utf8')
    print(stats,{n:len(v) for n,v in topics.items()})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--library')
    args=parser.parse_args()
    refresh(args.folder,args.library)
