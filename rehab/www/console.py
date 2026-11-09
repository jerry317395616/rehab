"""Public console shell; authenticated identity is fetched through the session API."""
import json
from pathlib import Path

no_cache = 1


def get_context(context):
    context.no_cache = 1
    manifest = Path(__file__).resolve().parents[1] / 'public/console/manifest.json'
    context.frontend = json.loads(manifest.read_text(encoding='utf-8'))
