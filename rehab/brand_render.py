"""Local, data-only layout rendering. No uploaded SVG, URLs, scripts or shell."""
from io import BytesIO
from pathlib import Path
import base64,hashlib,math,time
from xml.etree.ElementTree import Element,SubElement,tostring,register_namespace
from rehab.brand_rules import normalize,resolve,image_names,text_value

FONT='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
BOLD='/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
NS='http://www.w3.org/2000/svg'
register_namespace('',NS)

class BrandRenderError(ValueError):pass

def lines(text,font,width):
    values=[]
    for paragraph in text.replace('\t','    ').split('\n'):
        line=''
        for char in paragraph:
            if font.getlength(char)>width:raise BrandRenderError('文字框比单个文字还窄，请扩大文本框或缩小字号。')
            if line and font.getlength(line+char)>width:values.append(line);line=''
            line+=char
        values.append(line)
    return values

def prepare_inputs(inputs):
    from PIL import Image
    result={}
    for name,row in inputs.items():
        raw=row['data']
        if not isinstance(raw,bytes) or not 0<len(raw)<=25*1024*1024 or hashlib.sha256(raw).hexdigest()!=row['sha256']:raise BrandRenderError('原始图片字节已经变化。')
        with Image.open(BytesIO(raw)) as im:
            if im.format not in ('PNG','JPEG','WEBP') or getattr(im,'n_frames',1)!=1 or im.width>4096 or im.height>4096 or im.width*im.height>16000000:raise BrandRenderError('仅可使用已核对的静态PNG、JPEG或WebP图片。')
            im.verify()
        result[name]=raw
    return result

def image_for(raw,w,h):
    from PIL import Image
    with Image.open(BytesIO(raw)) as im:
        im=im.convert('RGBA');im.thumbnail((w,h),Image.Resampling.LANCZOS);im.info.clear();return im.copy()

def rgba(value,opacity):return tuple(bytes.fromhex(value[1:]))+(round(opacity*255/100),)

def page_render(page,value,inputs,deadline):
    from PIL import Image,ImageDraw,ImageFont
    palette=value['palette'];w,h=page['width'],page['height'];background=resolve(page['background'],palette);canvas=Image.new('RGBA',(w,h),rgba(background,100));svg=Element('{'+NS+'}svg',dict(width=f'{w*25.4/page["dpi"]:.6f}mm',height=f'{h*25.4/page["dpi"]:.6f}mm',viewBox=f'0 0 {w} {h}'))
    SubElement(svg,'{'+NS+'}title').text=value['title']+' — '+page['name'];SubElement(svg,'{'+NS+'}rect',dict(x='0',y='0',width=str(w),height=str(h),fill=background))
    for layer in page['layers']:
        if time.monotonic()>deadline:raise BrandRenderError('本次排版超过处理期限，请减少画板、图片或图层。')
        surface=Image.new('RGBA',(w,h));draw=ImageDraw.Draw(surface);kind=layer['type'];opacity=layer['opacity'];group=SubElement(svg,'{'+NS+'}g',dict(id='layer-'+layer['id'],opacity=str(opacity/100)));SubElement(group,'{'+NS+'}title').text=layer['name']
        if kind=='Text':
            font=ImageFont.truetype(BOLD if layer['bold'] else FONT,layer['font_size'],index=2)
            if font.getname()[0]!='Noto Sans CJK SC':raise BrandRenderError('排版所需的简体中文字体版本不匹配。')
            parts=lines(text_value(layer,value),font,layer['width']);ascent,descent=font.getmetrics();step=math.ceil((ascent+descent)*layer['line_height']/100)
            if (len(parts)-1)*step+ascent+descent>layer['height']:raise BrandRenderError('文字超出文本框高度，请扩大文本框、缩小字号或减少文字。')
            fill=resolve(layer['color'],palette)
            for i,line in enumerate(parts):
                length=font.getlength(line);offset=0 if layer['align']=='Left' else (layer['width']-length)/(2 if layer['align']=='Center' else 1);x=layer['x']+offset;y=layer['y']+i*step
                draw.text((x,y),line,font=font,fill=rgba(fill,100),anchor='la')
                node=SubElement(group,'{'+NS+'}text',dict(x=str(round(x,3)),y=str(y+ascent),fill=fill,**{'font-family':'Noto Sans CJK SC,Noto Sans CJK JP,sans-serif','font-size':str(layer['font_size']),'font-weight':'700' if layer['bold'] else '400','xml:space':'preserve'}));node.text=line
        elif kind=='Image':
            raw=inputs[layer['asset']];im=image_for(raw,layer['width'],layer['height']);x=layer['x']+(layer['width']-im.width)//2;y=layer['y']+(layer['height']-im.height)//2;surface.alpha_composite(im,(x,y));out=BytesIO();im.save(out,format='PNG');data=base64.b64encode(out.getvalue()).decode('ascii');im.close()
            SubElement(group,'{'+NS+'}image',dict(x=str(x),y=str(y),width=str(im.width),height=str(im.height),href='data:image/png;base64,'+data))
        else:
            fill=resolve(layer['fill'],palette);stroke=resolve(layer['stroke'],palette);thickness=layer['stroke_width'];common=dict(fill=fill,stroke=stroke,**{'stroke-width':str(thickness)})
            if kind=='Polygon':
                points=[(p['x'],p['y']) for p in layer['points']];draw.polygon(points,fill=rgba(fill,100));
                if thickness:draw.line(points+[points[0]],fill=rgba(stroke,100),width=thickness,joint='curve')
                SubElement(group,'{'+NS+'}polygon',dict(points=' '.join(str(x)+','+str(y) for x,y in points),**common))
            else:
                x,y,a,b=layer['x'],layer['y'],layer['width'],layer['height'];bounds=(x,y,x+a-1,y+b-1);fn=draw.rectangle if kind=='Rectangle' else draw.ellipse;fn(bounds,fill=rgba(fill,100),outline=rgba(stroke,100) if thickness else None,width=thickness or 1)
                if kind=='Rectangle':SubElement(group,'{'+NS+'}rect',dict(x=str(x+thickness/2),y=str(y+thickness/2),width=str(a-thickness),height=str(b-thickness),**common))
                else:SubElement(group,'{'+NS+'}ellipse',dict(cx=str(x+a/2),cy=str(y+b/2),rx=str((a-thickness)/2),ry=str((b-thickness)/2),**common))
        if opacity!=100:surface.putalpha(surface.getchannel('A').point(lambda a:round(a*opacity/100)))
        canvas.alpha_composite(surface);surface.close()
    raw=BytesIO();canvas.save(raw,format='PNG',dpi=(page['dpi'],page['dpi']));svg_bytes=tostring(svg,encoding='utf-8',xml_declaration=True)
    return canvas,raw.getvalue(),svg_bytes

def render(value,inputs,maximum,confirm=True):
    value=normalize(value,confirm);prepared=prepare_inputs(inputs)
    if set(prepared)!=set(image_names(value)):raise BrandRenderError('图片来源与本版设计不一致。')
    if not all(Path(p).is_file() for p in (FONT,BOLD)):raise BrandRenderError('品牌设计中文字体尚未就绪。')
    if type(maximum) is not int or not 1024<=maximum<=25*1024*1024:raise BrandRenderError('导出大小设置无效。')
    result=[];images=[];deadline=time.monotonic()+30
    try:
        for page in value['pages']:
            image,png,svg=page_render(page,value,prepared,deadline);images.append((image.convert('RGB'),page['dpi']));image.close()
            for kind,data,mime,extension in (('PNG',png,'image/png','png'),('SVG',svg,'image/svg+xml','svg')):
                if len(data)>maximum:raise BrandRenderError('导出文件超过站点上限，请缩小画板或减少图片；本次没有生成正式素材。')
                result.append(dict(page=page['id'],format=kind,data=data,mime_type=mime,extension=extension,width=page['width'],height=page['height'],media_kind='Image' if kind=='PNG' else 'Document'))
        # PDF is a self-contained print proof; editable vectors/text are in SVG.
        # Each page carries its own physical dimensions through its dpi value.
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.utils import ImageReader
        out=BytesIO();pdf=Canvas(out,pageCompression=1);pdf.setTitle(value['title']);pdf.setAuthor('');pdf.setSubject('')
        for image,dpi in images:
            if time.monotonic()>deadline:raise BrandRenderError('排版超过处理期限，请减少画板或图层。')
            width,height=image.width*72/dpi,image.height*72/dpi;pdf.setPageSize((width,height));pdf.drawImage(ImageReader(image),0,0,width,height);pdf.showPage()
        pdf.save();data=out.getvalue()
        if len(data)>maximum:raise BrandRenderError('PDF超过站点文件上限，本次没有生成正式素材。')
        result.append(dict(page='',format='PDF',data=data,mime_type='application/pdf',extension='pdf',width=0,height=0,media_kind='Document'));return result
    finally:
        for image,_ in images:image.close()
