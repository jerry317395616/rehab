import { App } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { ApiError, api, newRequestID } from '../services/api';
import type { Row } from '../services/types';

type Pending = {
  action: string;
  request_id: string;
  data: Row;
  applied: (value: Row) => Promise<void> | void;
};

export function useFollowupCommands(module = 'followup_workspace_api') {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Pending>();
  const [retryAllowed, setRetryAllowed] = useState(false);
  const locked = useRef(false);
  const uncertain = useRef<Pending | undefined>(undefined);
  useEffect(() => {
    const leave = (event: BeforeUnloadEvent) => {
      if (locked.current || uncertain.current) {
        event.preventDefault();
        event.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', leave);
    return () => window.removeEventListener('beforeunload', leave);
  }, []);
  const accept = async (reply: Row, request: Pending) => {
    if (!reply?.accepted || reply.request_id !== request.request_id)
      throw new ApiError('未取得匹配原请求的回执，请查询原请求。', 0);
    uncertain.current = undefined;
    setPending(undefined);
    setRetryAllowed(false);
    message.success(
      reply.result?.after?.deleted
        ? '已找到原办理回执；原草稿已删除，已打开保留的操作历史'
        : '本次办理已保存，已读取当前业务版本',
    );
    try {
      await request.applied({ ...reply.result, people: reply.people });
    } catch (error) {
      message.error(`已保存，但刷新未完成：${error instanceof Error ? error.message : '请重新读取原业务'}`);
    }
  };
  const send = async (request: Pending) => {
    if (locked.current) {
      message.info('正在办理，请稍候');
      return false;
    }
    locked.current = true;
    setBusy(true);
    try {
      const reply = await api<Row>(
        module + '.command',
        { action: request.action, request_id: request.request_id, data: request.data },
        true,
      );
      await accept(reply, request);
      return true;
    } catch (error) {
      if (!(error instanceof ApiError) || error.status === 0 || error.status >= 500) {
        uncertain.current = request;
        setPending(request);
        setRetryAllowed(false);
        message.warning('结果待确认，输入已保留，请先查询原请求');
      } else message.error(error.message);
      return false;
    } finally {
      locked.current = false;
      setBusy(false);
    }
  };
  return {
    busy,
    pending,
    retryAllowed,
    execute: (action: string, data: Row, applied: Pending['applied']) => {
      if (uncertain.current) {
        message.warning('请先核对原请求，避免重复办理');
        return Promise.resolve(false);
      }
      return send({ action, data: structuredClone(data), request_id: newRequestID(), applied });
    },
    recover: async () => {
      const request = uncertain.current;
      if (!request || locked.current) return;
      locked.current = true;
      setBusy(true);
      try {
        const reply = await api<Row>(
          module + '.receipt',
          {
            request_id: request.request_id,
            ...([
              'workbench_workspace_api',
              'message_workspace_api',
              'department_workspace_api',
              'nursing_workspace_api',
              'assessment_workspace_api',
            ].includes(module)
              ? { action: request.action }
              : {}),
          },
          true,
        );
        if (reply.found) await accept(reply, request);
        else {
          setRetryAllowed(true);
          message.info('尚未取得原请求回执，可继续查询或重试原请求');
        }
      } catch (error) {
        message.error(error instanceof Error ? error.message : '查询未完成，原请求保持待确认');
      } finally {
        locked.current = false;
        setBusy(false);
      }
    },
    retry: () => uncertain.current && send(uncertain.current),
  };
}
