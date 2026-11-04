frappe.ui.form.on('Rehab Handoff Routing',{
 setup(frm){
  frm.fields_dict.lead.is_title_link=()=>true;
  frm.set_query('therapy_team',()=>({filters:{company:frm.doc.company,department:frm.doc.department,enabled:1}}));
  frm.set_query('lead',()=>({filters:{enabled:1,user_type:'System User'}}));
 },
 refresh(frm){
  frm.set_intro('配置只决定交接站内待办的负责组长，不增加患者或临床操作权限。治疗组配置优先于科室默认；生效日期、停用或负责人调整会影响当前待办，原通知历史保留。');
  if(!frm.is_new())for(const field of ['company','department','therapy_team'])frm.set_df_property(field,'read_only',1);
 },
 company(frm){if(frm.is_new()){frm.set_value('department','');frm.set_value('therapy_team','');}},
 department(frm){if(frm.is_new())frm.set_value('therapy_team','');}
});
