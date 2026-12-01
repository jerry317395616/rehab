import { SafetyCertificateOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { Alert, App, Button, Checkbox, Drawer, Form, Space, Tag } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import formStyles from '../FormSectionNav.module.css';
import useConfirmFormClose from '../useConfirmFormClose';
import styles from './DirectoryPane.module.css';
import {
  getPersonnelJobs,
  type PersonnelJobs,
  savePersonnelJobs,
} from './service';

export default function PersonnelJobsDrawer({
  user,
  onClose,
  onSaved,
}: {
  user: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { message } = App.useApp();
  const [jobs, setJobs] = useState<PersonnelJobs>();
  const [selected, setSelected] = useState<string[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState(false);
  const busy = useRef(false);
  const confirmClose = useConfirmFormClose();

  useEffect(() => {
    let active = true;
    setError('');
    setJobs(undefined);
    setConfirmed(false);
    getPersonnelJobs(user)
      .then((result) => {
        if (active) {
          setJobs(result);
          setSelected(result.selected);
        }
      })
      .catch((reason) => {
        if (active) setError(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [user, attempt]);

  const losesDesk =
    jobs?.requires_desk &&
    !jobs.options.some(
      (item) => item.desk_access && selected.includes(item.name),
    );
  const changed =
    jobs &&
    (selected.length !== jobs.selected.length ||
      selected.some((key) => !jobs.selected.includes(key)));

  function close() {
    if (!busy.current)
      confirmClose(Boolean(changed), '放弃尚未保存的岗位修改？', onClose);
  }
  async function save() {
    if (
      !jobs?.can_edit ||
      busy.current ||
      !changed ||
      (losesDesk && !confirmed)
    )
      return;
    busy.current = true;
    setSaving(true);
    setError('');
    try {
      await savePersonnelJobs({
        user,
        modified: jobs.modified,
        roles: selected,
        confirm_loss_of_desk_access: !!losesDesk && confirmed,
      });
      message.success('康复岗位已保存');
      onSaved();
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      busy.current = false;
      setSaving(false);
    }
  }

  return (
    <Drawer
      open
      title="配置康复岗位"
      size="min(480px, 100vw)"
      onClose={close}
      loading={!jobs && !error}
      footer={
        <Space>
          <Button disabled={saving} onClick={close}>
            关闭
          </Button>
          {jobs?.can_edit && (
            <Button
              type="primary"
              loading={saving}
              disabled={!changed || (!!losesDesk && !confirmed)}
              onClick={save}
            >
              保存岗位
            </Button>
          )}
        </Space>
      }
    >
      {error && (
        <Alert
          type="error"
          showIcon
          title={error}
          action={
            <Button
              size="small"
              disabled={saving}
              onClick={() => setAttempt((n) => n + 1)}
            >
              重新加载
            </Button>
          }
        />
      )}
      {jobs && (
        <Form layout="vertical">
          <ProCard className={styles.panel}>
            <div className={styles.identity}>
              <SafetyCertificateOutlined className={styles.icon} />
              <div>
                <span className={styles.detail}>登录账号</span>
                <strong style={{ display: 'block' }}>{user}</strong>
              </div>
            </div>
          </ProCard>
          <ProCard className={styles.panel} title="岗位分配">
            {jobs.can_edit && (
              <Form.Item label="康复岗位">
                <Checkbox.Group
                  aria-label="康复岗位"
                  className={formStyles.jobOptions}
                  value={selected}
                  disabled={saving}
                  onChange={(values) => {
                    setSelected(values.map(String));
                    setConfirmed(false);
                  }}
                  options={jobs.options.map((row) => ({
                    label: row.label,
                    value: row.name,
                  }))}
                />
              </Form.Item>
            )}
            {jobs.fixed_jobs.length > 0 && (
              <Form.Item label="只读岗位">
                {jobs.fixed_jobs.map((job) => (
                  <Tag key={job}>{job}</Tag>
                ))}
              </Form.Item>
            )}
            {jobs.profile_managed && (
              <Alert
                type="info"
                showIcon
                title="此人的岗位由角色配置统一管理。"
              />
            )}
            {!jobs.can_edit && !jobs.profile_managed && (
              <Alert
                type="info"
                showIcon
                title="当前账号仅可查看此人的康复岗位。"
              />
            )}
            {jobs.can_edit && losesDesk && changed && (
              <Checkbox
                checked={confirmed}
                disabled={saving}
                onChange={(e) => setConfirmed(e.target.checked)}
              >
                确认移除最后一个工作台岗位，此人将无法进入工作台
              </Checkbox>
            )}
          </ProCard>
        </Form>
      )}
    </Drawer>
  );
}
