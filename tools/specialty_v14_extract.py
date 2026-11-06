"""Extract the provided V14 specification and original 05 prototype images, read-only."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile
from lxml import etree as E


def main():
    p = argparse.ArgumentParser()
    p.add_argument('source', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    images = args.output / 'images'
    images.mkdir(exist_ok=True)
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
          'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
          'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
    text = lambda el: ''.join(el.xpath('.//w:t/text()', namespaces=ns))
    with ZipFile(args.source) as z:
        body = E.fromstring(z.read('word/document.xml')).find('w:body', ns)
        rel = {el.get('Id'): el.get('Target') for el in E.fromstring(z.read('word/_rels/document.xml.rels'))}
        blocks = [text(el) for el in body]
        views = []
        counts = {}
        for i, title in enumerate(blocks):
            match = re.match(r'^(05-\d{2}-\d{2})\s+(.+)$', title)
            if not match or i+2 >= len(body):
                continue
            refs = body[i+2].xpath('.//a:blip/@r:embed', namespaces=ns)
            if len(refs) != 1:
                continue
            key = match[1]
            counts[key] = counts.get(key, 0) + 1
            target = 'word/' + rel[refs[0]]
            filename = f'{key}-{counts[key]}' + Path(target).suffix
            data = z.read(target)
            (images / filename).write_bytes(data)
            tail = []
            for j in range(i+3, len(body)):
                if body[j].xpath('.//w:pPr/w:pageBreakBefore', namespaces=ns) or re.match(r'^\d{2}-\d{2}', blocks[j]):
                    break
                if blocks[j]:
                    tail.append(blocks[j])
            views.append(dict(id=key, seq=counts[key], title=title, meta=blocks[i+1], image=filename,
                              source_part=target, image_sha256=hashlib.sha256(data).hexdigest(), body_index=i, paragraphs=tail))
    assert len(views) == 98 and len(counts) == 70, (len(views), len(counts))
    (args.output/'views.json').write_text(json.dumps(views, ensure_ascii=False, indent=2), encoding='utf-8')
    (args.output/'text.txt').write_text('\n'.join(f'{i}\t{value}' for i, value in enumerate(blocks)), encoding='utf-8')
    for menu in range(1, 7):
        selected = [v for v in views if v['id'].startswith(f'05-{menu:02}-')]
        (args.output/f'module-{menu:02}.txt').write_text('\n\n'.join(v['title']+'\n'+v['meta']+'\n'+'\n'.join(v['paragraphs']) for v in selected), encoding='utf-8')
    summary = dict(source=str(args.source), source_sha256=hashlib.file_digest(args.source.open('rb'),'sha256').hexdigest(),
                   states=len(counts), views=len(views), menus={f'{i:02}':dict(states=sum(k.startswith(f'05-{i:02}-') for k in counts),views=sum(v['id'].startswith(f'05-{i:02}-') for v in views)) for i in range(1,7)})
    (args.output/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
