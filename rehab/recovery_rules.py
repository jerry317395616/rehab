"""Offline restore validation. This module imports no Frappe or site state."""
from dataclasses import dataclass
import hashlib,json,re
from pathlib import PurePosixPath


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r'rehabrr[0-9a-f]{16}',value):
        raise ValueError('Only an explicitly generated rehearsal database is allowed')
    return value


def quote(value):
    if not isinstance(value,str) or not value or '\0' in value:
        raise ValueError('Invalid database identifier')
    return '`'+value.replace('`','``')+'`'


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()


def member_path(name,is_directory=False):
    if not isinstance(name,str) or '\\' in name or '\0' in name or ':' in name:
        raise ValueError('Archive path is not a relative portable path')
    path=PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts:
        raise ValueError('Archive path escapes its restore directory')
    if str(path)=='.':
        if is_directory:return ''
        raise ValueError('Archive file has no name')
    return str(path)


@dataclass(frozen=True)
class Entry:
    path: str
    size: int
    directory: bool


def inventory(members,byte_limit,file_limit=200000):
    if not isinstance(byte_limit,int) or byte_limit<0 or not isinstance(file_limit,int) or file_limit<1:
        raise ValueError('An explicit nonnegative capacity is required')
    entries=[];seen={};total=0;files=0
    for index,m in enumerate(members):
        if index>=file_limit:raise ValueError('Archive entry count exceeds restore capacity')
        if not (m.isfile() or m.isdir()) or m.issym() or m.islnk():
            raise ValueError('Links and special archive entries cannot be restored')
        name=member_path(m.name,m.isdir())
        if not name:continue
        if name in seen:raise ValueError('Duplicate normalized archive entry')
        if not isinstance(m.size,int) or m.size<0:raise ValueError('Invalid archive size')
        if m.isdir() and m.size:raise ValueError('Directory entry has data')
        entry=Entry(name,m.size,m.isdir());seen[name]=entry;entries.append(entry)
        if not entry.directory:files+=1;total+=entry.size
        if files>file_limit or total>byte_limit:raise ValueError('Restore capacity exceeded; nothing may be truncated')
    for entry in entries:
        for parent in PurePosixPath(entry.path).parents:
            if str(parent) in seen and not seen[str(parent)].directory:
                raise ValueError('An archive file cannot be an ancestor directory')
    return entries,total,files


def manifest_entries(value,backup_root):
    """Return exactly four verified Frappe backup inputs; accept no arbitrary path."""
    from pathlib import Path
    root=Path(backup_root).resolve(strict=True);result={}
    if not isinstance(value,dict) or len(value)!=4:raise ValueError('A complete four-file backup manifest is required')
    for raw,meta in value.items():
        p=Path(raw)
        if not p.is_absolute() or p.is_symlink() or p.resolve(strict=True).parent!=root or not p.is_file():
            raise ValueError('Backup input is outside the declared private backup directory')
        if p.name.endswith('database.sql.gz'):kind='database'
        elif 'private-files' in p.name and p.name.endswith(('.tar','.tar.gz','.tgz')):kind='private'
        elif p.name.endswith(('.tar','.tar.gz','.tgz')) and 'files' in p.name:kind='public'
        elif p.name.endswith('site_config_backup.json'):kind='configuration'
        else:raise ValueError('Unknown backup file kind')
        if kind in result:raise ValueError('Duplicate backup file kind')
        if not isinstance(meta,dict) or not isinstance(meta.get('bytes'),int) or meta['bytes']<1 or not re.fullmatch('[0-9a-f]{64}',str(meta.get('sha256',''))):
            raise ValueError('Missing byte count or SHA-256')
        if p.stat().st_size!=meta['bytes']:raise ValueError('Backup byte count changed')
        h=hashlib.sha256()
        with p.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
        if h.hexdigest()!=meta['sha256']:raise ValueError('Backup SHA-256 changed')
        result[kind]=p
    if set(result)!={'database','configuration','private','public'}:raise ValueError('Incomplete backup set')
    return result
