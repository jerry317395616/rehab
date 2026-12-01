import { AppstoreOutlined, FolderOutlined } from '@ant-design/icons';
import { Button, Empty, Input, Tree } from 'antd';
import { useMemo, useState } from 'react';
import styles from './ChargeCatalog.module.css';
import type { Group } from './service';

type GroupNode = { key: string; title: string; children: GroupNode[] };
function groupTree(rows: Group[]): GroupNode[] {
  const nodes = new Map(
    rows.map((row) => [
      row.name,
      { key: row.name, title: row.name, children: [] as GroupNode[] },
    ]),
  );
  const roots: GroupNode[] = [];
  for (const row of rows) {
    const node = nodes.get(row.name);
    if (!node) continue;
    const parent = row.parent_item_group
      ? nodes.get(row.parent_item_group)
      : undefined;
    if (parent && parent !== node) parent.children.push(node);
    else roots.push(node);
  }
  return roots;
}
function matchingGroups(nodes: GroupNode[], term: string): GroupNode[] {
  return nodes.flatMap((node) => {
    if (node.title.toLocaleLowerCase().includes(term)) return [node];
    const children = matchingGroups(node.children, term);
    return children.length ? [{ ...node, children }] : [];
  });
}
export default function CatalogGroups({
  rows,
  selected,
  onSelect,
}: {
  rows: Group[];
  selected?: string;
  onSelect: (name?: string) => void;
}) {
  const [query, setQuery] = useState('');
  const tree = useMemo(() => groupTree(rows), [rows]);
  const term = query.trim().toLocaleLowerCase();
  const nodes = term ? matchingGroups(tree, term) : tree;
  return (
    <nav aria-label="收费项目分组" className={styles.groupNav}>
      <h3 className={styles.groupTitle}>
        <FolderOutlined />
        项目分组
      </h3>
      {rows.length > 0 && (
        <Input
          aria-label="搜索分组"
          placeholder="搜索分组"
          allowClear
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      )}
      <Button
        type="text"
        icon={<AppstoreOutlined />}
        className={styles.allGroups}
        aria-pressed={!selected}
        onClick={() => {
          setQuery('');
          onSelect();
        }}
      >
        全部分组
      </Button>
      {nodes.length ? (
        <Tree
          key={term || 'catalog-tree'}
          blockNode
          defaultExpandAll
          treeData={nodes}
          selectedKeys={selected ? [selected] : []}
          onSelect={(keys) =>
            onSelect(keys.length ? String(keys[0]) : undefined)
          }
          titleRender={(node) => (
            <span className={styles.groupName} title={node.title}>
              {node.title}
            </span>
          )}
        />
      ) : (
        term && (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="未找到分组"
          />
        )
      )}
    </nav>
  );
}
