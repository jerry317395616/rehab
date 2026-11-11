import {
  ProForm,
  ProFormSelect,
  ProFormText,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, Button, Checkbox, InputNumber, Modal, Space } from 'antd';
import React, { useState } from 'react';
import { errorMessage } from './feedback';
import { get, post, searchPriceOptions } from './service';

type BillingLine = {
  key: string;
  item_code: string;
  uom: string;
  default_qty: string;
  requirement: 'Required' | 'Optional';
  quantity_mode: 'Fixed' | 'Actual';
};
type Selection = { session: string; price_list: string };
type Preview = {
  rows: {
    rehab_charge_line: string;
    item_code: string;
    uom: string;
    qty: string;
    rate: number;
    currency: string;
  }[];
  confirmation: string;
};

export default function ChargeInvoice() {
  const [source, setSource] = useState<Selection>();
  const [lines, setLines] = useState<BillingLine[]>([]);
  const [chosen, setChosen] = useState<Record<string, number | null>>({});
  const [preview, setPreview] = useState<Preview>();
  const [error, setError] = useState<string>();
  const [saved, setSaved] = useState<string>();
  const [busy, setBusy] = useState(false);
  const update = (key: string, quantity: number | null | undefined) => {
    setChosen((old) => {
      const next = { ...old };
      if (quantity === undefined) delete next[key];
      else next[key] = quantity;
      return next;
    });
  };
  return (
    <Space orientation="vertical" size="large" style={{ width: '100%' }}>
      {error && <Alert type="error" showIcon title={error} />}
      {saved && (
        <Alert type="success" showIcon title={`收费草稿已生成 ${saved}`} />
      )}
      <ProForm<Selection>
        onFinish={async (value) => {
          setError(undefined);
          setSaved(undefined);
          setSource(undefined);
          try {
            const result = await get<{ lines: BillingLine[] }>(
              'charge_billing',
              'get_session_lines',
              { session: value.session.trim() },
            );
            setSource({ ...value, session: value.session.trim() });
            setLines(result.lines);
            setChosen({});
            return true;
          } catch (reason) {
            setError(errorMessage(reason));
            return false;
          }
        }}
        submitter={{
          searchConfig: { submitText: '读取收费明细' },
          render: (_, buttons) => [buttons[1]],
        }}
      >
        <ProFormText
          name="session"
          label="已提交的治疗记录编号"
          rules={[{ required: true, whitespace: true }]}
          fieldProps={{ maxLength: 140 }}
        />
        <ProFormSelect
          name="price_list"
          label="销售价目表"
          showSearch
          request={({ keyWords }) =>
            searchPriceOptions('price_list', keyWords || '')
          }
          fieldProps={{ filterOption: false }}
          rules={[{ required: true }]}
        />
      </ProForm>
      {source && (
        <ProTable<BillingLine>
          rowKey="key"
          search={false}
          options={false}
          pagination={false}
          dataSource={lines}
          headerTitle="本次收费项目"
          columns={[
            { title: '收费项目', dataIndex: 'item_code' },
            { title: '计价单位', dataIndex: 'uom' },
            {
              title: '计费属性',
              render: (_, row) =>
                row.requirement === 'Required' ? (
                  '必选项'
                ) : (
                  <Checkbox
                    checked={Object.hasOwn(chosen, row.key)}
                    onChange={(event) =>
                      update(
                        row.key,
                        event.target.checked
                          ? row.quantity_mode === 'Fixed'
                            ? Number(row.default_qty)
                            : null
                          : undefined,
                      )
                    }
                  >
                    本次使用
                  </Checkbox>
                ),
            },
            {
              title: '计费数量',
              render: (_, row) =>
                row.quantity_mode === 'Fixed' ? (
                  row.default_qty
                ) : (
                  <InputNumber
                    aria-label={`${row.item_code}实际数量`}
                    min={0.000001}
                    disabled={
                      row.requirement === 'Optional' &&
                      !Object.hasOwn(chosen, row.key)
                    }
                    value={chosen[row.key] ?? null}
                    onChange={(value) => update(row.key, value)}
                  />
                ),
            },
          ]}
          toolBarRender={() => [
            <Button
              key="preview"
              type="primary"
              loading={busy}
              onClick={async () => {
                setError(undefined);
                setBusy(true);
                try {
                  setPreview(
                    await post<Preview>('charge_billing', 'preview_session', {
                      ...source,
                      selections: chosen,
                    }),
                  );
                } catch (reason) {
                  setError(errorMessage(reason));
                } finally {
                  setBusy(false);
                }
              }}
            >
              预览收费
            </Button>,
          ]}
        />
      )}
      <Modal
        title="确认生成收费草稿"
        open={Boolean(preview)}
        width={760}
        confirmLoading={busy}
        onCancel={() => {
          if (!busy) setPreview(undefined);
        }}
        okText="生成收费草稿"
        cancelText="返回"
        onOk={async () => {
          if (!source || !preview || busy) return;
          setBusy(true);
          setError(undefined);
          try {
            const result = await post(
              'charge_billing',
              'create_session_invoice',
              {
                ...source,
                selections: chosen,
                confirmation: preview.confirmation,
              },
            );
            setSaved(result.name);
            setSource(undefined);
            setPreview(undefined);
          } catch (reason) {
            setError(errorMessage(reason));
            setPreview(undefined);
          } finally {
            setBusy(false);
          }
        }}
      >
        <ProTable
          rowKey="rehab_charge_line"
          search={false}
          options={false}
          pagination={false}
          dataSource={preview?.rows || []}
          columns={[
            { title: '收费项目', dataIndex: 'item_code' },
            { title: '数量', dataIndex: 'qty' },
            { title: '单位', dataIndex: 'uom' },
            { title: '目录单价', dataIndex: 'rate' },
            { title: '币种', dataIndex: 'currency' },
          ]}
        />
      </Modal>
    </Space>
  );
}
