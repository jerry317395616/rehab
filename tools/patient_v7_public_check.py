"""Read-only public acceptance; run outside the server's outbound network."""
import hashlib
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse, parse_qs
from urllib.request import Request, build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args): return None


def get(path):
    request = Request('https://rehab.myyr.top' + path,
                      headers={'User-Agent': 'Rehab-Release-Verification/1.0', 'Accept-Encoding': 'identity'})
    try: response = build_opener(NoRedirect).open(request, timeout=25)
    except HTTPError as error: response = error
    with response: return response.status, response.headers, response.read()


if __name__ == '__main__':
    manifest = json.loads((Path(__file__).resolve().parents[1] / 'rehab/public/frontend/manifest.json').read_text(encoding='utf-8'))
    status, headers, content = get('/login')
    assert status == 200 and b'<html' in content.lower(), 'Public login: ' + str(status)
    print('PUBLIC_FRAPPE_LOGIN_OK', flush=True)
    for path in ['/rehab/02/0'+str(c) for c in range(1,6)]+['/rehab/12/0'+str(c) for c in range(1,8)]:
        status, headers, content = get(path)
        assert status in {301, 302, 303, 307, 308}, (path, status)
        target = urlparse(headers['Location'])
        assert target.path == '/login' and parse_qs(target.query).get('redirect-to') == [path]
    print('PUBLIC_12_DEEP_LINKS_PRESERVE_FRAPPE_LOGIN_OK', flush=True)
    count = 0
    for filename, checksum in manifest['files'].items():
        if not filename.endswith(('.js', '.css')): continue
        status, headers, content = get('/assets/rehab/frontend/' + filename)
        assert status == 200 and hashlib.sha256(content).hexdigest() == checksum, (filename, status)
        count += 1
    assert get('/api/method/rehab.patient_v7_api.bootstrap')[0] == 401
    assert get('/api/method/rehab.admin_api.bootstrap')[0] == 401
    print('PUBLIC_' + str(count) + '_RUNTIME_ASSET_HASHES_AND_GUEST_DENIAL_OK', flush=True)
