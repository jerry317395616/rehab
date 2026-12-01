import {
  ApartmentOutlined,
  BankOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import {
  type ActionType,
  ProCard,
  type ProColumns,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, Button, Empty, Grid, Input, Result, Segmented } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { statusOf } from '@/services/rehab/auth';
import CompanyEditorDrawer, { type CompanyEditor } from './CompanyEditorDrawer';
import styles from './Organization.module.css';
import {
  type CompanyOptions,
  type CompanyRow,
  getCompanies,
  getCompanyOptions,
} from './service';

export default function CompanyList() {
  const actionRef = useRef<ActionType>(undefined);
  const compact = !Grid.useBreakpoint().md;
  const [options, setOptions] = useState<CompanyOptions>();
  const [optionsFailed, setOptionsFailed] = useState(false);
  const [version, setVersion] = useState(0);
  const [failure, setFailure] = useState<'403' | '500'>();
  const [editor, setEditor] = useState<CompanyEditor>();
  const [input, setInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [type, setType] = useState('');
  useEffect(() => {
    let active = true;
    getCompanyOptions()
      .then((next) => {
        if (active) {
          setOptions(next);
          setOptionsFailed(false);
        }
      })
      .catch((error) => {
        if (!active) return;
        setOptions(undefined);
        setOptionsFailed(true);
        if (statusOf(error) === 401)
          window.dispatchEvent(new Event('rehab:session-expired'));
      });
    return () => {
      active = false;
    };
  }, [version]);
  useEffect(() => {
    const timer = window.setTimeout(() => setKeyword(input.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [input]);
  function refresh() {
    setFailure(undefined);
    setVersion((v) => v + 1);
    void actionRef.current?.reload();
  }
  function reset() {
    setInput('');
    setKeyword('');
    setType('');
  }
  const readable = new Set(options?.read_fields || []);
  const hasType = readable.has('is_group');
  const filtered = Boolean(keyword || (hasType && type));
  const columns: ProColumns<CompanyRow>[] = [
    {
      title: '机构名称',
      dataIndex: 'name',
      sorter: true,
      render: (_, row) => (
        <div className={styles.identity}>
          <span
            className={styles.avatar}
            data-group={hasType && Boolean(row.is_group)}
            aria-hidden="true"
          >
            {hasType && row.is_group ? <ApartmentOutlined /> : <BankOutlined />}
          </span>
          <div>
            <button
              type="button"
              className={styles.name}
              onClick={() => setEditor({ kind: 'view', company: row.name })}
            >
              {row.company_name || row.name}
            </button>
            {readable.has('abbr') && row.abbr && (
              <small>简称 · {row.abbr}</small>
            )}
            {row.company_name && row.company_name !== row.name && (
              <small>{row.name}</small>
            )}
          </div>
        </div>
      ),
    },
    {
      title: '机构类型',
      dataIndex: 'is_group',
      hideInTable: !hasType,
      width: compact ? 78 : 115,
      render: (_, row) => (
        <span className={styles.type} data-group={Boolean(row.is_group)}>
          {row.is_group ? '集团机构' : '普通机构'}
        </span>
      ),
    },
    {
      title: '上级机构',
      dataIndex: 'parent_company',
      hideInTable: compact || !readable.has('parent_company'),
      ellipsis: true,
    },
    {
      title: '国家/地区',
      dataIndex: 'country',
      hideInTable: compact || !readable.has('country'),
      ellipsis: true,
    },
    {
      title: '默认币种',
      dataIndex: 'default_currency',
      hideInTable: compact || !readable.has('default_currency'),
      width: 95,
    },
    {
      title: '更新时间',
      dataIndex: 'modified',
      sorter: true,
      defaultSortOrder: 'descend',
      hideInTable: compact,
      width: 140,
      render: (_, row) => (
        <time className={styles.time} title={row.modified}>
          {row.modified.replace('T', ' ').slice(0, 16)}
        </time>
      ),
    },
    {
      title: '操作',
      valueType: 'option',
      width: compact ? 62 : 82,
      fixed: compact ? undefined : 'right',
      render: (_, row) => (
        <Button
          size="small"
          type="link"
          onClick={() =>
            setEditor({
              kind: row.can_edit ? 'edit' : 'view',
              company: row.name,
            })
          }
        >
          {row.can_edit ? '编辑' : '查看'}
        </Button>
      ),
    },
  ];
  if (failure)
    return (
      <Result
        status={failure}
        title={
          failure === '403'
            ? '当前账号没有查看机构的权限'
            : '暂时无法读取机构目录'
        }
        extra={<Button onClick={refresh}>重新加载</Button>}
      />
    );
  return (
    <section aria-label="机构目录">
      <ProCard className={styles.directory}>
        <header className={styles.header}>
          <div className={styles.heading}>
            <span className={styles.brand}>
              <BankOutlined aria-hidden="true" />
            </span>
            <h2>机构目录</h2>
          </div>
          <div className={styles.tools}>
            <Button
              aria-label="刷新机构目录"
              title="刷新机构目录"
              icon={<ReloadOutlined />}
              onClick={refresh}
            />
            {options?.can_create && (
              <Button
                type="primary"
                icon={<PlusOutlined aria-hidden="true" />}
                onClick={() => setEditor({ kind: 'create' })}
              >
                新增机构
              </Button>
            )}
          </div>
        </header>
        {optionsFailed && (
          <Alert
            type="warning"
            showIcon
            title="机构操作权限暂未加载"
            action={
              <Button size="small" onClick={refresh}>
                重试
              </Button>
            }
          />
        )}
        <div className={styles.filters}>
          <Input
            className={styles.search}
            aria-label="搜索机构"
            placeholder="搜索机构名称或简称"
            prefix={<SearchOutlined aria-hidden="true" />}
            value={input}
            maxLength={120}
            allowClear
            onChange={(e) => setInput(e.target.value)}
            onPressEnter={() => setKeyword(input.trim())}
          />
          {hasType && (
            <Segmented
              aria-label="筛选机构类型"
              value={type}
              onChange={setType}
              options={[
                { value: '', label: '全部类型' },
                { value: '0', label: '普通机构' },
                { value: '1', label: '集团机构' },
              ]}
            />
          )}
        </div>
        <ProTable<CompanyRow>
          actionRef={actionRef}
          rowKey="name"
          className={styles.table}
          columns={columns}
          request={getCompanies}
          params={{ keyword, is_group: hasType ? type : undefined }}
          size="middle"
          search={false}
          cardProps={false}
          toolBarRender={false}
          scroll={compact ? undefined : { x: 800 }}
          pagination={{
            defaultPageSize: 20,
            showSizeChanger: !compact,
            pageSizeOptions: [10, 20, 50, 100],
            simple: compact,
            showTotal: (total) => `共 ${total} 家机构`,
          }}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={filtered ? '未找到符合条件的机构' : '暂无可见机构'}
              >
                {filtered && <Button onClick={reset}>清除筛选</Button>}
              </Empty>
            ),
          }}
          onRequestError={(error) => {
            const status = statusOf(error);
            setFailure(status === 401 || status === 403 ? '403' : '500');
            if (status === 401)
              window.dispatchEvent(new Event('rehab:session-expired'));
          }}
        />
      </ProCard>
      <CompanyEditorDrawer
        editor={editor}
        onClose={() => setEditor(undefined)}
        onSaved={() => {
          void actionRef.current?.reload();
        }}
      />
    </section>
  );
}
