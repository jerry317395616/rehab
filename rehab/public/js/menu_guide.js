/* Explicitly identify incomplete menu destinations and link only to existing workspaces. */
(()=>{
 const C=window.rehab_clinical,{el,button,panel,notice}=C;
 class MenuGuide{
  constructor(wrapper){this.page=frappe.ui.make_app_page({parent:wrapper,title:'功能入口说明',single_column:true});this.root=el('div','rehab-clinical');this.page.main.append(this.root);}
  show(){const route=frappe.get_route(),index=route.findIndex(x=>['rehab-menu-guide','rehab-menu-admin'].includes(x)),key=index<0?'':route[index+1],group=(window.rehabMenuCatalog||[]).find(g=>g.items.some(x=>x.key===key)),item=group?.items.find(x=>x.key===key);this.root.replaceChildren();
   if(!item||item.status==='available'){this.root.append(notice('没有找到该功能入口，请从侧边栏重新选择。',true));return;}
   const box=panel(item.label,group.label),copy=item.status==='optional'?'该功能按医院采购、设备和授权范围启用；当前尚未配置独立业务入口。':item.status==='partial'?'该菜单要求的完整功能尚未集中到独立页面。以下是现有相关入口，实际能力和权限以工作台显示为准。':'当前系统尚无该项独立业务页面，需根据医院确认的需求开发和启用。';
   box.body.append(notice(copy));if(item.related.length){box.body.append(el('h4','','现有相关入口'));const actions=el('div','rc-actions');for(const link of item.related)actions.append(button(link.label,()=>{if(link.type==='Page')frappe.set_route(link.name,...(link.route?link.route.split('/'):[]));else if(link.type==='DocType')frappe.set_route('List',link.name);else if(link.type==='Workspace')frappe.set_route('Workspaces',link.name);}));box.body.append(actions);}this.root.append(box.root);
  }
 }
 window.RehabMenuGuide=MenuGuide;
})();
