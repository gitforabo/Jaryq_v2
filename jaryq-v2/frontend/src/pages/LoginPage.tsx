import React, { useState } from 'react';
import { Card, Form, Input, Button, Typography, Alert } from 'antd';
import { LockOutlined, UserOutlined, ThunderboltFilled } from '@ant-design/icons';
import { apiFetch, setAuthSession, UserInfo } from '../api';

interface Props {
  onLogin: (u: UserInfo) => void;
}

export const LoginPage: React.FC<Props> = ({ onLogin }) => {
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');

  const handleFinish = async (values: { email: string; password: string }) => {
    setErr('');
    setLoading(true);
    try {
      const res = await apiFetch<{ access_token: string; user: UserInfo }>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify(values),
      });
      setAuthSession(res.access_token, res.user);
      onLogin(res.user);
    } catch (e: any) {
      setErr(e.message || 'Ошибка входа');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'linear-gradient(135deg, #e0f2fe 0%, #f8fafc 60%, #e2e8f0 100%)',
        padding: 16,
      }}
    >
      <Card
        style={{ width: '100%', maxWidth: 410, borderRadius: 12, boxShadow: '0 10px 30px rgba(15,23,42,0.08)' }}
      >
        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: 14,
              background: '#0284c7',
              color: '#fff',
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 28,
              marginBottom: 12,
            }}
          >
            <ThunderboltFilled />
          </div>
          <Typography.Title level={3} style={{ margin: 0 }}>
            Jaryq v2
          </Typography.Title>
          <Typography.Text type="secondary">
            АСУ наружного освещения г. Уральск
          </Typography.Text>
        </div>

        {err && <Alert type="error" message={err} showIcon style={{ marginBottom: 16 }} />}

        <Form layout="vertical" onFinish={handleFinish} size="large">
          <Form.Item
            label="Электронная почта (Логин)"
            name="email"
            rules={[{ required: true, message: 'Введите email' }]}
          >
            <Input prefix={<UserOutlined />} placeholder="name@oraljaryq.kz" autoComplete="username" />
          </Form.Item>
          <Form.Item
            label="Пароль"
            name="password"
            rules={[{ required: true, message: 'Введите пароль' }]}
          >
            <Input.Password prefix={<LockOutlined />} placeholder="Пароль" autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={loading}>
            Войти в систему
          </Button>
        </Form>
      </Card>
    </div>
  );
};
