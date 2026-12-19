"""Personal research figure shortlist. Localhost only, no file deletion or uploads."""
import argparse
import json
import os
import re
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

BASE = Path(__file__).resolve().parents[1]
if (BASE/'.install-manifest.json').is_file() and not (BASE/'本地模板导航').is_dir():
    BASE = Path(json.loads((BASE/'.install-manifest.json').read_text(encoding='utf-8-sig'))['source'])
NAV = BASE/'本地模板导航'
DEFAULT = Path(os.environ.get('LOCALAPPDATA',Path.home()))/'ppt-SlideFit/library/figure-preferences.json'
PORT = 18763


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def snapshot_pages():
    """Read only pages that made it into the reviewed navigation snapshot."""
    html = (NAV / '本地选版.html').read_text(encoding='utf-8-sig')
    match = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    if not match:
        raise ValueError('Missing SlideFit navigation snapshot')
    result = {}
    for row in json.loads(match[1])['pages']:
        if row['role'] in ('封面', '结束', '目录', '章节'):
            continue
        semantics = dict(purpose=row['name'], pattern=row['style'], uses=row['use'],
                         page_role='content', review_note='Local navigation snapshot')
        result.setdefault(row['d'], []).append(dict(slide=row['n'], reviewed=True, semantics=semantics))
    return result


def source_preview(source, tid, slide):
    """Recover a preview without editing old revisions or changing ACLs."""
    import tempfile
    import render_powerpoint
    import workbench

    if not re.fullmatch('[a-f0-9]{64}', tid) or not isinstance(slide, int) or slide < 1:
        raise ValueError('Invalid template identifier or page')
    source = Path(source)
    if workbench.sha(source) != tid:
        raise ValueError('Changed template ' + tid)
    cache = DEFAULT.parent.parent / 'preview-cache' / tid
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f'slide-{slide:03d}.png'
    if not target.is_file():
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            report = render_powerpoint.render(source, tmp, slides=str(slide), skip_pdf=True)
            if report['source_sha256'] != tid or report['source_changed_during_render']:
                raise ValueError('Changed during render ' + tid)
            (Path(tmp) / target.name).replace(target)
    return target


def build(ppt=False):
    scope=read(DEFAULT.parent/'diagram-pages.json')

    snap = (NAV/'本地选版.html').read_text(encoding='utf8')
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>',snap,re.S)[1])
    symbols = ''.join(re.findall(r'<symbol .*?</symbol>',snap,re.S))
    license = re.search(r'<template id="license">.*?</template>',snap,re.S)[0]
    rows = []
    for row in data['pages']:
        deck = data['decks'][row['d']]
        # Review individual pages, not file extensions or entire deck labels.
        diagram = row['n'] in scope.get(row['d'], ())
        if not ppt and not diagram:
            continue
        if ppt and diagram and deck['donor']:
            continue
        path = Path(url2pathname(urlparse(row['src']).path))
        if ppt:
            tags=['全部版式',row['role'] or '正文','组件页' if deck['donor'] else '主模板页']
        else:
            tags=[tag for tag in row['tags'] if tag not in ('文献汇报','甘特图','雷达图')]
            if '鱼骨图' in deck['n'] and '鱼骨图' not in tags:
                tags.append('鱼骨图')
        if '数学建模' in row['use']:
            code = f"M{row['n']:02d}"
        else:
            code = f"P{row['d'][:5].upper()}-{row['n']:02d}"
        rows.append(dict(id=row['id'],code=code,src=str(path),source=deck['url'],page=row['n'],
                         name=row['name'],deck=deck['n'],tags=tags+['PPT'],kind='PPT'))
    if ppt:
        # A deck decision is independent from a decision about any single slide.
        for tid,deck in data['decks'].items():
            if deck['donor']:
                continue
            slides=[r for r in rows if r['id'].startswith(tid+'@')]
            if not slides:
                continue
            lead=next((r for r in slides if '封面' in r['tags']),slides[0])
            rows.append(dict(id=tid,code='T'+tid[:5].upper(),src=lead['src'],source=lead['source'],
                             name=deck['n'],deck=deck['n'],kind='整套',page=0,tags=['整套模板'],
                             previews=[r['code'] for r in slides[:4]],count=len(slides)))
        return rows,symbols+license
    toolkit=BASE.parent/'科研绘图工具箱'
    catalog=toolkit/'catalog/flow-benchmarks.json'
    if catalog.is_file():
        for entry in read(catalog):
            if (toolkit/entry['preview']).is_file() and (toolkit/entry['source']).is_file():
                rows.append(dict(id=entry['id'],code=entry['code'],src=str(toolkit/entry['preview']),
                                 source=str(toolkit/entry['source']),page=1,name=entry['name'],
                                 deck=entry['kind']+' 原图',kind=entry['kind'],tags=['标杆原图',*entry['tags']]))
    for meta in sorted((NAV/'其他图源').glob('*.json')):
        for item in read(meta):
            num = item['page']
            kind = item['kind']
            code = 'V01' if kind=='Visio' else f'W{meta.stem[-1]}-{num:02d}'
            rows.append(dict(id=item['id'],code=code,src=item['preview'],source=item['source'],page=num,
                             name=item['name'],deck=Path(item['source']).stem,kind=kind,tags=[kind,'技术路线图','论文插图']))
    local = NAV/'其他图源'/'examples.txt'
    if local.exists():
        for example in read(local):
            if Path(example['src']).is_file():
                rows.append(example)
    def find(part,num):
        return next((r['code'] for r in rows if part in r['deck'] and r['page']==num),None)
    order=['R01','R02','A','B','OLD','PC2960-13','M12','V01','M16',find('22项目汇报',6),'M21',find('技术路线图-37',1),
           'M18','W0-03',find('实用流程图',8),find('关系图与统计',1),'M10',find('技术路线图-14彩色',1),
           'W1-06',find('彩色关系图',7),'M08','M14','M06','M20','W0-11','W1-13',
           find('超美的创意',32),find('实用流程图',22),find('技术路线图-18彩色',1),
           find('技术路线图-29彩色',1),'M04','M02','W1-21','W0-24',find('技术路线图-40',1),
           find('技术路线图-12',1),'S01']
    for row in rows:
        if row['code'] in order:
            row['rank']=order.index(row['code'])
            row['tags'].append('先挑这组')
    if len({r['code'] for r in rows})!=len(rows):
        raise ValueError('Duplicate preview codes')
    return rows,symbols+license


def serve(port,prefs,launch,ppt=False):
    rows,symbols=build(ppt)
    origin=f'http://127.0.0.1:{port}'
    by_id={r['id']:r for r in rows}
    files={f"/preview/{r['code']}":Path(r['src']) for r in rows}
    for r in rows:
        r['src']='/preview/'+r['code']
    template=(NAV/'挑图界面.html.in').read_text(encoding='utf8')
    if ppt:
        template=template.replace('科研插图选样','PPT 模板选样').replace('找编号、图名或来源','找模板名、版式或页码')
        template=template.replace('选中模板后，默认保留线型、走线和分区。格子不足时先复制相邻模块，再按原间距扩展。','整套收藏用于推荐主模板。单页收藏用于挑选版式，两者互不代选。')
    html=template.replace('%%PPT%%',json.dumps(ppt)).replace('%%ICONS%%',symbols).replace('%%DATA%%',json.dumps(rows,ensure_ascii=False).replace('<',r'\u003c')).encode()
    def state():
        return read(prefs) if prefs.exists() else {'version':1,'choices':{},'only':False}
    class Handler(BaseHTTPRequestHandler):
        timeout=4
        def log_message(self,*args):
            pass
        def send(self,content,typ='application/json; charset=utf-8',status=200):
            self.send_response(status)
            self.send_header('Content-Type',typ)
            self.send_header('Content-Length',str(len(content)))
            self.send_header('Cache-Control','private, max-age=900' if typ=='image/png' else 'no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('X-Frame-Options','DENY')
            self.send_header('Cross-Origin-Resource-Policy','same-origin')
            self.send_header('Referrer-Policy','no-referrer')
            self.end_headers()
            try:
                self.wfile.write(content)
            except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError):
                pass
        def respond(self,obj,status=200):
            self.send(json.dumps(obj,ensure_ascii=False).encode(),status=status)
        def allowed(self):
            return self.headers.get('Host')==origin[7:] and self.headers.get('Origin',origin)==origin
        def do_GET(self):
            if not self.allowed():
                return self.respond({},403)
            if self.path=='/':
                return self.send(html,'text/html; charset=utf-8')
            if self.path=='/state':
                return self.respond(state())
            if self.path=='/health':
                return self.respond({'app':'SlideFit picker'})
            if self.path in files:
                try:
                    content = files[self.path].read_bytes()
                except (PermissionError, FileNotFoundError):
                    item = next(row for row in rows if row['src'] == self.path)
                    if item['kind'] not in ('PPT', '整套'):
                        return self.respond({'error':'原预览不可读'}, 404)
                    tid = item['id'].split('@')[0]
                    page = item['page'] or int(files[self.path].stem.split('-')[-1])
                    preview = source_preview(DEFAULT.parent/'templates'/tid/'source.pptx', tid, page)
                    content = preview.read_bytes()
                return self.send(content,'image/png')
            self.respond({},404)
        def do_POST(self):
            if not self.allowed() or self.headers.get('Origin')!=origin or self.path!='/state' or self.headers.get('X-Picker')!='1':
                return self.respond({},403)
            try:
                n=int(self.headers.get('Content-Length',0))
                if not 0<n<2048:
                    return self.respond({},400)
                change=json.loads(self.rfile.read(n))
                if type(change)!=dict:
                    return self.respond({},400)
                value=state()
                if type(change.get('only')) is bool:
                    value['only']=change['only']
                elif isinstance(change.get('id'),str) and change['id'] in by_id and change.get('value') in ('keep','hide','reset'):
                    key=change['id']
                    if change['value']=='reset':
                        value['choices'].pop(key,None)
                    else:
                        value['choices'][key]=change['value']
                else:
                    return self.respond({},400)
                value['selected']=[{k:r[k] for k in ('code','id','name','source','page','kind')} for r in rows
                                   if value['choices'].get(r['id'])=='keep']
                if not value['selected']:
                    value['only']=False
                tmp=prefs.with_suffix('.new')
                tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
                os.replace(tmp,prefs)
                self.respond(value)
            except (ValueError,KeyError,OSError):
                self.respond({'error':'本机清单读取或写入失败'},500)
    try:
        server=HTTPServer(('127.0.0.1',port),Handler)
    except OSError:
        if not launch:
            raise
        from urllib.request import build_opener,ProxyHandler
        response=build_opener(ProxyHandler({})).open(origin+'/health',timeout=3)
        if json.load(response).get('app')!='SlideFit picker':
            raise
        webbrowser.open(origin)
        return
    if launch:
        webbrowser.open(origin)
    server.timeout=7200
    server.handle_timeout=lambda:setattr(server,'idle',True)
    with server:
        while not getattr(server,'idle',False):
            server.handle_request()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--open',action='store_true')
    p.add_argument('--port',type=int)
    p.add_argument('--ppt',action='store_true')
    p.add_argument('--sandbox',action='store_true')
    opts=p.parse_args()
    path=DEFAULT.with_name('ppt-preferences.json') if opts.ppt else DEFAULT
    if opts.sandbox:
        path=BASE/'.work'/('ppt-test.json' if opts.ppt else 'diagram-test.json')
    serve(opts.port or (18765 if opts.ppt else PORT),path,opts.open,opts.ppt)
