"""Explicit local video timelines. No URLs, commands or filters in the protocol."""
import json,re
from rehab.assessment_rules import integer,validate_note

EDIT='Rehab Video Edit'
EVENT='Rehab Video Edit Event'
SCHEMA='rehab-video-edit-v1'
CANVASES={'Landscape720':(1280,720),'Portrait720':(720,1280),'Square720':(720,720),'Landscape360':(640,360),'Portrait360':(360,640)}
MAX_CLIPS=12
MAX_DURATION_MS=1200000
STATES=('Draft','Queued','Running','Ready','Failed','Cancelled')


def note(value,label,maximum=140):return validate_note(value,label,required=True,maximum=maximum)


def number(value,label,low,high):
    result=integer(value,label)
    if not low<=result<=high:raise ValueError(label+'超出支持范围。')
    return result


def fields(value,keys):
    if not isinstance(value,dict) or set(value)!=set(keys):raise ValueError('请完整填写视频剪辑内容；不接受自定义命令或滤镜。')


def normalize(value):
    if isinstance(value,str):
        if len(value)>100000:raise ValueError('剪辑内容过大。')
        try:value=json.loads(value)
        except ValueError:raise ValueError('剪辑内容无效。') from None
    fields(value,('schema','title','canvas','quality','clips','rights_basis','rights_note','no_patient_information'))
    if value['schema']!=SCHEMA or not isinstance(value['canvas'],str) or value['canvas'] not in CANVASES or value['quality'] not in ('Standard','Small'):raise ValueError('视频画幅或画质无效。')
    if value['rights_basis'] not in ('Original','Permission') or value['no_patient_information'] is not True:raise ValueError('须明确素材权属并核对不包含可识别患者信息。')
    clips=value['clips']
    if not isinstance(clips,list) or not 1<=len(clips)<=MAX_CLIPS:raise ValueError('每版须明确选择1至12个视频片段。')
    result=[];seen=set();total=0
    for clip in clips:
        fields(clip,('id','asset','start_ms','end_ms','volume_percent','captions'))
        identity=clip['id']
        if not isinstance(identity,str) or not re.fullmatch('[a-f0-9]{16,32}',identity) or identity in seen:raise ValueError('片段身份无效或重复。')
        seen.add(identity);start=number(clip['start_ms'],'片段开始毫秒',0,7200000);end=number(clip['end_ms'],'片段结束毫秒',start+500,7200000)
        duration=end-start;total+=duration
        captions=clip['captions']
        if not isinstance(captions,list) or len(captions)>20:raise ValueError('每段最多20条字幕。')
        cues=[]
        for cue in captions:
            fields(cue,('start_ms','end_ms','text'));a=number(cue['start_ms'],'字幕开始毫秒',0,duration-1);b=number(cue['end_ms'],'字幕结束毫秒',a+1,duration)
            text=note(cue['text'],'字幕正文',80)
            if any(ord(c)<32 and c not in ('\n','\t') for c in text):raise ValueError('字幕含无效控制字符。')
            cues.append(dict(start_ms=a,end_ms=b,text=text))
        cues.sort(key=lambda c:(c['start_ms'],c['end_ms']))
        if any(a['end_ms']>b['start_ms'] for a,b in zip(cues,cues[1:])):raise ValueError('同一片段字幕不能重叠，请先调整字幕时段。')
        result.append(dict(id=identity,asset=note(clip['asset'],'视频素材编号'),start_ms=start,end_ms=end,volume_percent=number(clip['volume_percent'],'片段音量百分比',0,200),captions=cues))
    if total>MAX_DURATION_MS:raise ValueError('单版成片最多20分钟，请缩短所选片段。')
    return dict(schema=SCHEMA,title=note(value['title'],'剪辑版本名称'),canvas=value['canvas'],quality=value['quality'],clips=result,rights_basis=value['rights_basis'],rights_note=note(value['rights_note'],'成片权属依据',3000),no_patient_information=True)


def total_ms(value):return sum(c['end_ms']-c['start_ms'] for c in value['clips'])


def sources(value,metadata):
    """Every source is supplied by the permission-checked private asset reader."""
    for clip in value['clips']:
        row=metadata.get(clip['asset'])
        if not row or row['media_kind']!='Video' or not row['no_patient_information']:raise ValueError('只能使用本任务内已经核对的完整视频素材。')
        if clip['end_ms']>row['duration_ms']:raise ValueError('片段结束超出原素材实际时长。')
        if row['rights_basis']=='Permission' and value['rights_basis']=='Original':raise ValueError('含授权素材的成片不能改称全部原创，请明确继承授权依据。')
    return value


def split_clip(clip,source_ms,new_id):
    """Split without losing a cue crossing the cut; intervals remain half-open."""
    if not clip['start_ms']+500<=source_ms<=clip['end_ms']-500:raise ValueError('分割后每段须至少半秒。')
    offset=source_ms-clip['start_ms'];first={**clip,'end_ms':source_ms,'captions':[]};second={**clip,'id':new_id,'start_ms':source_ms,'captions':[]}
    for cue in clip['captions']:
        a,b=cue['start_ms'],cue['end_ms']
        if a<offset:first['captions'].append({**cue,'end_ms':min(b,offset)})
        if b>offset:second['captions'].append({**cue,'start_ms':max(a,offset)-offset,'end_ms':b-offset})
    return first,second
