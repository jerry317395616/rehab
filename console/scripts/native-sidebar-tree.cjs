// Read the deployed renderer so the oracle does not copy the console's grouping algorithm.
const fs = require('node:fs');
const source = fs.readFileSync(
  '/home/zyd/frappe/rehab-bench/apps/frappe/frappe/public/js/frappe/ui/sidebar/sidebar.js',
  'utf8',
);
const start = source.indexOf('\tnest_section_items() {');
const end = source.indexOf('\n\tsetup(', start);
if (start < 0 || end < 0)
  throw new Error('Native sidebar nesting method was not found');
const renderer = new Function(`return ({${source.slice(start, end)}})`)();

function nativeNavigation(sidebars) {
  const modules = {};
  const project = (row) => {
    if (row.type === 'Section Break') {
      const children = row.nested_items.map(project).filter(Boolean);
      if (!children.some((node) => node.type === 'item')) return null;
      return {
        type: 'section',
        key: row.key,
        title: row.label,
        icon: row.icon,
        indent: row.indent,
        collapsible: row.collapsible,
        show_arrow: row.show_arrow,
        keep_closed: row.keep_closed,
        children,
      };
    }
    if (row.type === 'Spacer') return { type: 'divider', key: row.key };
    if (!row.linked) return null;
    return {
      type: 'item',
      key: row.key,
      id: row.id,
      title: row.label,
      icon: row.icon,
    };
  };
  for (const sidebar of sidebars) {
    const state = { sidebar_items: structuredClone(sidebar.rows) };
    renderer.nest_section_items.call(state);
    modules[sidebar.module] ||= [];
    modules[sidebar.module].push(
      ...state.sidebar_items.map(project).filter(Boolean),
    );
  }
  return modules;
}
module.exports = nativeNavigation;
if (require.main === module)
  process.stdout.write(
    JSON.stringify(nativeNavigation(JSON.parse(fs.readFileSync(0, 'utf8')))),
  );
