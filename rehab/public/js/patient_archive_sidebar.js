/* Nest only the patient-archive groups in Rehab; preserve native permissions. */
(() => {
  $(document).on('sidebar_setup.rehab_patient_archive', (_event, context) => {
    const sidebar = context?.sidebar;
    if (!sidebar || sidebar._rehabPatientArchiveNested) return;
    const original = sidebar.find_nested_items;
    if (typeof original !== 'function') return;
    sidebar.find_nested_items = function (...args) {
      original.apply(this, args);
      if (this.current_module !== 'Rehab' || !Array.isArray(this.sidebar_items)) return;
      const items = this.sidebar_items;
      const parentIndex = items.findIndex(item => item.type === 'Section Break' && item.label === '患者与档案');
      if (parentIndex < 0) return;
      const parent = items[parentIndex], child = items[parentIndex + 1];
      if (!child || child.type !== 'Section Break' || child.label !== '康复档案' ||
          parent.nested_items?.length || !child.nested_items?.some(item => item.link_type === 'Page' && item.link_to === 'rehab-patients')) return;
      child.child = 1;
      child.parent = parent;
      parent.nested_items = [child];
      items.splice(parentIndex + 1, 1);
    };
    sidebar._rehabPatientArchiveNested = true;
  });
})();
