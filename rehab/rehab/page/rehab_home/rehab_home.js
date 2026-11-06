frappe.pages['rehab-home'].on_page_load = wrapper => {
  const page = frappe.ui.make_app_page({ parent: wrapper, title: '康复应用入口', single_column: true });
  wrapper.rehab_home_status = document.createElement('p'); wrapper.rehab_home_status.textContent = '正在打开康复应用…';
  page.body.append(wrapper.rehab_home_status);
};
frappe.pages['rehab-home'].on_page_show = async wrapper => {
  try {
    const value = await frappe.call({ method: 'rehab.display_api.home_route', silent: true });
    if (value.message === 'rehab-workbench') {
      try {
        const boot = await frappe.call({method:'rehab.workbench_v15_api.bootstrap',type:'GET',silent:true});
        const menu=boot.message?.capabilities?.workbench_modules?.[0];
        if(menu && frappe.get_route()[0]==='rehab-home') {
          window.location.replace('/rehab/01/'+menu);
          return;
        }
      }catch(_){ /* Fall back to the original authorized home. */ }
    }
    frappe.set_route(value.message);
  } catch (_) { wrapper.rehab_home_status.textContent = '当前账号没有可用的康复入口，请联系管理员核对角色和展示授权。'; }
};
