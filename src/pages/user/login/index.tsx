import { LockOutlined, UserOutlined } from '@ant-design/icons';
import { LoginForm, ProFormText } from '@ant-design/pro-components';
import { Helmet, history, useModel } from '@umijs/max';
import { Alert, Button, QRCode } from 'antd';
import React, { useState } from 'react';
import {
  authErrorMessage,
  getSession,
  login,
  type Verification,
} from '@/services/rehab/auth';
import { localRoute, safeReturnPath } from '@/services/rehab/session';

type LoginValues = { username: string; password: string; otp: string };
type Challenge = { id: string; account: string; verification: Verification };

export default function Login() {
  const { setInitialState } = useModel('@@initialState');
  const [error, setError] = useState('');
  const [challenge, setChallenge] = useState<Challenge>();
  const [resetRequired, setResetRequired] = useState(false);
  const submit = async (values: LoginValues) => {
    setError('');
    try {
      const result = await login(
        challenge
          ? { tmp_id: challenge.id, otp: values.otp }
          : { usr: values.username.trim(), pwd: values.password },
      );
      if (result.verification && result.tmp_id) {
        setChallenge({
          id: result.tmp_id,
          account: challenge?.account || values.username,
          verification: result.verification,
        });
        if (result.verification.token_delivery === false)
          setError('验证码未能发送，请通过原版登录入口联系管理员核对。');
        return false;
      }
      if (result.message === 'Password Reset') {
        setResetRequired(true);
        return false;
      }
      if (
        !['logged in', 'no app'].includes(result.message?.toLowerCase() || '')
      ) {
        setError('登录尚未完成，请通过原版登录入口核对账号状态。');
        return false;
      }
      const user = await getSession();
      await setInitialState((state) => ({
        ...state,
        currentUser: user,
        authFailure: undefined,
      }));
      history.replace(
        localRoute(
          safeReturnPath(
            new URLSearchParams(window.location.search).get('redirect'),
          ),
        ),
      );
      return true;
    } catch (failure) {
      setError(authErrorMessage(failure));
      return false;
    }
  };
  const secret = challenge?.verification.otp_secret;
  return (
    <div style={{ minHeight: '100vh', padding: '48px 16px' }}>
      <Helmet>
        <title>登录 · 康复管理</title>
      </Helmet>
      <LoginForm<LoginValues>
        key={
          challenge
            ? challenge.id + (secret ? '-setup' : '-verify')
            : 'password'
        }
        title="康复管理"
        subTitle="使用医院授权账号登录"
        logo="/assets/rehab/images/rehab.svg"
        contentStyle={{ width: '100%', maxWidth: 360 }}
        submitter={{
          searchConfig: { submitText: challenge ? '验证并登录' : '登录' },
          submitButtonProps: { disabled: resetRequired },
        }}
        onFinish={submit}
      >
        {error && <Alert type="error" showIcon title={error} />}
        {resetRequired && (
          <Alert
            type="warning"
            showIcon
            title="当前密码需要更新，请通过原版登录入口完成密码重置。"
          />
        )}
        {challenge ? (
          <>
            <Alert
              type="info"
              showIcon
              title={
                secret
                  ? '请使用验证器扫描二维码，再输入动态验证码。'
                  : challenge.verification.prompt ||
                    '请输入验证器生成的动态验证码。'
              }
            />
            {secret && (
              <QRCode
                value={
                  'otpauth://totp/' +
                  encodeURIComponent(challenge.account) +
                  '?secret=' +
                  encodeURIComponent(secret) +
                  '&issuer=' +
                  encodeURIComponent(window.location.hostname)
                }
              />
            )}
            <ProFormText
              name="otp"
              label="验证码"
              fieldProps={{
                autoComplete: 'one-time-code',
                inputMode: 'numeric',
              }}
              rules={[{ required: true, message: '请输入验证码' }]}
            />
            <Button
              type="link"
              onClick={() => {
                setChallenge(undefined);
                setError('');
              }}
            >
              重新输入账号密码
            </Button>
          </>
        ) : (
          <>
            <ProFormText
              name="username"
              label="账号"
              placeholder="请输入医院账号"
              fieldProps={{
                prefix: <UserOutlined />,
                autoComplete: 'username',
              }}
              rules={[
                { required: true, whitespace: true, message: '请输入账号' },
              ]}
            />
            <ProFormText.Password
              name="password"
              label="密码"
              placeholder="请输入密码"
              fieldProps={{
                prefix: <LockOutlined />,
                autoComplete: 'current-password',
              }}
              rules={[{ required: true, message: '请输入密码' }]}
            />
          </>
        )}
        <Button type="link" href="/login#forgot">
          忘记密码
        </Button>
        <Button type="link" href="/login">
          原版登录入口
        </Button>
      </LoginForm>
    </div>
  );
}
