/* Responsive clinical dictionary review: explicit selection and source preview. */
(()=>{
 if(window.RehabAcupointReviewWorkbench)return;
 const C=window.rehab_clinical,{el,field,button,panel,table,notice,errorMessage}=C;
 class Workbench {
  constructor(wrapper){this.page=frappe.ui.make_app_page({parent:wrapper,title:'穴位字典临床核验',single_column:true});this.root=el('div','rehab-clinical');this.page.main.append(this.root);this.number=1;this.seq=0;}
  async show(){const seq=++this.seq;this.root.replaceChildren();try{const opts=await C.api('rehab.acupoint_review.options');if(seq!==this.seq)return;if(opts.companies.length>500)throw Error('机构超过显示上限，请联系管理员核对范围。');const defaultCompany=frappe.defaults.get_user_default('Company');this.company=this.company||opts.companies.find(x=>x.name===defaultCompany)?.name||opts.companies[0]?.name||'';
   const box=panel('待核验穴位词条','只选择已逐条核对的草稿；后续预览再次展示完整来源。每次最多核验100条，不自动认定国家标准。'),company=field('机构',{options:opts.companies.map(x=>({value:x.name,label:x.name})),value:this.company}),search=field('名称、编码或拼音',{value:this.search||''}),output=el('div'),messages=el('div');this.root.append(box.root);box.body.append(company.wrap,search.wrap,button('查询待核验词条',()=>{this.company=company.input.value;this.search=search.input.value;this.number=1;this.show();}),messages,output);
   const data=await C.api('rehab.acupoint_review.pending',{company:this.company,search:this.search||'',page_number:this.number});if(seq!==this.seq)return;const chosen=new Set();output.append(table(['选择','类型','编码','名称'],data.entries,r=>{const x=document.createElement('input');x.type='checkbox';x.setAttribute('aria-label','选择 '+r.standard_code+' '+r.entry_name);x.addEventListener('change',()=>x.checked?chosen.add(r.name):chosen.delete(r.name));return [x,r.entry_kind,r.standard_code,r.entry_name];}));if(!data.entries.length)output.append(notice('当前页没有可读取的待核验词条。'));output.append(button('逐条预览并核验',async()=>{messages.replaceChildren();if(!chosen.size){messages.append(notice('请先选择待核验词条。',true));return;}try{await window.RehabAcupointReview.open([...chosen],()=>this.show());}catch(e){messages.append(notice(errorMessage(e),true));}}));if(data.page>1)output.append(button('上一页',()=>{this.number--;this.show();}));if(data.has_more)output.append(button('下一页',()=>{this.number++;this.show();}));
  }catch(e){if(seq===this.seq)this.root.replaceChildren(notice(errorMessage(e),true));}}
 }
 window.RehabAcupointReviewWorkbench=Workbench;
})();
