/* Native form entry points; saving still goes through the server's own hooks. */
(() => {
  async function check(frm,submit){
    if(frm.doc.docstatus===2||frm.doc.is_return)return;
    const ui=window.RehabInsuranceAction;if(!ui)return;
    if(frm.doc.doctype==='Therapy Session'){
      const fields=['patient','company','therapy_type','rehab_order','rehab_treatment_task','therapy_plan','appointment','service_request','practitioner','start_date','start_time','duration'],values=Object.fromEntries(fields.map(k=>[k,frm.doc[k]??null]));
      await ui.guard({doctype:frm.doc.doctype,name:frm.is_new()?null:frm.doc.name,action:submit?'submit':'save',values});
    }else await ui.guard({doctype:frm.doc.doctype,name:frm.is_new()?null:frm.doc.name,action:frm.is_new()?'new':submit?'submit':'save',values:{document:ui.invoiceDocument(frm.doc)}});
  }
  for(const dt of ['Therapy Session','Sales Invoice'])frappe.ui.form.on(dt,{before_save:frm=>check(frm,frm._action==='Submit'),before_submit:frm=>check(frm,true)});
})();
