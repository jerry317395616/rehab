import {
  ApartmentOutlined,
  BankOutlined,
  FolderOpenOutlined,
  PartitionOutlined,
} from '@ant-design/icons';
import { Button, Empty, Select, Tree } from 'antd';
import { useMemo } from 'react';
import styles from './DepartmentDirectory.module.css';
import type { DepartmentNode } from './service';
import { departmentTree } from './tree';

export type DepartmentScope = { company?: string; department?: string };

export default function DepartmentNavigation({
  nodes,
  scope,
  showCompany,
  onScope,
}: {
  nodes: DepartmentNode[];
  scope: DepartmentScope;
  showCompany: boolean;
  onScope: (next: DepartmentScope) => void;
}) {
  const groups = useMemo(() => departmentTree(nodes), [nodes]);
  const treeData = groups.flatMap((group) =>
    group.company && showCompany ? [group] : group.children,
  );
  return (
    <nav className={styles.navigation} aria-label="部门组织导航">
      <div className={styles.navHeading}>
        <ApartmentOutlined aria-hidden="true" />
        <h3>组织结构</h3>
      </div>
      {showCompany && (
        <Select
          className={styles.company}
          aria-label="定位所属公司"
          placeholder="定位所属公司"
          value={scope.company}
          allowClear
          showSearch={{ optionFilterProp: 'label' }}
          options={groups.flatMap(({ company }) =>
            company ? [{ value: company, label: company }] : [],
          )}
          onChange={(company) => onScope({ company })}
        />
      )}
      <Button
        type="text"
        className={styles.all}
        aria-pressed={!scope.department && !scope.company}
        onClick={() => onScope({})}
      >
        <PartitionOutlined aria-hidden="true" /> 全部部门{' '}
        <span>{nodes.length}</span>
      </Button>
      {nodes.length ? (
        <Tree
          aria-label="部门树"
          blockNode
          defaultExpandAll
          className={styles.tree}
          treeData={treeData}
          selectedKeys={
            scope.department
              ? [`d:${scope.department}`]
              : scope.company
                ? [`c:${scope.company}`]
                : []
          }
          titleRender={(node) => (
            <span title={node.title} className={styles.node}>
              {!node.department ? (
                <BankOutlined aria-hidden="true" />
              ) : node.children.length > 0 ? (
                <FolderOpenOutlined aria-hidden="true" />
              ) : null}
              <span>{node.title}</span>
            </span>
          )}
          onSelect={(_, { node }) =>
            onScope({ company: node.company, department: node.department })
          }
        />
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="暂无可见部门"
        />
      )}
    </nav>
  );
}
