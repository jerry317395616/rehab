/* A user-supplied copy remains explicitly unverified by the server. */
(() => {
 const C=window.rehab_clinical,{el,button,field,panel,notice}=C;
 function render(app,host,source,kind){
  const box=panel('录入医院提供的官方文件副本','服务器不能读取官方地址时，可上传自行取得的 PDF 副本，提取内容供独立复核。');
  const id='quality-copy-'+crypto.randomUUID(),label=el('label','','PDF 文件（不超过 8 MiB）'),input=el('input');input.type='file';input.accept='.pdf,application/pdf';input.id=id;label.htmlFor=id;
  const provenance=field('副本取得途径及核对依据',{type:'textarea'}),confirmed=field('我已核对该副本的来源，了解服务器尚未验证其真实性',{type:'checkbox'}),publicConfirmed=field('该文件为公开资料，不包含患者个人信息',{type:'checkbox'}),request=crypto.randomUUID().replaceAll('-','');
  box.body.append(notice('先在下方填写官方 PDF 地址及材料分类。服务器仅提取文本并保存摘要，不保存上传的原始 PDF；请按医院要求保存可供复核的原件。独立复核及正式指标版本审核仍需核对来源。'),label,input,provenance.wrap,confirmed.wrap,publicConfirmed.wrap,button('提取提供的 PDF 副本',()=>app.perform(async()=>{
   const file=input.files?.[0],url=source.input.value,category=kind.input.value,note=provenance.input.value,agreed=confirmed.input.checked,publicCopy=publicConfirmed.input.checked;
   if(!url||!category)throw new Error('请先填写官方 PDF 地址并选择材料分类。');if(!file||!file.size||file.size>8*1024*1024)throw new Error('请选择不超过 8 MiB 的 PDF。');
   if(!agreed||!publicCopy)throw new Error('请确认副本来源及公开资料要求。');const bytes=new Uint8Array(await file.arrayBuffer());let binary='';for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
   const result=await C.api('rehab.quality_discovery_api.capture_copy',{company:app.company,source_id:url,document_type:category,copy_base64:btoa(binary),provenance:note,confirmed:agreed,public_confirmed:publicCopy,request_id:request});
   app.qualityCandidate=result.name;app.reload=true;
  }),true));host.append(box.root);
 }
 window.RehabManualQualitySource={render};
})();
