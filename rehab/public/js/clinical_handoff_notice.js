/* User-targeted realtime messages carry no patient information. */
(()=>{
 if(window.RehabClinicalHandoffNotice)return;
 window.RehabClinicalHandoffNotice=true;
 let tries=0;
 function start(){
  if(!window.frappe?.realtime||!frappe.session){if(tries++<40)setTimeout(start,250);return;}
  const roles=frappe.user_roles||frappe.boot?.user?.roles||[];
  if(roles.includes('Physician')&&!document.querySelector('[data-rehab-clinical-referral]')){
   const nav=document.querySelector('.navbar .navbar-nav');
   if(nav){const item=document.createElement('li'),link=document.createElement('a');item.className='nav-item';link.className='nav-link';link.href='/desk/rehab-referrals';link.textContent='康复转介';link.dataset.rehabClinicalReferral='1';link.addEventListener('click',event=>{event.preventDefault();frappe.set_route('rehab-referrals');});item.append(link);nav.append(item);}
  }
  frappe.realtime.on('rehab_screening_department_notice',()=>frappe.show_alert({message:'本科室有新的早期康复筛查通知，请到临床康复转介查看。',indicator:'blue'},8));
  frappe.realtime.on('rehab_referral_changed',()=>frappe.show_alert({message:'有康复转介处理更新，请到临床康复转介查看。',indicator:'blue'},8));
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})();
