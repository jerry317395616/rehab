"""Forward finalized local FFmpeg HLS segments to an authenticated Rehab course.

Credentials: REHAB_LIVE_URL, REHAB_LIVE_API_KEY, REHAB_LIVE_API_SECRET.
Generate an append-only playlist with FFmpeg hls_list_size=0, hls_time=6,
hls_flags=temp_file and hls_segment_filename=seg_%08d.ts. Never point this tool
at untrusted playlists. It does not publish course metadata or grant viewers.
After a source restart use a new directory, FFmpeg start_number equal to the
server next_sequence and --discontinuity. A network retry keeps the original
complete playlist and verifies the previous accepted segment's SHA-256.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit
import requests


def local_segments(playlist):
    root=playlist.parent.resolve()
    body=playlist.read_text(encoding='utf-8')
    if len(body)>2*1024*1024 or not body.startswith('#EXTM3U\n'):
        raise ValueError('本地 HLS 播放清单无效。')
    files=[]
    for line in body.splitlines():
        if not line or line.startswith('#'):
            if line.startswith(('#EXT-X-KEY:', '#EXT-X-MAP:', '#EXT-X-BYTERANGE:')):
                raise ValueError('推流工具仅接收普通、未加密的 MPEG-TS 分片。')
            continue
        if not re.fullmatch(r'seg_[0-9]{8}\.ts',line):
            raise ValueError('本地分片文件名须为 seg_00000000.ts 格式。')
        path=(root/line).resolve()
        if path.parent!=root or not path.is_file():
            raise ValueError('本地分片不存在或超出指定目录。')
        files.append(path)
    indexes=[int(p.stem[4:]) for p in files]
    if len(set(files))!=len(files) or len(files)>7200 or (indexes and (indexes[-1]>=7200 or indexes!=list(range(indexes[0],indexes[0]+len(indexes))))):
        raise ValueError('本地清单存在重复分片或超出7200份分片范围。')
    return files, '#EXT-X-ENDLIST' in body.splitlines()


class Publisher:
    def __init__(self, base, key, secret, allow_local=False):
        url=urlsplit(base)
        if url.query or url.fragment or url.username or url.password or url.path not in ('','/') or not url.hostname:
            raise ValueError('站点地址须为无凭据、无路径的 HTTPS 域名。')
        if url.scheme!='https' and not (allow_local and url.scheme=='http' and url.hostname in ('127.0.0.1','localhost')):
            raise ValueError('推流须使用 HTTPS；仅隔离验证可显式允许回环 HTTP。')
        self.base=base.rstrip('/')
        self.session=requests.Session()
        self.session.trust_env=False
        self.session.headers.update(Authorization='token '+key+':'+secret)

    def call(self, method, args, file=None):
        url=self.base+'/api/method/'+method
        if file is not None:
            with file.open('rb') as stream:
                response=self.session.post(url,data=args,files={'file':(file.name,stream,'video/mp2t')},timeout=(10,45),allow_redirects=False)
        elif method.endswith(('get_ingest','get_course')):
            response=self.session.get(url,params=args,timeout=(10,45),allow_redirects=False)
        else:
            response=self.session.post(url,json=args,timeout=(10,45),allow_redirects=False)
        if response.status_code!=200:
            # Server bodies and credentials are deliberately not copied into CLI logs.
            raise RuntimeError('直播接口拒绝请求，HTTP '+str(response.status_code)+'；请在直播中心检查状态和权限。')
        body=response.json()
        if 'message' not in body:
            raise RuntimeError('直播接口未返回有效结果。')
        return body['message']

    def close(self):
        self.session.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course',required=True)
    parser.add_argument('--playlist',type=Path,required=True)
    parser.add_argument('--allow-local-http',action='store_true')
    parser.add_argument('--discontinuity',action='store_true',help='新时间线须让 FFmpeg start_number 等于接收端 next_sequence；断线续传保留原清单')
    parser.add_argument('--finish',action='store_true',help='读取完整 ENDLIST 并上传全部分片后结束直播；回放仍须独立审核')
    args=parser.parse_args()
    credentials=[os.environ.get(k,'') for k in ('REHAB_LIVE_URL','REHAB_LIVE_API_KEY','REHAB_LIVE_API_SECRET')]
    if not all(credentials):
        parser.error('请通过 REHAB_LIVE_URL、REHAB_LIVE_API_KEY、REHAB_LIVE_API_SECRET 环境变量配置站点和账号凭据。')
    publisher=Publisher(*credentials,allow_local=args.allow_local_http)
    sent=0
    try:
        info=publisher.call('rehab.live_ingest.get_ingest',dict(name=args.course))
        if info['status']!='Live':
            raise RuntimeError('请先在直播中心开启已审核课程。')
        start=int(info['next_sequence'])
        verified_prefix=False
        while True:
            if not args.playlist.exists():
                time.sleep(1)
                continue
            files,ended=local_segments(args.playlist)
            current=start+sent
            indexes=[int(p.stem[4:]) for p in files]
            if indexes and not verified_prefix:
                if indexes[0]>start:
                    raise RuntimeError('本地起始序号超过接收端进度，不能跳过视频分片。')
                if start and indexes[0]==start and not args.discontinuity:
                    raise RuntimeError('新的本地时间线须显式声明不连续，或继续使用原始完整清单。')
                if start and indexes[0]<start:
                    if start-1 not in indexes:
                        if ended:
                            raise RuntimeError('本地已结束清单缺少接收端原有进度，不能结束课程。')
                        time.sleep(1)
                        continue
                    previous=files[indexes.index(start-1)]
                    if hashlib.sha256(previous.read_bytes()).hexdigest()!=info['last_sha256']:
                        raise RuntimeError('本地上一分片与已接收字节不一致，禁止把另一段视频当作断线续传。')
                verified_prefix=True
            for file in [p for p in files if int(p.stem[4:])>=current]:
                sequence=start+sent
                result=None
                for attempt in range(3):
                    try:
                        result=publisher.call('rehab.live_ingest.upload_segment',dict(name=args.course,sequence=sequence,
                            discontinuity='true' if args.discontinuity and int(file.stem[4:])==indexes[0] else 'false'),file)
                        break
                    except requests.RequestException:
                        if attempt==2:
                            raise RuntimeError('视频上传连接失败，未越过失败分片；修复网络后可安全重试。') from None
                        time.sleep(1)
                if result['next_sequence']!=sequence+1:
                    raise RuntimeError('接收序号与当前推流进度不一致，请停止其他重复推流进程。')
                sent+=1
                if sent==1 or sent%20==0:
                    print(json.dumps(dict(uploaded_segments=sent,next_sequence=sequence+1)),flush=True)
            if ended:
                if not files:
                    raise RuntimeError('本地录像没有实际视频分片。')
                if args.finish:
                    state=publisher.call('rehab.live_api.get_course',dict(name=args.course))
                    publisher.call('rehab.live_api.change_course',dict(name=args.course,expected_modified=state['course']['modified'],
                        action='finish',reason='推流端已读取完成标记，全部实际分片接收完成。'))
                print(json.dumps(dict(completed=True,uploaded_segments=sent,course_finished=args.finish)),flush=True)
                return
            time.sleep(1)
    finally:
        publisher.close()


if __name__=='__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, requests.RequestException) as error:
        # Do not include URL/credential-bearing transport exception text.
        print(str(error) if isinstance(error,(RuntimeError,ValueError)) else '本地文件或网络连接失败；推流已停止。')
        raise SystemExit(1)
