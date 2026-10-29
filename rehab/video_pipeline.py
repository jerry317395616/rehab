"""Bounded sequential FFmpeg rendering of inspected private local copies."""
from pathlib import Path
from decimal import Decimal,InvalidOperation
import hashlib,json,os,selectors,subprocess,time,unicodedata
from rehab.video_edit_rules import normalize,CANVASES,total_ms

FFMPEG='/usr/bin/ffmpeg'
FFPROBE='/usr/bin/ffprobe'
FONT='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'


class RenderError(Exception):pass
class RenderCancelled(RenderError):pass


def seconds(ms):return str(Decimal(ms)/1000)


def _local(root,path):
    root=Path(root).resolve();path=Path(path)
    if not path.is_absolute() or path.is_symlink() or path.resolve().parent!=root or not __import__('re').fullmatch('[a-z0-9_.-]+',path.name):raise RenderError('invalid_local_path')
    return path


def probe(path,timeout=20):
    try:
        r=subprocess.run([FFPROBE,'-v','error','-protocol_whitelist','file,pipe','-show_entries','format=duration,format_name:stream=codec_type,codec_name,width,height,channels,sample_rate','-of','json',str(path)],check=True,capture_output=True,text=True,timeout=timeout)
        if len(r.stdout)>65536:raise ValueError()
        value=json.loads(r.stdout);videos=[s for s in value.get('streams',[]) if s.get('codec_type')=='video'];audio=[s for s in value.get('streams',[]) if s.get('codec_type')=='audio']
        duration=Decimal(value['format']['duration'])
        if len(videos)!=1 or len(audio)>1 or not duration.is_finite() or not 0<duration<=7200 or videos[0].get('codec_name') not in ('h264','vp8','vp9','av1'):raise ValueError()
        v=videos[0]
        if not 0<v.get('width',0)<=3840 or not 0<v.get('height',0)<=3840:raise ValueError()
        if audio and (not 0<int(audio[0].get('channels',0))<=8 or not 0<int(audio[0].get('sample_rate',0))<=192000):raise ValueError()
        return dict(duration_ms=int(duration*1000),width=v['width'],height=v['height'],has_audio=bool(audio),video_codec=v['codec_name'],audio_codec=audio[0]['codec_name'] if audio else None)
    except (OSError,ValueError,KeyError,TypeError,InvalidOperation,subprocess.SubprocessError):raise RenderError('invalid_video') from None


def wrap(text,columns):
    lines=[];line='';width=0
    for c in text.replace('\t','    '):
        size=2 if unicodedata.east_asian_width(c) in ('W','F') else 1
        if c=='\n':lines.append(line);line='';width=0;continue
        if line and width+size>columns:lines.append(line);line='';width=0
        line+=c;width+=size
    if line:lines.append(line)
    return '\n'.join(lines)


def segment_command(value,clip,source,output,root,index,has_audio,limit):
    root=Path(root).resolve();source=_local(root,source);output=_local(root,output);w,h=CANVASES[value['canvas']];duration=clip['end_ms']-clip['start_ms'];size=max(15,round(min(w,h)/24));vf=f'trim=duration={seconds(duration)},setpts=PTS-STARTPTS,scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=25,format=yuv420p'
    for number,cue in enumerate(clip['captions']):
        path=_local(root,root/f'caption-{index}-{number}.txt');path.write_text(wrap(cue['text'],max(12,(w-64)*2//size)),encoding='utf-8');path.chmod(0o600)
        vf+=f",drawtext=fontfile={FONT}:textfile={path.name}:expansion=none:fontcolor=white:fontsize={size}:box=1:boxcolor=black@0.6:boxborderw=8:x=(w-text_w)/2:y=h-text_h-24:enable='gte(t,{seconds(cue['start_ms'])})*lt(t,{seconds(cue['end_ms'])})'"
    use_audio=has_audio and clip['volume_percent']>0
    command=['/usr/bin/prlimit',f'--as={3*1024**3}','--cpu=540',f'--fsize={limit+4096}','--',FFMPEG,'-nostdin','-hide_banner','-loglevel','error','-nostats','-threads','2','-filter_threads','1','-filter_complex_threads','1','-protocol_whitelist','file,pipe','-ss',seconds(clip['start_ms']),'-i',str(source)]
    if not use_audio:command+=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
    command+=['-map','0:v:0','-map','0:a:0' if use_audio else '1:a:0','-vf',vf,'-af',f'atrim=duration={seconds(duration)},asetpts=PTS-STARTPTS,volume={Decimal(clip["volume_percent"])/100 if use_audio else 0},aresample=48000,apad','-t',seconds(duration),'-ac','2','-ar','48000','-c:v','libx264','-threads','2','-preset','veryfast','-crf','23' if value['quality']=='Standard' else '28','-c:a','aac','-b:a','96k' if value['quality']=='Standard' else '64k','-map_metadata','-1','-map_chapters','-1','-sn','-dn','-movflags','+faststart','-progress','pipe:1','-n',str(output)]
    return command


def run(command,output,limit,deadline,progress,check):
    """Drain bounded progress; cancellation and deadline do not wait for EOF."""
    log=Path(output).with_suffix('.log');process=None
    try:
        with log.open('xb') as stderr:
            process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=stderr,start_new_session=True,bufsize=0,cwd=Path(output).parent)
            os.set_blocking(process.stdout.fileno(),False);selector=selectors.DefaultSelector();selector.register(process.stdout,selectors.EVENT_READ);buffer=b'';last=0
            try:
                while True:
                    if time.monotonic()>deadline:raise RenderError('render_timeout')
                    if Path(output).exists() and Path(output).stat().st_size>limit:raise RenderError('output_too_large')
                    check()
                    for key,_ in selector.select(.25):
                        data=os.read(key.fileobj.fileno(),65536)
                        if not data:selector.unregister(key.fileobj);continue
                        buffer+=data
                        if len(buffer)>65536:raise RenderError('invalid_progress')
                        while b'\n' in buffer:
                            line,buffer=buffer.split(b'\n',1)
                            if line.startswith(b'out_time_us='):
                                try:at=max(0,int(line.split(b'=',1)[1])//1000)
                                except ValueError:continue
                                if at>=last:last=at;progress(at)
                    code=process.poll()
                    if code is not None and not selector.get_map():break
                if code:raise RenderError('encoder_failed')
            finally:selector.close()
        if not Path(output).is_file() or not 0<Path(output).stat().st_size<=limit:raise RenderError('output_too_large')
    finally:
        if process and process.poll() is None:
            try:os.killpg(process.pid,__import__('signal').SIGTERM);process.wait(timeout=3)
            except subprocess.TimeoutExpired:os.killpg(process.pid,__import__('signal').SIGKILL);process.wait(timeout=3)
        if process and process.stdout:process.stdout.close()


def render(value,inputs,root,limit,progress=lambda value:None,check=lambda:None,budget=600):
    value=normalize(value);root=Path(root).resolve();deadline=time.monotonic()+budget
    if not root.is_dir() or root.is_symlink() or not isinstance(limit,int) or not 1024<=limit<=25*1024*1024:raise RenderError('invalid_render_scope')
    if any(c['captions'] for c in value['clips']) and not Path(FONT).is_file():raise RenderError('font_unavailable')
    inspected={};paths={};segments=[];done=0;total=total_ms(value)
    for key,row in inputs.items():
        check()
        if time.monotonic()>=deadline:raise RenderError('render_timeout')
        path=_local(root,row['path']);data=path.read_bytes()
        if not data or len(data)>25*1024*1024 or hashlib.sha256(data).hexdigest()!=row['sha256']:raise RenderError('source_changed')
        inspected[key]=probe(path,timeout=max(1,min(20,deadline-time.monotonic())));paths[key]=path
    for i,clip in enumerate(value['clips']):
        check();info=inspected.get(clip['asset']);duration=clip['end_ms']-clip['start_ms']
        if not info or clip['end_ms']>info['duration_ms']:raise RenderError('invalid_clip_range')
        output=_local(root,root/f'clip-{i:02}.mp4')
        command=segment_command(value,clip,paths[clip['asset']],output,root,i,info['has_audio'],limit)
        run(command,output,limit,deadline,lambda at:progress(min(990,(done+min(at,duration))*990//total)),check)
        actual=probe(output,timeout=max(1,min(20,deadline-time.monotonic())))
        if abs(actual['duration_ms']-duration)>120:raise RenderError('segment_duration_mismatch')
        segments.append(output);done+=duration;progress(done*990//total)
    manifest=_local(root,root/'concat.txt');manifest.write_text(''.join("file '"+p.name+"'\n" for p in segments),encoding='ascii');manifest.chmod(0o600);output=_local(root,root/'output.mp4')
    command=['/usr/bin/prlimit',f'--as={1024**3}',f'--fsize={limit+4096}','--',FFMPEG,'-nostdin','-hide_banner','-loglevel','error','-nostats','-protocol_whitelist','file,pipe','-f','concat','-safe','1','-i',str(manifest),'-map','0:v:0','-map','0:a:0','-c','copy','-map_metadata','-1','-map_chapters','-1','-movflags','+faststart','-progress','pipe:1','-n',str(output)]
    run(command,output,limit,deadline,lambda at:None,check);info=probe(output)
    if abs(info['duration_ms']-total)>120*len(segments) or info['video_codec']!='h264' or info['audio_codec']!='aac' or (info['width'],info['height'])!=CANVASES[value['canvas']]:raise RenderError('output_validation_failed')
    check();return output,info
