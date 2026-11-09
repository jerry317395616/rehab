"""Install only the console routing and response hook in a Rehab checkout."""
import ast
import sys
from pathlib import Path

app = Path(sys.argv[1]).resolve()
path = app / 'rehab/hooks.py'
source = path.read_text()
marker = '# Same-origin Ant Design Pro console authentication.'
if marker not in source:
    source += "\n\n" + marker + "\n"
    source += "website_route_rules.append({'from_route': '/console/<path:app_path>', 'to_route': 'console'})\n"
    source += "after_request.append('rehab.frontend_auth.no_cache_response')\n"
ast.parse(source)
path.write_text(source)
