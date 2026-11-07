"""Repair only the dedicated rehab proxy's configured, private runtime buffers."""
import os
from pathlib import Path
import pwd
import re
import subprocess

B=Path('/home/zyd/frappe/rehab-bench')
NAMES={'nginx-client-body','nginx-proxy','nginx-fastcgi','nginx-uwsgi','nginx-scgi'}


def ensure_private_buffers():
    assert os.getuid()==0
    account=pwd.getpwnam('zyd')
    unit=subprocess.run(['systemctl','show','frappe-rehab-proxy','-p','User','--value'],check=True,capture_output=True,text=True).stdout.strip()
    assert unit=='zyd','Dedicated proxy identity changed; inspect before repair'
    config=(B/'config/frappe-rehab-nginx.conf').read_text()
    root=(B/'run').resolve(strict=True)
    declared=re.findall(r'^\s*(?:client_body|proxy|fastcgi|uwsgi|scgi)_temp_path\s+([^;\s]+)',config,re.M)
    expected={root/name for name in NAMES}
    assert declared and {Path(value) for value in declared}==expected,'Proxy buffer paths changed'
    for target in sorted(expected):
        assert target.parent==root and target.name in NAMES and not target.is_symlink()
        target.mkdir(mode=0o700,exist_ok=True)
        assert target.resolve(strict=True)==target and target.is_dir()
        children=list(target.rglob('*'))
        assert len(children)<=10000,'Unexpected buffer volume; inspect before repair'
        for item in [target,*children]:
            assert not item.is_symlink() and item.resolve(strict=True).is_relative_to(target)
            os.chown(item,account.pw_uid,account.pw_gid)
            os.chmod(item,0o700 if item.is_dir() else 0o600)
    return dict(proxy_user=unit,private_buffer_directories=len(expected))


if __name__=='__main__':
    import json
    print(json.dumps(ensure_private_buffers()))
