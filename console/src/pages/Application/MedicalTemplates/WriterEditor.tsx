import { SnippetsOutlined } from '@ant-design/icons';
import { Alert, App, Button, Drawer, Select, Space, Typography } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { DataTitle, dataStyles } from '../DataWorkspace';
import { type Detail, sync, type WriterSession } from './service';

type EmbeddedEditor = HTMLElement & {
  editor?: {
    getHTML(): string;
    commands: {
      focus(): boolean;
      insertContent(value: string): boolean;
      setContent(html: string, options: { emitUpdate: boolean }): boolean;
    };
  };
};

function embeddedEditor(frame: HTMLIFrameElement | null, url: string) {
  const doc = frame?.contentDocument;
  const path = doc?.location.pathname;
  if (path !== url && !path?.startsWith(`${url}/`)) return;
  return doc?.querySelector<EmbeddedEditor>(
    '.tiptap.ProseMirror[contenteditable="true"]',
  )?.editor;
}

export default function WriterEditor({
  name,
  session,
  savedBody,
  fields,
  onClose,
  onSave,
}: {
  name: string;
  session: WriterSession;
  savedBody?: string;
  fields: Record<string, string>;
  onClose: () => void;
  onSave: (detail: Detail) => void;
}) {
  const { modal } = App.useApp();
  const [frame, setFrame] = useState<HTMLIFrameElement | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [ready, setReady] = useState(false);
  const [localDraft, setLocalDraft] = useState<string>();
  const [loadError, setLoadError] = useState('');
  const [variable, setVariable] = useState<string>();
  const [error, setError] = useState('');
  const saving = useRef(false);
  const initialBody = useRef('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const iframe = frame;
    if (!iframe) return;
    let interval: number;
    let timeout: number;
    let initialized: Document | null = null;
    function stop() {
      window.clearInterval(interval);
      window.clearTimeout(timeout);
    }
    function initialize() {
      const active = embeddedEditor(iframe, session.url);
      if (!active) return;
      stop();
      try {
        const original = active.getHTML();
        if (savedBody && original !== savedBody) {
          // Writer can mount a cached document before its fresh response arrives.
          if (!active.commands.setContent(savedBody, { emitUpdate: false })) {
            throw new Error('无法载入已保存的模板正文。请重新加载编辑器。');
          }
          if (active.getHTML() !== original) setLocalDraft(original);
        }
        initialBody.current = active.getHTML();
        initialized = iframe?.contentDocument ?? null;
        setReady(true);
      } catch (reason) {
        setLoadError(errorMessage(reason));
      }
    }
    function start() {
      if (initialized && initialized === iframe?.contentDocument) return;
      stop();
      setReady(false);
      setLoadError('');
      setLocalDraft(undefined);
      interval = window.setInterval(initialize, 100);
      timeout = window.setTimeout(() => {
        stop();
        setLoadError('Writer 编辑区尚未就绪。请重新加载，或核对文档编辑权限。');
      }, 45000);
      initialize();
    }
    start();
    iframe.addEventListener('load', start);
    return () => {
      stop();
      iframe.removeEventListener('load', start);
    };
  }, [session.url, savedBody, frame]);

  function editor() {
    const active = embeddedEditor(frame, session.url);
    if (!ready || !active) {
      throw new Error(
        'Writer 编辑区尚未就绪。请等待加载，并核对当前文档的编辑权限。',
      );
    }
    return active;
  }

  function restoreLocalDraft() {
    if (!localDraft) return;
    modal.confirm({
      title: '用本机正文替换当前编辑内容？',
      content: '保存在模板中的正文会在你再次点击「保存模板正文」后更新。',
      okText: '使用本机正文',
      cancelText: '保留当前编辑内容',
      onOk() {
        if (editor().commands.setContent(localDraft, { emitUpdate: true })) {
          setLocalDraft(undefined);
        }
      },
    });
  }

  function close() {
    if (saving.current) return;
    const active = ready && embeddedEditor(frame, session.url);
    if (!active || active.getHTML() === initialBody.current) {
      onClose();
      return;
    }
    modal.confirm({
      title: '关闭正文编辑器？',
      content: '这次编辑尚未保存到模板草稿。',
      okText: '放弃本次编辑',
      cancelText: '继续编辑',
      onOk: onClose,
    });
  }

  function insert() {
    if (!variable || !Object.hasOwn(fields, variable)) return;
    setError('');
    try {
      const active = editor();
      active.commands.focus();
      if (!active.commands.insertContent(`{{${variable}}}`)) {
        throw new Error('字段未插入，请在正文内选择插入位置后重试。');
      }
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  async function save() {
    if (saving.current) return;
    saving.current = true;
    setError('');
    setBusy(true);
    try {
      const updated = await sync(name, session.modified, editor().getHTML());
      onSave(updated);
    } catch (reason) {
      const details = errorMessage(reason);
      setError(
        details === '当前记录正被其他操作处理，本次操作已回滚，请刷新后重试。'
          ? '模板暂时被占用，正文仍在当前编辑窗口。请稍后再次点击「保存模板正文」。'
          : details,
      );
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  return (
    <Drawer
      open
      title="Writer 模板正文"
      size="min(100vw, 1320px)"
      onClose={close}
      closable={!busy}
      keyboard={!busy}
      mask={{ closable: false }}
      extra={
        <Button type="primary" disabled={!ready} loading={busy} onClick={save}>
          保存模板正文
        </Button>
      }
    >
      <Space orientation="vertical" style={{ width: '100%' }}>
        {error && <Alert showIcon type="error" title={error} />}
        {loadError && (
          <Alert
            showIcon
            type="error"
            title={loadError}
            action={
              <Button onClick={() => setAttempt((value) => value + 1)}>
                重新加载
              </Button>
            }
          />
        )}
        {localDraft && (
          <Alert
            showIcon
            type="info"
            title="已载入上次保存的模板正文。本机还留有一份不同的正文。"
            action={
              <Button disabled={busy} onClick={restoreLocalDraft}>
                使用本机正文
              </Button>
            }
          />
        )}
        <div className={dataStyles.actionBar}>
          <DataTitle icon={<SnippetsOutlined />}>模板字段</DataTitle>
          <Select
            aria-label="模板字段"
            placeholder="查找模板字段"
            style={{ width: 200, maxWidth: '100%' }}
            showSearch={{ optionFilterProp: 'label' }}
            value={variable}
            onChange={setVariable}
            options={Object.entries(fields).map(([value, label]) => ({
              value,
              label,
            }))}
          />
          {variable && (
            <Typography.Text
              code
              aria-live="polite"
            >{`{{${variable}}}`}</Typography.Text>
          )}
          <Button onClick={insert} disabled={!ready || !variable || busy}>
            插入字段
          </Button>
        </div>
        {!ready && !loadError && (
          <Typography.Text role="status">正在载入模板正文…</Typography.Text>
        )}
        <iframe
          key={attempt}
          ref={setFrame}
          title="Frappe Writer"
          src={session.url}
          style={{
            width: '100%',
            height: 'max(240px, calc(100dvh - 190px))',
            border: 0,
            visibility: ready ? 'visible' : 'hidden',
          }}
        />
      </Space>
    </Drawer>
  );
}
