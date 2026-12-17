import React, { useEffect, useMemo, useState } from 'react';
import {
  Button,
  Card,
  Col,
  Drawer,
  Form,
  Image,
  Input,
  Modal,
  Row,
  Segmented,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Upload,
  Typography,
  message,
} from 'antd';
import {
  CheckOutlined,
  FilePdfOutlined,
  PlusOutlined,
  PrinterOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { apiFetch, authMediaUrl, downloadWithAuth, getToken, hasPerm, UserInfo } from '../api';
import { IncidentsAnalyticsTab } from '../components/IncidentsAnalyticsTab';

interface Props {
  user: UserInfo;
  wsTick: number;
  onOpenCabinetOnMap?: (cabinetId: number) => void;
}

export const IncidentsOrdersPage: React.FC<Props> = ({ user, wsTick, onOpenCabinetOnMap }) => {
  const [incFilter, setIncFilter] = useState<string>('open');
  const [selectedRuleCodes, setSelectedRuleCodes] = useState<string[]>([]);
  const [incSearch, setIncSearch] = useState<string>('');
  const [rules, setRules] = useState<any[]>([]);
  const [incidents, setIncidents] = useState<any[]>([]);
  const [selectedIncKeys, setSelectedIncKeys] = useState<React.Key[]>([]);

  const [woFilter, setWoFilter] = useState<string>('all');
  const [orders, setOrders] = useState<any[]>([]);
  const [cabinets, setCabinets] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);

  const [activeWo, setActiveWo] = useState<any>(null);
  const [woDrawer, setWoDrawer] = useState(false);
  const [commentText, setCommentText] = useState('');

  const [createWoModal, setCreateWoModal] = useState(false);
  const [woForm] = Form.useForm();

  const canViewInc = hasPerm(user, 'incidents_view');
  const canManageInc = hasPerm(user, 'incidents_manage');
  const canViewWo = hasPerm(user, 'work_orders_view');
  const canManageWo = hasPerm(user, 'work_orders_manage');
  const canExecWo = hasPerm(user, 'work_orders_execute');
  const canViewIncReport = canViewInc || hasPerm(user, 'reports_view');

  const loadStaticCatalogs = async () => {
    try {
      const [ruleData, cabData, usrData] = await Promise.all([
        apiFetch('/api/rules'),
        apiFetch('/api/cabinets'),
        apiFetch('/api/users'),
      ]);
      setRules(ruleData);
      setCabinets(cabData);
      setUsers(usrData);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const loadData = async () => {
    setLoading(true);
    try {
      const [incData, woData] = await Promise.all([
        canViewInc ? apiFetch(`/api/incidents?status=${incFilter}&limit=2000`) : Promise.resolve([]),
        canViewWo ? apiFetch(`/api/work-orders?status=${woFilter}`) : Promise.resolve([]),
      ]);
      setIncidents(incData);
      setOrders(woData);
      if (activeWo) {
        const refreshed = woData.find((x: any) => x.id === activeWo.id);
        if (refreshed) setActiveWo(refreshed);
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadStaticCatalogs();
  }, []);

  useEffect(() => {
    loadData();
  }, [incFilter, woFilter, wsTick]);

  const handleAck = async (id: number) => {
    await apiFetch(`/api/incidents/${id}/acknowledge`, { method: 'POST' });
    message.success('Уведомление подтверждено');
    loadData();
  };

  const handleResolve = async (id: number) => {
    await apiFetch(`/api/incidents/${id}/resolve`, { method: 'POST' });
    message.success('Инцидент закрыт');
    loadData();
  };

  const handlePrintSelected = () => {
    if (!selectedIncKeys.length) {
      message.warning('Отметьте галочками хотя бы одно уведомление');
      return;
    }
    downloadWithAuth(`/api/incidents/print-pdf?ids=${selectedIncKeys.join(',')}`).catch((e) =>
      message.error(e.message)
    );
  };

  const handleCreateWo = async (vals: any) => {
    try {
      await apiFetch('/api/work-orders', {
        method: 'POST',
        body: JSON.stringify({
          ...vals,
          incident_ids: selectedIncKeys.map(Number),
        }),
      });
      message.success('Заявка на ремонт создана');
      setSelectedIncKeys([]);
      setCreateWoModal(false);
      loadData();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleWoStatus = async (wo: any, newStatus: string, note = '') => {
    try {
      const updated = await apiFetch(`/api/work-orders/${wo.id}`, {
        method: 'PUT',
        body: JSON.stringify({
          status: newStatus,
          resolution_note: note || wo.resolution_note || '',
        }),
      });
      setActiveWo(updated);
      message.success('Статус заявки обновлён');
      loadData();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleAddComment = async () => {
    if (!activeWo || !commentText.trim()) return;
    await apiFetch(`/api/work-orders/${activeWo.id}/comments`, {
      method: 'POST',
      body: JSON.stringify({ body: commentText }),
    });
    setCommentText('');
    loadData();
  };

  // Подсчёт количества инцидентов по каждому типу неисправности
  const ruleCounts = useMemo(() => {
    const map: Record<string, { count: number; title: string; severity: string }> = {};
    rules.forEach((r) => {
      map[r.code] = { count: 0, title: r.name, severity: r.severity };
    });
    incidents.forEach((inc) => {
      if (!map[inc.rule_code]) {
        map[inc.rule_code] = { count: 0, title: inc.title, severity: inc.severity };
      }
      map[inc.rule_code].count += 1;
    });
    return map;
  }, [incidents, rules]);

  // Выборочная фильтрация таблицы по выбранным типам неисправностей и поиску по ШУНО/адресу
  const filteredIncidents = useMemo(() => {
    const q = incSearch.trim().toLowerCase();
    return incidents.filter((inc) => {
      if (selectedRuleCodes.length > 0 && !selectedRuleCodes.includes(inc.rule_code)) {
        return false;
      }
      if (q) {
        const hay = `${inc.shuno_number} ${inc.object_name || ''} ${inc.address || ''} ${inc.title || ''} ${inc.details || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [incidents, selectedRuleCodes, incSearch]);

  const toggleRuleChip = (code: string) => {
    setSelectedRuleCodes((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]
    );
  };

  return (
    <div style={{ padding: 16 }}>
      <Tabs
        defaultActiveKey={user.role_code === 'brigade' || !canViewInc ? 'orders' : 'incidents'}
        items={[
          ...(canViewInc
            ? [
              {
                key: 'incidents',
                label: 'Аварии и уведомления (авто-восстановление)',
                children: (
                  <Card
                    title={
                      <Space wrap size={8}>
                        <Segmented
                          value={incFilter}
                          onChange={(v) => setIncFilter(String(v))}
                          options={[
                            { label: 'Открытые', value: 'open' },
                            { label: 'Новые', value: 'active' },
                            { label: 'В работе', value: 'acknowledged' },
                            { label: 'Закрытые / Архив', value: 'resolved' },
                          ]}
                        />
                        <Input
                          allowClear
                          style={{ width: 230 }}
                          placeholder="Поиск: № ШУНО, адрес..."
                          value={incSearch}
                          onChange={(e) => setIncSearch(e.target.value)}
                        />
                      </Space>
                    }
                    extra={
                      <Space wrap>
                        <Button icon={<PrinterOutlined />} onClick={handlePrintSelected}>
                          Печать PDF ({selectedIncKeys.length})
                        </Button>
                        {canManageWo && (
                          <Button
                            type="primary"
                            icon={<PlusOutlined />}
                            onClick={() => {
                              woForm.resetFields();
                              if (selectedIncKeys.length > 0) {
                                const firstInc = incidents.find((x) => x.id === Number(selectedIncKeys[0]));
                                if (firstInc) {
                                  woForm.setFieldsValue({
                                    cabinet_id: firstInc.cabinet_id,
                                    title: firstInc.title,
                                    description: firstInc.details,
                                    priority: firstInc.severity === 'critical' ? 'urgent' : 'normal',
                                  });
                                }
                              }
                              setCreateWoModal(true);
                            }}
                          >
                            Создать наряд бригаде
                          </Button>
                        )}
                        <Button icon={<ReloadOutlined />} onClick={loadData} />
                      </Space>
                    }
                  >
                    {/* Быстрые интерактивные плашки фильтрации по видам неисправностей */}
                    <div style={{ marginBottom: 12, display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
                      <Tag
                        style={{ cursor: 'pointer', padding: '3px 10px', marginInlineEnd: 0, fontWeight: selectedRuleCodes.length === 0 ? 600 : 400 }}
                        color={selectedRuleCodes.length === 0 ? 'blue' : 'default'}
                        onClick={() => setSelectedRuleCodes([])}
                      >
                        Все неисправности ({incidents.length})
                      </Tag>
                      {Object.entries(ruleCounts)
                        .filter(([_, info]) => info.count > 0 || selectedRuleCodes.length > 0)
                        .map(([code, info]) => {
                          const active = selectedRuleCodes.includes(code);
                          return (
                            <Tag
                              key={code}
                              style={{
                                cursor: 'pointer',
                                padding: '3px 10px',
                                marginInlineEnd: 0,
                                borderStyle: active ? 'solid' : 'dashed',
                                fontWeight: active ? 600 : 400,
                              }}
                              color={active ? (info.severity === 'critical' ? 'red' : 'orange') : 'default'}
                              onClick={() => toggleRuleChip(code)}
                            >
                              {info.title}: <b>{info.count}</b>
                            </Tag>
                          );
                        })}
                    </div>

                    <Table
                      rowKey="id"
                      size="small"
                      loading={loading}
                      rowSelection={{
                        selectedRowKeys: selectedIncKeys,
                        onChange: setSelectedIncKeys,
                      }}
                      dataSource={filteredIncidents}
                      scroll={{ x: 850 }}
                      columns={[
                        {
                          title: 'ШУНО',
                          width: 110,
                          render: (_, r: any) =>
                            onOpenCabinetOnMap ? (
                              <Button
                                type="link"
                                size="small"
                                style={{ padding: 0, fontWeight: 700 }}
                                title="Показать ШУНО на карте"
                                onClick={() => onOpenCabinetOnMap(r.cabinet_id)}
                              >
                                №{r.shuno_number}
                              </Button>
                            ) : (
                              <b>№{r.shuno_number}</b>
                            ),
                        },
                        { title: 'Адрес', dataIndex: 'address' },
                        {
                          title: 'Неисправность',
                          render: (_, r: any) => (
                            <div>
                              <Tag color={r.severity === 'critical' ? 'error' : 'warning'}>{r.title}</Tag>
                              <span style={{ fontSize: 12, color: '#475569' }}>{r.details}</span>
                            </div>
                          ),
                        },
                        { title: 'Время появления', dataIndex: 'opened_at', width: 160 },
                        {
                          title: 'Статус',
                          width: 150,
                          render: (_, r: any) => {
                            if (r.status === 'active') return <Tag color="error">Активна</Tag>;
                            if (r.status === 'acknowledged') return <Tag color="processing">Подтверждена</Tag>;
                            return (
                              <Tag color="success">
                                {r.auto_resolved ? 'Авто-норма' : 'Закрыта'}
                              </Tag>
                            );
                          },
                        },
                        {
                          title: 'Действия',
                          width: 190,
                          render: (_, r: any) =>
                            canManageInc &&
                            r.status !== 'resolved' && (
                              <Space size={4}>
                                {r.status === 'active' && (
                                  <Button size="small" onClick={() => handleAck(r.id)}>
                                    Принять
                                  </Button>
                                )}
                                <Button size="small" type="primary" ghost onClick={() => handleResolve(r.id)}>
                                  Закрыть
                                </Button>
                              </Space>
                            ),
                        },
                      ]}
                    />
                  </Card>
                ),
              },
            ]
            : []),
          ...(canViewWo
            ? [
              {
                key: 'orders',
                label: 'Наряды-заявки на ремонт (Выездные бригады)',
                children: (
                  <Card
                    title={
                      <Segmented
                        value={woFilter}
                        onChange={(v) => setWoFilter(String(v))}
                        options={[
                          { label: 'Все заявки', value: 'all' },
                          { label: 'Новые', value: 'new' },
                          { label: 'В работе', value: 'in_progress' },
                          { label: 'Выполненные', value: 'completed' },
                        ]}
                      />
                    }
                    extra={
                      <Space>
                        {canManageWo && (
                          <Button
                            type="primary"
                            icon={<PlusOutlined />}
                            onClick={() => {
                              woForm.resetFields();
                              woForm.setFieldsValue({ priority: 'normal' });
                              setCreateWoModal(true);
                            }}
                          >
                            Новая заявка
                          </Button>
                        )}
                        <Button icon={<ReloadOutlined />} onClick={loadData} />
                      </Space>
                    }
                  >
                    <Table
                      rowKey="id"
                      size="small"
                      loading={loading}
                      dataSource={orders}
                      scroll={{ x: 820 }}
                      columns={[
                        { title: '№', dataIndex: 'id', width: 65, render: (v) => `#${v}` },
                        {
                          title: 'ШУНО / Адрес',
                          render: (_, r: any) => (
                            <div>
                              {onOpenCabinetOnMap ? (
                                <Button
                                  type="link"
                                  size="small"
                                  style={{ padding: 0, height: 'auto', fontWeight: 700 }}
                                  title="Показать ШУНО на карте"
                                  onClick={() => onOpenCabinetOnMap(r.cabinet_id)}
                                >
                                  ШУНО №{r.shuno_number}
                                </Button>
                              ) : (
                                <b>ШУНО №{r.shuno_number}</b>
                              )}{' '}
                              ({r.object_name || '—'})
                              <div style={{ fontSize: 12, color: '#64748b' }}>{r.address}</div>
                            </div>
                          ),
                        },
                        { title: 'Задача', dataIndex: 'title' },
                        {
                          title: 'Приоритет',
                          dataIndex: 'priority',
                          width: 115,
                          render: (p) => (
                            <Tag color={p === 'urgent' ? 'error' : p === 'high' ? 'warning' : 'blue'}>
                              {p === 'urgent' ? 'Аварийный' : p === 'high' ? 'Высокий' : 'Обычный'}
                            </Tag>
                          ),
                        },
                        { title: 'Бригада / Исполнитель', dataIndex: 'assigned_to_name' },
                        {
                          title: 'Статус',
                          dataIndex: 'status',
                          width: 130,
                          render: (s) => (
                            <Tag color={s === 'completed' ? 'success' : s === 'in_progress' ? 'processing' : 'gold'}>
                              {s === 'new' ? 'Новая' : s === 'in_progress' ? 'В работе' : 'Выполнена'}
                            </Tag>
                          ),
                        },
                        {
                          title: 'Открыть / PDF',
                          width: 180,
                          render: (_, r: any) => (
                            <Space>
                              <Button
                                size="small"
                                type="primary"
                                onClick={() => {
                                  setActiveWo(r);
                                  setWoDrawer(true);
                                }}
                              >
                                Карточка
                              </Button>
                              <Button
                                size="small"
                                icon={<FilePdfOutlined />}
                                onClick={() =>
                                  downloadWithAuth(`/api/work-orders/${r.id}/pdf`).catch((e) =>
                                    message.error(e.message)
                                  )
                                }
                              />
                            </Space>
                          ),
                        },
                      ]}
                    />
                  </Card>
                ),
              },
            ]
            : []),
          ...(canViewIncReport
            ? [
              {
                key: 'incidents_rep',
                label: 'Отчёт по нештатным ситуациям',
                children: <IncidentsAnalyticsTab cabinets={cabinets} onOpenCabinetOnMap={onOpenCabinetOnMap} />,
              },
            ]
            : []),
        ]}
      />

      {/* WorkOrder Detail Drawer (Mobile Friendly for Brigades) */}
      <Drawer
        title={activeWo ? `Заявка #${activeWo.id} — ШУНО №${activeWo.shuno_number}` : 'Заявка'}
        open={woDrawer}
        onClose={() => setWoDrawer(false)}
        width={460}
      >
        {activeWo && (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Card size="small">
              <Typography.Title level={5} style={{ marginTop: 0 }}>
                {activeWo.title}
              </Typography.Title>
              <Typography.Paragraph>{activeWo.description || 'Без доп. описания'}</Typography.Paragraph>
              <div style={{ fontSize: 13, color: '#475569' }}>
                📍 <b>Адрес:</b> {activeWo.address}
                <br />👷 <b>Исполнитель:</b> {activeWo.assigned_to_name}
                <br />🕒 <b>Создана:</b> {activeWo.created_at}
              </div>

              {canExecWo && activeWo.status !== 'completed' && (
                <Space style={{ marginTop: 12 }} wrap>
                  {activeWo.status === 'new' && (
                    <Button type="primary" onClick={() => handleWoStatus(activeWo, 'in_progress')}>
                      Принять в работу
                    </Button>
                  )}
                  <Button
                    type="primary"
                    style={{ background: '#16a34a' }}
                    icon={<CheckOutlined />}
                    onClick={() => handleWoStatus(activeWo, 'completed', commentText || 'Работы выполнены')}
                  >
                    Завершить заявку
                  </Button>
                </Space>
              )}
            </Card>

            {canExecWo && (
              <Card size="small" title="Фотоотчёт и комментарии бригады">
                <Upload
                  action={`/api/work-orders/${activeWo.id}/photos`}
                  headers={{ Authorization: `Bearer ${getToken() || ''}` }}
                  showUploadList={false}
                  onChange={(info) => {
                    if (info.file.status === 'done') {
                      message.success('Фото загружено');
                      loadData();
                    } else if (info.file.status === 'error') {
                      message.error('Ошибка загрузки фото');
                    }
                  }}
                >
                  <Button icon={<UploadOutlined />} block style={{ marginBottom: 10 }}>
                    Прикрепить фото с места работ
                  </Button>
                </Upload>

                <Space.Compact style={{ width: '100%' }}>
                  <Input
                    value={commentText}
                    onChange={(e) => setCommentText(e.target.value)}
                    placeholder="Комментарий по выполненным работам..."
                    onPressEnter={handleAddComment}
                  />
                  <Button type="primary" onClick={handleAddComment}>
                    Отправить
                  </Button>
                </Space.Compact>
              </Card>
            )}

            {activeWo.photos?.length > 0 && (
              <Card size="small" title={`Фотографии (${activeWo.photos.length})`}>
                <Image.PreviewGroup>
                  <Space wrap>
                    {activeWo.photos.map((p: any) => (
                      <Image
                        key={p.id}
                        src={authMediaUrl(p.file_path)}
                        width={115}
                        height={90}
                        style={{ objectFit: 'cover', borderRadius: 6 }}
                      />
                    ))}
                  </Space>
                </Image.PreviewGroup>
              </Card>
            )}

            <Card size="small" title="История и комментарии">
              {activeWo.comments?.length ? (
                activeWo.comments.map((c: any) => (
                  <div key={c.id} style={{ borderBottom: '1px solid #f1f5f9', padding: '6px 0' }}>
                    <div style={{ fontSize: 12, color: '#64748b' }}>
                      <b>{c.author_name}</b> [{c.source}] — {c.created_at}
                    </div>
                    <div>{c.body}</div>
                  </div>
                ))
              ) : (
                <Typography.Text type="secondary">Комментариев пока нет</Typography.Text>
              )}
            </Card>
          </Space>
        )}
      </Drawer>

      <Modal
        title="Создание наряда-заявки на ремонт"
        open={createWoModal}
        onCancel={() => setCreateWoModal(false)}
        onOk={() => woForm.submit()}
        okText="Создать заявку"
      >
        <Form form={woForm} layout="vertical" onFinish={handleCreateWo}>
          <Form.Item name="cabinet_id" label="Шкаф ШУНО" rules={[{ required: true }]}>
            <Select
              showSearch
              optionFilterProp="label"
              options={cabinets.map((c) => ({ value: c.id, label: `ШУНО №${c.shuno_number} — ${c.address}` }))}
            />
          </Form.Item>
          <Form.Item name="title" label="Заголовок неисправности / задачи" rules={[{ required: true }]}>
            <Input placeholder="Замена автомата / проверка контактора" />
          </Form.Item>
          <Form.Item name="description" label="Описание">
            <Input.TextArea rows={3} />
          </Form.Item>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="priority" label="Приоритет">
                <Select
                  options={[
                    { value: 'normal', label: 'Обычный' },
                    { value: 'high', label: 'Высокий' },
                    { value: 'urgent', label: 'Аварийный' },
                  ]}
                />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="assigned_to_id" label="Назначить бригаду / электрика">
                <Select
                  allowClear
                  options={users
                    .filter((u) => u.is_active)
                    .map((u) => ({ value: u.id, label: `${u.full_name} (${u.role_name})` }))}
                />
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </Modal>
    </div>
  );
};
