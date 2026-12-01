import { ProCard } from '@ant-design/pro-components';
import { history, useIntl } from '@umijs/max';
import { Button, Result } from 'antd';
import React from 'react';

const Exception404: React.FC = () => {
  const intl = useIntl();
  return (
    <ProCard variant="outlined" style={{ maxWidth: 760, marginInline: 'auto' }}>
      <Result
        status="404"
        title="页面未找到"
        subTitle={intl.formatMessage({ id: 'pages.404.subTitle' })}
        extra={
          <Button type="primary" onClick={() => history.push('/apps')}>
            返回应用桌面
          </Button>
        }
      />
    </ProCard>
  );
};

export default Exception404;
