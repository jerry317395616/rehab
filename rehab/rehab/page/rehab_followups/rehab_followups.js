function rehabFollowupNativeRoute() {
  if (new URLSearchParams(window.location.search).get('legacy') === '1') return false;
  const route = frappe.get_route();
  const kind = route[1] || 'plans';
  const views = {plans:'plans', plan:'plans', tasks:'tasks', task:'tasks', records:'records', record:'records', templates:'templates', template:'templates'};
  if (!views[kind]) return false;
  const query = new URLSearchParams({view:views[kind]});
  const types = {plan:'Rehab Followup Plan', task:'Rehab Followup Task', record:'Rehab Followup Record', template:'Rehab Followup Template'};
  if (types[kind] && route[2]) {query.set('doctype',types[kind]);query.set('record',route[2]);}
  window.location.replace('/rehab/06/01?'+query.toString());
  return true;
}
frappe.pages['rehab-followups'].on_page_load = wrapper => {
  if (rehabFollowupNativeRoute()) return;
  wrapper.rehab_followups_ready = frappe.require(['/assets/rehab/js/clinical.js', '/assets/rehab/css/clinical.css', '/assets/rehab/js/followups.js?v=history-20261102'])
    .then(() => { wrapper.rehab_followups = new window.RehabFollowups(wrapper); });
};
frappe.pages['rehab-followups'].on_page_show = async wrapper => {
  if (rehabFollowupNativeRoute()) return;
  await wrapper.rehab_followups_ready;
  if (wrapper.rehab_followups) await wrapper.rehab_followups.show();
};
