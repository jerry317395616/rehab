/* Frappe hides icons in indented sections. Restore configured icons only in Rehab. */
(()=>{
 function install(){
  const proto=window.frappe?.ui?.sidebar_item?.TypeLink?.prototype;
  if(!proto||proto._rehabChildIcons)return;
  const original=proto.make;
  proto.make=function(...args){
   const result=original.apply(this,args),item=this.item;
   if(this.current_module!=='Rehab'||item?.type!=='Link'||!item.child||!item.parent?.indent||!item.icon||!/^[a-z0-9-]+$/.test(item.icon))return result;
   const anchor=this.wrapper?.[0]?.querySelector(':scope > .standard-sidebar-item > a.item-anchor');
   if(!anchor||anchor.querySelector(':scope > .sidebar-item-icon'))return result;
   const icon=document.createElement('span');icon.className='sidebar-item-icon rehab-child-icon';icon.setAttribute('item-icon',item.icon);icon.style.marginRight='8px';icon.setAttribute('aria-hidden','true');icon.innerHTML=frappe.utils.icon(item.icon,'sm','','','current-color',true);anchor.prepend(icon);
   return result;
  };
  proto._rehabChildIcons=true;
 }
 $(document).on('sidebar_setup.rehab_child_icons',install);
 install();
})();
