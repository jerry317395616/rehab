"""Extract the presentation contract from the V14 prototype source."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('prototype', type=Path)
    parser.add_argument('spec', type=Path)
    args = parser.parse_args()
    prototype = json.loads(args.prototype.read_text(encoding='utf-8'))
    spec = json.loads((args.spec / 'views.json').read_text(encoding='utf-8'))
    source = json.loads((args.spec / 'summary.json').read_text(encoding='utf-8'))
    result = {'source_sha256': source['source_sha256'], 'views': {}}
    for view in spec:
        code = view['id']
        key = code[3:].replace('-', '')
        page = prototype['states'][key]
        if view['seq'] != 1:
            page = {**page, **prototype['extra'][key]}
        # Copy presentation labels and geometry only. Example records, field
        # values, traces, user names, dates and disabled states belong to the DOCX.
        result['views'][f"{code}:{view['seq']}"] = {
            'title': page['head'], 'mode': page['mode'], 'panel': page['tab'],
            'columns': page['heads'], 'tabs': page.get('tabs', []),
            'fields': [{'label': field[0], 'type': field[2]} for field in page['fields']],
            'actions': [{'label': action['name'], 'target': action['target']} for action in page['actions']],
            'reference': view['image_sha256'],
        }
    assert len(result['views']) == 98
    target = Path(__file__).resolve().parents[1] / 'rehab' / 'specialty_v14_catalog.json'
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
