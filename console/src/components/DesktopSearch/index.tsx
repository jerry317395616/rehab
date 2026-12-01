import { useModel } from '@umijs/max';
import { Input } from 'antd';
import React from 'react';

export default function DesktopSearch() {
  const { query, setQuery } = useModel('desktop');
  return (
    <Input.Search
      aria-label="搜索可用应用"
      placeholder="搜索应用名称或标识"
      allowClear
      value={query}
      onChange={(event) => setQuery(event.target.value)}
      onSearch={setQuery}
      style={{ width: '100%', maxWidth: 400 }}
    />
  );
}
