"""Bounded editable brand layouts, not executable SVG or medical content."""
import json,re,unicodedata
from rehab.patient_portal_rules import canonical,digest

DESIGN='Rehab Brand Design'
EVENT='Rehab Brand Event'
OUTPUT='Rehab Brand Output'
SCHEMA='rehab-brand-v1'
PRESETS={'PosterPortrait':(1080,1920,144),'PosterLandscape':(1920,1080,144),'A4Portrait':(2480,3508,300),'Namecard':(1063,638,300),'Doorplate':(2362,945,300)}

def obj(v,keys,label):
    if not isinstance(v,dict) or set(v)!=set(keys):raise ValueError(label+'字段不完整或包含不支持的内容。')
    return v

def string(v,label,limit=140,blank=False):
    if not isinstance(v,str) or len(v)>limit or any((unicodedata.category(c) in ('Cs','Cc') and c not in '\n\t') or ord(c) in (65534,65535) for c in v) or (not blank and not v.strip()):raise ValueError(label+'无效。')
    return v

def integer(v,label,lo,hi):
    if type(v) is not int or not lo<=v<=hi:raise ValueError(label+'超出范围。')
    return v

def identity(v):
    if not isinstance(v,str) or not re.fullmatch('[a-z0-9]{8,40}',v):raise ValueError('画板或图层身份无效。')
    return v

def color(v,palette):
    if isinstance(v,str) and (re.fullmatch('#[0-9a-fA-F]{6}',v) or v.startswith('@') and v[1:] in palette):return v.upper() if v.startswith('#') else v
    raise ValueError('颜色须为六位颜色值或本设计的品牌配色。')

def normalize(value,confirm=True):
    if isinstance(value,str):
        if len(value.encode('utf-8'))>256*1024:raise ValueError('设计超过256KB，请减少图层或文字。')
        value=json.loads(value)
    v=obj(value,('schema','title','brand_name','palette','pages','rights_basis','rights_note','no_patient_information'),'品牌设计')
    string(v['title'],'设计名称',200);string(v['brand_name'],'品牌名称',100);string(v['rights_note'],'权属或授权依据',3000)
    if v['schema']!=SCHEMA or v['rights_basis'] not in ('Original','Permission') or type(v['no_patient_information']) is not bool:raise ValueError('设计类型、权属或核对声明无效。')
    if confirm and v['no_patient_information'] is not True:raise ValueError('请明确核对设计文字和素材均无可识别患者信息。')
    palette={}
    if not isinstance(v['palette'],list) or not 1<=len(v['palette'])<=8:raise ValueError('每份设计须有1至8项品牌配色。')
    for row in v['palette']:
        p=obj(row,('id','name','color'),'品牌配色');key=identity(p['id'])
        if key in palette:raise ValueError('品牌配色身份不能重复。')
        palette[key]=dict(id=key,name=string(p['name'],'配色名称',40),color=color(p['color'],{}))
    if not isinstance(v['pages'],list) or not 1<=len(v['pages'])<=4:raise ValueError('每版设计须有1至4个画板。')
    pages=[];ids=set();words=0
    for row in v['pages']:
        p=obj(row,('id','name','width','height','dpi','background','layers'),'画板');key=identity(p['id'])
        w=integer(p['width'],'画板宽度',320,4000);h=integer(p['height'],'画板高度',240,4000)
        if w*h>9000000:raise ValueError('每个画板最多900万像素。')
        if key in ids:raise ValueError('画板和图层身份不能重复。')
        ids.add(key);layers=[]
        if not isinstance(p['layers'],list) or len(p['layers'])>60:raise ValueError('每个画板最多60个图层。')
        for item in p['layers']:
            if not isinstance(item,dict) or item.get('type') not in ('Text','Rectangle','Ellipse','Image','Polygon'):raise ValueError('请选择支持的文字、图形或私有图片。')
            kind=item['type'];common=('id','type','name','opacity');extra={'Text':('x','y','width','height','text','binding','font_size','bold','align','line_height','color'),'Rectangle':('x','y','width','height','fill','stroke','stroke_width'),'Ellipse':('x','y','width','height','fill','stroke','stroke_width'),'Image':('x','y','width','height','asset'),'Polygon':('points','fill','stroke','stroke_width')}[kind]
            a=obj(item,(*common,*extra),'图层');name=identity(a['id'])
            if name in ids:raise ValueError('画板和图层身份不能重复。')
            ids.add(name);out=dict(id=name,type=kind,name=string(a['name'],'图层名称',80),opacity=integer(a['opacity'],'不透明度',0,100))
            if kind!='Polygon':
                x=integer(a['x'],'横坐标',0,w-1);y=integer(a['y'],'纵坐标',0,h-1);width=integer(a['width'],'图层宽度',1,w);height=integer(a['height'],'图层高度',1,h)
                if x+width>w or y+height>h:raise ValueError('图层须完整位于画板内。')
                out.update(x=x,y=y,width=width,height=height)
            else:
                if not isinstance(a['points'],list) or not 3<=len(a['points'])<=64:raise ValueError('多边形须有3至64个顶点。')
                points=[]
                for point in a['points']:
                    point=obj(point,('x','y'),'顶点');points.append(dict(x=integer(point['x'],'顶点横坐标',0,w-1),y=integer(point['y'],'顶点纵坐标',0,h-1)))
                area=sum(c['x']*d['y']-d['x']*c['y'] for c,d in zip(points,points[1:]+points[:1]))
                if area==0:raise ValueError('多边形须围成有效区域。')
                out['points']=points
            if kind=='Text':
                string(a['text'],'设计文字',2000,True);binding=a['binding']
                if binding not in ('Literal','BrandName') and binding not in {part+':'+k for k in palette for part in ('PaletteName','PaletteHex')}:raise ValueError('文字关联须为本设计的品牌名称或配色。')
                if binding!='Literal' and a['text']!='':raise ValueError('关联文字不能夹带未显示的手写内容。')
                words+=len(text_value(a,v))
                if type(a['bold']) is not bool or a['align'] not in ('Left','Center','Right'):raise ValueError('文字样式或对齐无效。')
                out.update(text=a['text'],binding=binding,font_size=integer(a['font_size'],'字号',8,300),bold=a['bold'],align=a['align'],line_height=integer(a['line_height'],'行高百分比',100,220),color=color(a['color'],palette))
            elif kind=='Image':out['asset']=string(a['asset'],'本任务图片编号')
            else:
                thickness=integer(a['stroke_width'],'描边宽度',0,60)
                if kind!='Polygon' and thickness*2>min(out['width'],out['height']):raise ValueError('描边过宽，请减小描边或扩大图形。')
                out.update(fill=color(a['fill'],palette),stroke=color(a['stroke'],palette),stroke_width=thickness)
            layers.append(out)
        if confirm and not any(a['opacity']>0 and (a['type']!='Text' or text_value(a,v).strip()) for a in layers):raise ValueError('每个正式画板须至少有一项可见的文字、图形或图片。')
        pages.append(dict(id=key,name=string(p['name'],'画板名称',80),width=w,height=h,dpi=integer(p['dpi'],'印刷分辨率',72,600),background=color(p['background'],palette),layers=layers))
    if words>20000 or len(image_names({'pages':pages}))>8:raise ValueError('每版最多2万字和8份不同的原始图片。')
    out=dict(schema=SCHEMA,title=string(v['title'],'设计名称',200),brand_name=string(v['brand_name'],'品牌名称',100),palette=list(palette.values()),pages=pages,rights_basis=v['rights_basis'],rights_note=string(v['rights_note'],'权属或授权依据',3000),no_patient_information=v['no_patient_information'])
    if len(canonical(out).encode())>256*1024:raise ValueError('设计超过256KB。')
    return out

def image_names(v):return sorted({a['asset'] for p in v['pages'] for a in p['layers'] if a['type']=='Image'})

def resolve(value,palette):return next(p['color'] for p in palette if value=='@'+p['id']) if value.startswith('@') else value

def output_slots(v):return [(p['id'],kind) for p in v['pages'] for kind in ('PNG','SVG')]+[('', 'PDF')]

def text_value(layer,value):
    binding=layer['binding']
    if binding=='Literal':return layer['text']
    if binding=='BrandName':return value['brand_name']
    kind,key=binding.split(':',1);row=next(p for p in value['palette'] if p['id']==key);return row['name' if kind=='PaletteName' else 'color']
