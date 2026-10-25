no_cache=1

def get_context(context):
    import hashlib
    from pathlib import Path
    context.no_cache=1
    context.title='康复健康宣教'
    context.no_breadcrumbs=True
    public=Path(__file__).resolve().parents[1]/'public'
    data=b''.join((public/name).read_bytes() for name in ('css/knowledge.css','js/knowledge_view.js','js/education.js'))
    context.knowledge_asset_version=hashlib.sha256(data).hexdigest()[:16]
