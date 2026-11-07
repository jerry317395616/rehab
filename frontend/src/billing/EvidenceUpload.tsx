import { UploadOutlined } from '@ant-design/icons';
import { Alert, Button, Space, Typography, Upload } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { api } from '../services/api';
import { type Row, useBilling } from './shared';

export default function EvidenceUpload({
  record,
  expectedModified,
  value,
  onChange,
  onBusyChange,
}: {
  record: string;
  expectedModified: string;
  value?: string;
  onChange?: (v: string) => void;
  onBusyChange?: (busy: boolean) => void;
}) {
  const ui = useBilling();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<Row>();
  const activeRecord = useRef(record);
  activeRecord.current = record;
  const [pending, setPending] = useState<Row | null>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(`billing-upload-${record}`) || 'null');
    } catch {
      return null;
    }
  });
  useEffect(() => {
    activeRecord.current = record;
    setBusy(false);
    setError('');
    setResult(undefined);
    try {
      setPending(JSON.parse(sessionStorage.getItem(`billing-upload-${record}`) || 'null'));
    } catch {
      setPending(null);
    }
    return () => {
      activeRecord.current = '';
    };
  }, [record]);
  useEffect(() => {
    onBusyChange?.(busy || !!pending);
  }, [busy, pending, onBusyChange]);
  useEffect(() => () => onBusyChange?.(false), [onBusyChange]);
  const remember = (r: Row | null, target = record) => {
    if (activeRecord.current === target) setPending(r);
    if (r) sessionStorage.setItem(`billing-upload-${target}`, JSON.stringify(r));
    else sessionStorage.removeItem(`billing-upload-${target}`);
  };
  const upload = async (file: File) => {
    if (busy || pending) return;
    setBusy(true);
    setError('');
    ui.setDirty(true);
    const request = crypto.randomUUID();
    remember({ request, file_name: file.name });
    try {
      const body = new FormData();
      body.set('file', file);
      body.set('record', record);
      body.set('expected_modified', expectedModified);
      body.set('request', request);
      const r = await fetch('/api/method/rehab.billing_v11_files.upload', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'X-Frappe-CSRF-Token':
            document.querySelector<HTMLMetaElement>('meta[name="frappe-csrf-token"]')?.content || '',
        },
        body,
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok || data.exc) {
        if (r.status >= 400 && r.status < 500) remember(null);
        throw new Error('上传未确认，请核对文件、原业务权限与版本；网络异常先查询原请求。');
      }
      const receipt = data.message;
      if (receipt?.request_id !== request || receipt.record !== record || !receipt.found)
        throw new Error('附件回执未确认，请查询原请求。');
      if (activeRecord.current === record) {
        setResult(receipt);
        onChange?.(receipt.file);
      }
      remember(null);
    } catch (e) {
      if (activeRecord.current === record) setError((e as Error).message);
    } finally {
      if (activeRecord.current === record) setBusy(false);
    }
  };
  const recover = async () => {
    if (!pending) return;
    setBusy(true);
    try {
      const r = await api<Row>('billing_v11_files.receipt', { request: pending.request }, true);
      if (r.found && r.record !== record) throw new Error('附件回执原对象不一致，请重新核对。');
      if (r.found && activeRecord.current === record) {
        setResult(r);
        onChange?.(r.file);
        ui.setDirty(true);
      } else if (activeRecord.current === record) setError('服务器未找到本次附件，可重新选择文件上传。');
      remember(null);
    } catch (e) {
      if (activeRecord.current === record) setError((e as Error).message);
    } finally {
      if (activeRecord.current === record) setBusy(false);
    }
  };
  return (
    <Space orientation="vertical" style={{ width: '100%' }}>
      {!pending && (
        <Upload
          accept="application/pdf,.pdf"
          showUploadList={false}
          disabled={!record || busy || ui.writing || !!ui.pending}
          beforeUpload={(file) => {
            void upload(file);
            return Upload.LIST_IGNORE;
          }}
        >
          <Button
            aria-label="选择私有PDF证据"
            icon={<UploadOutlined />}
            loading={busy}
            disabled={!record || busy || ui.writing || !!ui.pending}
          >
            上传PDF证据
          </Button>
        </Upload>
      )}
      {pending && (
        <Button loading={busy} onClick={recover}>
          查询原附件上传结果
        </Button>
      )}
      {error && <Alert type="warning" showIcon title={error} />}{' '}
      {(result || value) && (
        <Typography.Link
          href={
            result?.url ||
            `/api/method/rehab.billing_v11_files.download?name=${encodeURIComponent(value || '')}`
          }
          target="_blank"
        >
          {result?.file_name || '查看已选证据'}
        </Typography.Link>
      )}
      <Typography.Text type="secondary">PDF，最大16MB；文件按当前原业务权限下载。</Typography.Text>
    </Space>
  );
}
export { EvidenceUpload };
