import type {
  ApplicationMenuItem,
  ApplicationModule,
  NavigationItem,
  NavigationNode,
} from '@/services/rehab/apps';
import { moduleNavigation, navigationEntries } from '../navigation';

export const intakeTitle = '患者登记与接诊';

export function intakeTab(item?: ApplicationMenuItem) {
  const target = item?.target;
  if (target?.type === 'Report') {
    if (target.name === 'Rehab Patient Visits') return 'visits';
    if (target.name === 'Rehab Patient Registration') return 'profiles';
  }
  if (target?.type === 'DocType') {
    if (target.name === 'Patient Encounter') return 'visits';
    if (target.name === 'Patient') return 'profiles';
  }
  return undefined;
}

// Keep the original authorized item IDs so old bookmarks still resolve.
export function intakeNavigation(module: ApplicationModule): ApplicationModule {
  const byId = new Map(module.items.map((item) => [item.id, item]));
  const entries = navigationEntries(module).map(({ item }) => item);
  const intake = entries.filter((item) => intakeTab(byId.get(item.id)));
  if (!intake.length) return module;
  const primary =
    intake.find((item) => intakeTab(byId.get(item.id)) === 'visits') ??
    intake[0];
  let shown = false;
  const combine = (item: NavigationItem): NavigationItem[] => {
    if (!intakeTab(byId.get(item.id))) return [item];
    if (shown) return [];
    shown = true;
    return [
      { ...primary, target: byId.get(primary.id)?.target, title: intakeTitle },
    ];
  };
  const navigation = moduleNavigation(module).flatMap(
    (node): NavigationNode[] => {
      if (node.type === 'item') return combine(node);
      if (node.type !== 'section') return [node];
      const children = node.children.flatMap((child): typeof node.children =>
        child.type === 'item' ? combine(child) : [child],
      );
      if (
        node.children.some((child) => child.type === 'item') &&
        !children.some((child) => child.type === 'item')
      )
        return [];
      return [{ ...node, children }];
    },
  );
  return { ...module, navigation };
}
