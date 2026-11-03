/* User-targeted realtime messages carry no patient information. */
(()=>{
 if(window.RehabClinicalHandoffNotice)return;
 window.RehabClinicalHandoffNotice=true;
 let tries=0;
 function start(){
  if(!window.frappe?.realtime||!frappe.session){if(tries++<40)setTimeout(start,250);return;}
  const roles=frappe.user_roles||frappe.boot?.user?.roles||[];
  if(roles.includes('Physician')&&!roles.some(role=>/^Rehab (Manager|Physician|Clinical Reviewer|Therapist|Nurse)$/.test(role))&&!document.querySelector('[data-rehab-clinical-referral]')){
   const link=document.createElement('button');link.type='button';link.textContent='康复转介';link.dataset.rehabClinicalReferral='1';
   Object.assign(link.style,{position:'fixed',right:'20px',bottom:'20px',zIndex:'1020',border:'1px solid #cbd5e1',borderRadius:'18px',background:'#fff',color:'#125c55',padding:'8px 14px',boxShadow:'0 2px 10px rgba(0,0,0,.12)'});
   link.addEventListener('click',()=>frappe.set_route('rehab-referrals'));document.body.append(link);
  }
  frappe.realtime.on('rehab_screening_department_notice',()=>frappe.show_alert({message:'本科室有新的早期康复筛查通知，请到临床康复转介查看。',indicator:'blue'},8));
  frappe.realtime.on('rehab_referral_changed',()=>frappe.show_alert({message:'有康复转介处理更新，请到临床康复转介查看。',indicator:'blue'},8));
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})();
