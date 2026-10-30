"""Export review drafts and byte-exact source evidence; never assert registration eligibility."""
import argparse,ast,hashlib,json,re,subprocess,zipfile
from pathlib import Path
from docx import Document
from docx.shared import Inches,Pt,RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

GROUPS={
 'A':dict(title='中医康复综合管理系统',manual='协同管理技术与操作说明.md',prefixes=('assessment','patient_center','clinical_api','workflow','scheduling','schedule_','followup','state','care_','clinical_time','course_','nursing_'),
          ui=('patient_center','assessment_workbench','schedule_workbench','followups','care_workbench','course_workbench','nursing_workbench'),doctypes=('rehab_order','rehab_order_event','rehab_assessment','rehab_treatment_task','rehab_followup','rehab_tcm','rehab_care_','rehab_clinical','rehab_course','rehab_nursing')),
 'B':dict(title='中医康复患者服务系统',manual='患者服务技术与操作说明.md',prefixes=('patient_portal','patient_message','patient_identity','patient_feedback','patient_visit','patient_service','arrival_pass','assistant_patient','consent_'),
          ui=('patient_portal','patient_message','patient_actions','patient_access','arrival_pass','consent_patient','consent_document','assistant_widget'),doctypes=('rehab_patient_access','rehab_patient_message','rehab_patient_contact','rehab_patient_identity','rehab_patient_service','rehab_patient_feedback','rehab_patient_visit','rehab_arrival_pass','rehab_consent_')),
}
RUNTIME_VERSION='0.122.0'

def sha(b):return hashlib.sha256(b).hexdigest()
def git(repo,*args):return subprocess.check_output(['git','-C',str(repo),*args])
def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def selected(path,c):
 p=Path(path)
 if c['title']=='中医康复患者服务系统' and path in ('rehab/www/rehab-patient.html','rehab/www/rehab_patient.py'):return True
 if p.parent.as_posix()=='rehab' and p.suffix=='.py':return p.stem.startswith(c['prefixes'])
 if path.startswith(('rehab/public/js/','rehab/public/css/')):return p.stem.startswith(c['ui'])
 if path.startswith('rehab/rehab/doctype/') and p.suffix in ('.py','.json','.js'):return path.split('/')[3].startswith(c['doctypes'])
 if path.startswith('rehab/rehab/page/') and p.suffix in ('.py','.json','.js'):return any(path.split('/')[3].startswith('rehab_'+x) for x in c['ui'])
 return False

def render_manual(source,target,title,revision):
 doc=Document();s=doc.sections[0];s.page_width=Inches(8.5);s.page_height=Inches(11)
 s.top_margin=s.bottom_margin=Inches(.75);s.left_margin=s.right_margin=Inches(.85)
 for name in ['Normal','Title','Heading 1','Heading 2']:
  style=doc.styles[name];style.font.name='Noto Sans CJK SC';style._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'Noto Sans CJK SC');style.font.color.rgb=RGBColor.from_string('000000')
 normal=doc.styles['Normal'];normal.font.size=Pt(10.5);normal.paragraph_format.line_spacing=1.25;normal.paragraph_format.space_after=Pt(7)
 doc.styles['Title'].font.size=Pt(20);doc.styles['Heading 1'].font.size=Pt(14);doc.styles['Heading 1'].paragraph_format.space_before=Pt(15)
 for style in doc.styles:
  for border in list(style.element.iter(qn('w:pBdr'))):border.getparent().remove(border)
 head=s.header.paragraphs[0];head.text=title+'  技术材料  rehab '+RUNTIME_VERSION;head.style='Caption';head.runs[0].font.size=Pt(8);head.runs[0].font.color.rgb=RGBColor.from_string('555555')
 foot=s.footer.paragraphs[0];foot.alignment=2;foot.add_run('源码基线 '+revision[:12]+'   第 ')
 fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');foot._p.append(fld);foot.add_run(' 页')
 for block in source.decode('utf-8').strip().split('\n\n'):
  if block.startswith('# '):doc.add_paragraph(block[2:],style='Title')
  elif block.startswith('## '):doc.add_paragraph(block[3:],style='Heading 1')
  else:doc.add_paragraph(block.replace('\n',''))
 doc.core_properties.title=title+' 技术与操作说明';doc.core_properties.subject='标书20.1技术材料工作稿';doc.core_properties.author='待采购人确认';doc.save(target)

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--repo',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--revision',required=True);a=ap.parse_args();repo=a.repo.resolve();out=a.output.resolve()
 assert out!=repo and not out.is_relative_to(repo),'Output must be outside source checkout'
 assert not out.exists(),'Use a fresh output directory to preserve prior evidence';out.mkdir(parents=True)
 revision=git(repo,'rev-parse',a.revision+'^{commit}').decode().strip()
 names=git(repo,'ls-tree','-rz','--name-only',revision).decode().split('\0');names=sorted(n for n in names if n)
 blobs={n:git(repo,'show',revision+':'+n) for n in names};assert ('"'+RUNTIME_VERSION+'"').encode() in blobs['rehab/__init__.py']
 assert not any(Path(n).name in ('site_config.json','common_site_config.json') or n.startswith(('.git/','private/')) for n in names)
 canonical=out/('rehab_'+RUNTIME_VERSION+'_完整源码.zip')
 with zipfile.ZipFile(canonical,'w',zipfile.ZIP_DEFLATED) as z:
  for n,b in blobs.items():z.writestr(n,b)
 full={n:dict(bytes=len(b),sha256=sha(b)) for n,b in blobs.items()};dump(out/'完整源码清单.json',dict(revision=revision,files=full))
 groups={};interfaces={};source_sets={}
 for key,c in GROUPS.items():
  files=[n for n in names if selected(n,c)];assert files and 'rehab/'+('assessment_api.py' if key=='A' else 'patient_portal_api.py') in files
  source_sets[key]=set(files);groupdir=out/key;groupdir.mkdir();entries={n:full[n] for n in files};apis=[];deps=set();schema=[]
  with zipfile.ZipFile(groupdir/'分组原始源码.zip','w',zipfile.ZIP_DEFLATED) as z:
   for n in files:z.writestr(n,blobs[n])
  listing=[]
  for n in files:
   value=blobs[n].decode('utf-8-sig');listing.append('\n===== '+n+' | SHA256 '+sha(blobs[n])+' =====\n'+value)
   if n.endswith('.py'):
    tree=ast.parse(value)
    for node in ast.walk(tree):
     if isinstance(node,ast.ImportFrom) and node.module and node.module.startswith('rehab'):
      deps.add(node.module)
      if node.module=='rehab':deps.update('rehab.'+x.name for x in node.names)
    for node in tree.body:
     if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and any(isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute) and d.func.attr=='whitelist' for d in node.decorator_list):apis.append(dict(file=n,line=node.lineno,name=node.name))
   elif n.endswith('.json') and '/doctype/' in n:
    data=json.loads(value)
    if data.get('doctype')=='DocType':schema.append(dict(name=data['name'],file=n,fields=[dict(name=f.get('fieldname'),type=f.get('fieldtype'),options=f.get('options','')) for f in data.get('fields',[])]))
  (groupdir/'源码阅读合并本.txt').write_text('只读阅读本，文件分隔行不是原始代码。原字节以分组原始源码.zip为准。\n'+''.join(listing),encoding='utf-8')
  dump(groupdir/'源码与接口索引.json',dict(title=c['title'],registration_applicant='待采购人确认',registration_version='待确认',runtime_version=RUNTIME_VERSION,revision=revision,independently_installable=False,files=entries,whitelisted_functions=apis,schemas=schema,imports=sorted(deps),dependency_archive=canonical.name))
  source=blobs['docs/registration/'+c['manual']];render_manual(source,groupdir/(c['title']+'技术与操作说明.docx'),c['title'],revision)
  groups[key]=dict(title=c['title'],file_count=len(files),source_bytes=sum(len(blobs[n]) for n in files),manual_source_sha256=sha(source),whitelisted_functions=len(apis),doctypes=len(schema))
 overlap=sorted(source_sets['A']&source_sets['B'])
 dump(out/'范围核对.json',dict(source_revision=revision,runtime_version=RUNTIME_VERSION,candidate_scopes=groups,shared_selected_files=overlap,same_application=True,separate_registration_eligibility_verified=False,shared_platform_dependencies=['Frappe','ERPNext','Marley Healthcare'],vendor_notice_files=[n for n in names if n.startswith('rehab/public/vendor/') and Path(n).name in ('LICENSE','NOTICE')]))
 (out/'材料说明.txt').write_text('两组候选登记技术材料\n\n暂定名称由用户授权开发方拟定，权利人法定名称待真实确认。当前两组功能运行于同一rehab应用，并非两个已独立部署的软件产品。能否分别登记须核对作品范围、共用代码和第三方许可。本包不含登记证书或受理保证。\n\n完整源码ZIP为固定提交的原始仓库文件；包括按原许可保留的供应商资源，不能全部声明为独创。分组ZIP及索引用于审阅功能贡献，不能独立安装。阅读合并本的分隔行不是代码；不得用它直接冒充连续源程序鉴别页。正式名称、权属、日期和申报范围冻结后再形成规定的源程序及文档鉴别材料。\n\n依据：国家版权局《计算机软件著作权登记办法》第七至十一条 https://www.ncac.gov.cn/xxfb/flfg/bmgz/202410/t20241015_869486.html\n\n本包不含生产数据库、患者业务记录、站点配置、密码或密钥。医院实际知识、规则、HIS、CA、模型服务及验收另行完成。\n',encoding='utf-8')
 # Round-trip every archived byte against the fixed Git object, not against mutable checkout contents.
 for path,expected in [(canonical,set(names)),*[(out/k/'分组原始源码.zip',v) for k,v in source_sets.items()]]:
  with zipfile.ZipFile(path) as z:
   assert set(z.namelist())==expected
   assert all(z.read(n)==blobs[n] for n in expected)
 artifacts={str(p.relative_to(out)).replace('\\','/'):dict(bytes=p.stat().st_size,sha256=sha(p.read_bytes())) for p in sorted(out.rglob('*')) if p.is_file()}
 dump(out/'交付清单.json',dict(source_revision=revision,byte_exact_roundtrip_verified=True,files=artifacts,docx_render_verified=False,registration_complete=False))
 print(json.dumps(dict(output=str(out),source_revision=revision,groups=groups,archive_roundtrip=True),ensure_ascii=False))
if __name__=='__main__':main()
