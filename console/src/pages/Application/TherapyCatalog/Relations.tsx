import {
  ApartmentOutlined,
  PlusOutlined,
  ToolOutlined,
} from '@ant-design/icons';
import {
  type EditableFormInstance,
  EditableProTable,
  type ProColumns,
} from '@ant-design/pro-components';
import { Button, Empty, Space, Typography } from 'antd';
import React, {
  forwardRef,
  useImperativeHandle,
  useRef,
  useState,
} from 'react';
import { DataSection } from '../DataWorkspace';
import { links, type Relation, type RelationField } from './service';

export type RelationsHandle = { values: () => Promise<Relation[]> };
type Props = {
  field: Exclude<RelationField, 'rehab_order_items'>;
  initial: Relation[];
  editable: boolean;
  readFields: string[];
  onDirty: () => void;
  canSelectCompanies?: boolean;
};
export default forwardRef<RelationsHandle, Props>(function Relations(
  { field, initial, editable, readFields, onDirty, canSelectCompanies = false },
  ref,
) {
  const [rows, setRows] = useState<Relation[]>(
    initial.map((row) => ({ ...row, _key: row.name || crypto.randomUUID() })),
  );
  const tableForm = useRef<EditableFormInstance<Relation>>(undefined);
  const department = field === 'rehab_departments';
  const link = department ? 'department' : 'equipment_type';
  const label = department ? '执行科室' : '设备类型';
  useImperativeHandle(ref, () => ({
    async values() {
      await tableForm.current?.validateFields();
      return rows.map((row) => {
        const value = { ...row, ...tableForm.current?.getRowData?.(row._key) };
        return {
          _key: row._key,
          name: value.name,
          [link]: value[link],
          ...(department
            ? {
                company: value.company || '',
                is_default: Number(Boolean(value.is_default)),
              }
            : { quantity: value.quantity || 1 }),
        };
      });
    },
  }));
  function update(values: readonly Relation[]) {
    const edited = new Map(
      values.map((row) => {
        const previous = rows.find((entry) => entry._key === row._key);
        if (
          department &&
          previous &&
          (previous.company || '') !== (row.company || '')
        ) {
          const cleared = { ...row, department: undefined };
          tableForm.current?.setRowData?.(row._key, cleared);
          return [row._key, cleared];
        }
        return [row._key, row];
      }),
    );
    setRows((current) =>
      current.map((row) => ({ ...row, ...edited.get(row._key) })),
    );
    onDirty();
  }
  const columns: ProColumns<Relation>[] = [
    ...(department
      ? [
          {
            title: '适用机构',
            dataIndex: 'company',
            valueType: 'select' as const,
            width: 220,
            hideInTable: !readFields.includes('company'),
            request: async ({ keyWords }: { keyWords?: string }) =>
              canSelectCompanies ? links('company', keyWords || '') : [],
            fieldProps: {
              'aria-label': '适用机构',
              disabled: !canSelectCompanies,
              showSearch: true,
              filterOption: false,
              placeholder: '留空表示所有授权机构',
            },
          },
        ]
      : []),
    {
      title: label,
      dataIndex: link,
      valueType: 'select',
      width: 260,
      hideInTable: !readFields.includes(link),
      dependencies: department ? ['company'] : undefined,
      params: department
        ? (row: Relation) => ({ company: row.company || '' })
        : undefined,
      request: ({ keyWords, company }) =>
        links(link, keyWords || '', department ? company || '' : ''),
      fieldProps: {
        'aria-label': label,
        showSearch: true,
        filterOption: false,
      },
      formItemProps: { rules: [{ required: true, message: `请选择${label}` }] },
    },
    ...(field === 'rehab_equipment_types'
      ? [
          {
            title: '每次所需台数',
            dataIndex: 'quantity',
            valueType: 'digit' as const,
            width: 150,
            hideInTable: !readFields.includes('quantity'),
            fieldProps: { min: 1, max: 10, precision: 0 },
            formItemProps: {
              rules: [{ required: true, message: '请填写设备数量' }],
            },
          },
        ]
      : []),
    ...(department
      ? [
          {
            title: '默认科室',
            dataIndex: 'is_default',
            valueType: 'switch' as const,
            width: 100,
            hideInTable: !readFields.includes('is_default'),
          },
        ]
      : []),
    {
      title: '操作',
      valueType: 'option',
      width: 80,
      hideInTable: !editable,
    },
  ];
  return (
    <DataSection
      title={department ? '执行机构和医疗科室' : '设备类型与每次所需台数'}
      icon={department ? <ApartmentOutlined /> : <ToolOutlined />}
      extra={
        <Space wrap size="small">
          <Typography.Text type="secondary">{rows.length} 项</Typography.Text>{' '}
          {editable && (
            <Button
              icon={<PlusOutlined aria-hidden="true" />}
              size="small"
              type="dashed"
              disabled={rows.length >= 100}
              onClick={() => {
                setRows((current) => [
                  ...current,
                  {
                    _key: crypto.randomUUID(),
                    ...(department ? { is_default: 0 } : { quantity: 1 }),
                  },
                ]);
                onDirty();
              }}
            >
              添加{label}
            </Button>
          )}
        </Space>
      }
    >
      <EditableProTable<Relation>
        rowKey="_key"
        size="small"
        cardProps={false}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={department ? '暂无执行科室关联' : '暂未指定设备类型'}
            />
          ),
        }}
        columns={columns}
        value={rows}
        onChange={update}
        editableFormRef={tableForm}
        search={false}
        options={false}
        scroll={{ x: department ? 620 : 360 }}
        recordCreatorProps={false}
        editable={{
          type: 'multiple',
          actionRender: (row) => [
            <Button
              key="remove"
              aria-label="移除"
              type="link"
              danger
              onClick={() => {
                setRows((current) =>
                  current.filter((entry) => entry._key !== row._key),
                );
                onDirty();
              }}
            >
              移除
            </Button>,
          ],
          editableKeys: editable ? rows.map((row) => row._key) : [],
          onValuesChange: (_, values) => update(values),
        }}
        toolBarRender={false}
      />
    </DataSection>
  );
});
