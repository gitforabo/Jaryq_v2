import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Row,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  CalendarOutlined,
  FileExcelOutlined,
  FilePdfOutlined,
  PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { apiFetch, downloadWithAuth, hasPerm, UserInfo } from '../api';

interface Props {
  user: UserInfo;
}

export const GroupsSchedulesPage: React.FC<Props> = ({ user }) => {
  const [groups, setGroups] = useState<any[]>([]);
  const [schedules, setSchedules] = useState<any[]>([]);
  const [cabinets, setCabinets] = useState<any[]>([]);
  const [logs, setLogs] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);

  // MS SQL MCC Energy 6 schedule
  const [mssqlSched, setMssqlSched] = useState<any>(null);
  const [mssqlMonth, setMssqlMonth] = useState<number>(new Date().getMonth() + 1);
  const [mssqlLoading, setMssqlLoading] = useState(false);
  const [mssqlPage, setMssqlPage] = useState<number>(1);
  const [mssqlPageSize, setMssqlPageSize] = useState<number>(31);

  const [grpModal, setGrpModal] = useState(false);
  const [editingGrp, setEditingGrp] = useState<any>(null);
  const [grpForm] = Form.useForm();

  const [schModal, setSchModal] = useState(false);
  const [editingSch, setEditingSch] = useState<any>(null);
  const [schForm] = Form.useForm();

  const canGroup = hasPerm(user, 'control_group');
  const canSched = hasPerm(user, 'schedules_manage');

  const loadAll = async () => {
    setLoading(true);
    try {
      const [g, s, c, l] = await Promise.all([
        apiFetch('/api/groups'),
        apiFetch('/api/schedules'),
        apiFetch('/api/cabinets'),
        apiFetch('/api/control/logs?limit=150'),
      ]);
      setGroups(g);
      setSchedules(s);
      setCabinets(c);
      setLogs(l);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  };

  const loadMssqlSchedule = async (m: number = mssqlMonth) => {
    setMssqlLoading(true);
    try {
      const qs = m > 0 ? `?month=${m}` : '';
      const res = await apiFetch(`/api/schedules/mssql${qs}`);
      setMssqlSched(res);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setMssqlLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
    loadMssqlSchedule();
  }, []);

  const saveGroup = async (vals: any) => {
    try {
      if (editingGrp) {
        await apiFetch(`/api/groups/${editingGrp.id}`, { method: 'PUT', body: JSON.stringify(vals) });
      } else {
        await apiFetch('/api/groups', { method: 'POST', body: JSON.stringify(vals) });
      }
      message.success('Группа сохранена');
      setGrpModal(false);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const saveSchedule = async (vals: any) => {
    try {
      if (editingSch) {
        await apiFetch(`/api/schedules/${editingSch.id}`, { method: 'PUT', body: JSON.stringify(vals) });
      } else {
        await apiFetch('/api/schedules', { method: 'POST', body: JSON.stringify(vals) });
      }
      message.success('Расписание сохранено');
      setSchModal(false);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const triggerGroupCommand = async (grp: any, action: 'ON' | 'OFF', circuit: number) => {
    if (!grp.cabinet_ids?.length) {
      message.warning('В группе нет ШУНО');
      return;
    }
    try {
      const res = await apiFetch('/api/control/switch', {
        method: 'POST',
        body: JSON.stringify({
          cabinet_ids: grp.cabinet_ids,
          circuits: [circuit],
          action,
        }),
      });
      message.success(`Отправлено ${res.queued} команд (${action})`);
      setTimeout(loadAll, 1500);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  return (
    <div style={{ padding: 16 }}>
      <Tabs
        items={[
          {
            key: 'groups',
            label: 'Группы и районы ШУНО',
            children: (
              <Card
                title="Объединение ШУНО в группы для массового управления и расписаний"
                extra={
                  canGroup && (
                    <Button
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={() => {
                        setEditingGrp(null);
                        grpForm.resetFields();
                        grpForm.setFieldsValue({ color: '#0ea5e9', cabinet_ids: [] });
                        setGrpModal(true);
                      }}
                    >
                      Создать группу
                    </Button>
                  )
                }
              >
                <Table
                  rowKey="id"
                  loading={loading}
                  dataSource={groups}
                  scroll={{ x: 'max-content' }}
                  columns={[
                    {
                      title: 'Название группы',
                      dataIndex: 'name',
                      render: (v, r: any) => <Tag color={r.color}>{v}</Tag>,
                    },
                    { title: 'Описание', dataIndex: 'description' },
                    {
                      title: 'Шкафов ШУНО',
                      render: (_, r: any) => <b>{r.cabinet_ids?.length || 0} шт.</b>,
                    },
                    {
                      title: 'Оперативное переключение (по активной цепи паспорта)',
                      render: (_, r: any) =>
                        canGroup ? (
                          <Space>
                            <Popconfirm
                              title={`Включить все ${r.cabinet_ids.length} ШУНО группы «${r.name}» по их рабочей цепи?`}
                              onConfirm={() => triggerGroupCommand(r, 'ON', 0)}
                            >
                              <Button size="small" type="primary" style={{ background: '#16a34a' }}>
                                ВКЛ все
                              </Button>
                            </Popconfirm>
                            <Popconfirm
                              title={`Отключить все ${r.cabinet_ids.length} ШУНО группы «${r.name}» по их рабочей цепи?`}
                              onConfirm={() => triggerGroupCommand(r, 'OFF', 0)}
                            >
                              <Button size="small" danger>
                                ВЫКЛ все
                              </Button>
                            </Popconfirm>
                          </Space>
                        ) : (
                          '—'
                        ),
                    },
                    {
                      title: 'Действия',
                      render: (_, r: any) =>
                        canGroup && (
                          <Space>
                            <Button
                              size="small"
                              onClick={() => {
                                setEditingGrp(r);
                                grpForm.setFieldsValue(r);
                                setGrpModal(true);
                              }}
                            >
                              Изменить
                            </Button>
                            <Popconfirm
                              title="Удалить группу?"
                              onConfirm={async () => {
                                await apiFetch(`/api/groups/${r.id}`, { method: 'DELETE' });
                                loadAll();
                              }}
                            >
                              <Button size="small" danger>
                                Удалить
                              </Button>
                            </Popconfirm>
                          </Space>
                        ),
                    },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'mssql_schedule',
            label: (
              <Space size={6}>
                <CalendarOutlined />
                <span>Текущее расписание</span>
              </Space>
            ),
            children: (
              <Card
                title={
                  mssqlSched
                    ? `${mssqlSched.caption} (всего дней: ${mssqlSched.total_in_mssql})`
                    : 'Текущее городское расписание'
                }
                extra={
                  <Space wrap>
                    <Select
                      style={{ width: 170 }}
                      value={mssqlMonth}
                      onChange={(m) => {
                        setMssqlMonth(m);
                        setMssqlPage(1);
                        loadMssqlSchedule(m);
                      }}
                      options={[
                        { value: 0, label: 'Весь год (365 дней)' },
                        { value: 1, label: 'Январь' },
                        { value: 2, label: 'Февраль' },
                        { value: 3, label: 'Март' },
                        { value: 4, label: 'Апрель' },
                        { value: 5, label: 'Май' },
                        { value: 6, label: 'Июнь' },
                        { value: 7, label: 'Июль' },
                        { value: 8, label: 'Август' },
                        { value: 9, label: 'Сентябрь' },
                        { value: 10, label: 'Октябрь' },
                        { value: 11, label: 'Ноябрь' },
                        { value: 12, label: 'Декабрь' },
                      ]}
                    />
                    <Button
                      icon={<FileExcelOutlined />}
                      onClick={() =>
                        downloadWithAuth(
                          `/api/schedules/mssql?export=xlsx${mssqlMonth > 0 ? `&month=${mssqlMonth}` : ''}`
                        ).catch((e) => message.error(e.message))
                      }
                    >
                      Excel
                    </Button>
                    <Button
                      icon={<FilePdfOutlined />}
                      onClick={() =>
                        downloadWithAuth(
                          `/api/schedules/mssql?export=pdf${mssqlMonth > 0 ? `&month=${mssqlMonth}` : ''}`
                        ).catch((e) => message.error(e.message))
                      }
                    >
                      PDF
                    </Button>
                    <Button icon={<ReloadOutlined />} onClick={() => loadMssqlSchedule(mssqlMonth)}>
                      Обновить
                    </Button>
                  </Space>
                }
              >
                {mssqlSched?.today && (
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 14 }}
                    message={
                      <span>
                        Сегодня ({mssqlSched.today.date}, {mssqlSched.today.weekday}):{' '}
                        <Tag color="green" style={{ marginLeft: 4 }}>ВКЛ {mssqlSched.today.on_time}</Tag>
                        <Tag color="default">ОТКЛ {mssqlSched.today.off_time}</Tag>
                        <Typography.Text type="secondary" style={{ marginLeft: 6 }}>
                          Горение: {mssqlSched.today.burn_duration} · Выкл днём: {mssqlSched.today.off_duration}
                        </Typography.Text>
                      </span>
                    }
                  />
                )}
                <Table
                  rowKey="id"
                  size="small"
                  loading={mssqlLoading}
                  dataSource={mssqlSched?.items || []}
                  scroll={{ x: 'max-content' }}
                  pagination={{
                    current: mssqlPage,
                    pageSize: mssqlPageSize,
                    showSizeChanger: true,
                    pageSizeOptions: ['31', '60', '100', '366'],
                    onChange: (page, size) => {
                      setMssqlPage(page);
                      setMssqlPageSize(size);
                    },
                  }}
                  rowClassName={(r: any) => (r.is_today ? 'ant-table-row-selected' : '')}
                  columns={[
                    {
                      title: 'Дата',
                      dataIndex: 'date',
                      width: 140,
                      render: (v: string, r: any) => (
                        <Space size={6}>
                          <b>{v}</b>
                          <Typography.Text type="secondary">({r.weekday})</Typography.Text>
                          {r.is_today && <Tag color="blue" style={{ marginInlineEnd: 0 }}>Сегодня</Tag>}
                        </Space>
                      ),
                    },
                    {
                      title: 'Утреннее ОТКЛ',
                      dataIndex: 'off_time',
                      width: 140,
                      render: (v: string) => <Tag color="default">{v}</Tag>,
                    },
                    {
                      title: 'Вечернее ВКЛ',
                      dataIndex: 'on_time',
                      width: 140,
                      render: (v: string) => <Tag color="green">{v}</Tag>,
                    },
                    {
                      title: 'Днём выключено',
                      dataIndex: 'off_duration',
                      width: 160,
                    },
                    {
                      title: 'Время горения (ночь)',
                      dataIndex: 'burn_duration',
                      width: 170,
                      render: (v: string) => <b>{v}</b>,
                    },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'schedules',
            label: 'Индивидуальные и сумеречные расписания',
            children: (
              <Card
                title="Пользовательские расписания (для выбранных ШУНО и групп)"
                extra={
                  canSched && (
                    <Button
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={() => {
                        setEditingSch(null);
                        schForm.resetFields();
                        schForm.setFieldsValue({
                          mode: 'twilight',
                          on_time_str: '18:30',
                          off_time_str: '07:30',
                          on_offset_min: 0,
                          off_offset_min: 0,
                          circuit_mask: 0,
                          is_active: true,
                        });
                        setSchModal(true);
                      }}
                    >
                      Новое расписание
                    </Button>
                  )
                }
              >
                <Table
                  rowKey="id"
                  loading={loading}
                  dataSource={schedules}
                  scroll={{ x: 'max-content' }}
                  columns={[
                    { title: 'Наименование', dataIndex: 'name' },
                    {
                      title: 'Режим',
                      dataIndex: 'mode',
                      render: (m) =>
                        m === 'twilight' ? (
                          <Tag color="purple">Гражданские сумерки</Tag>
                        ) : (
                          <Tag color="blue">Фиксированное время</Tag>
                        ),
                    },
                    {
                      title: 'Время ВКЛ / ОТКЛ',
                      render: (_, r: any) =>
                        r.mode === 'twilight'
                          ? `Сумерки ${r.today_twilight_on} (${r.on_offset_min >= 0 ? '+' : ''}${r.on_offset_min} мин) / Рассвет ${r.today_twilight_off} (${r.off_offset_min >= 0 ? '+' : ''}${r.off_offset_min} мин)`
                          : `ВКЛ ${r.on_time_str} / ОТКЛ ${r.off_time_str}`,
                    },
                    {
                      title: 'Цепи',
                      dataIndex: 'circuit_mask',
                      render: (c) =>
                        c === 0
                          ? 'По паспорту ШУНО'
                          : c === 3
                            ? 'Цепи 1 и 2'
                            : `Цепь ${c}`,
                    },
                    {
                      title: 'Активно',
                      dataIndex: 'is_active',
                      render: (a) => (a ? <Tag color="success">Да</Tag> : <Tag>Нет</Tag>),
                    },
                    {
                      title: 'Действия',
                      render: (_, r: any) =>
                        canSched && (
                          <Space>
                            <Button
                              size="small"
                              onClick={() => {
                                setEditingSch(r);
                                schForm.setFieldsValue(r);
                                setSchModal(true);
                              }}
                            >
                              Изменить
                            </Button>
                            <Popconfirm
                              title="Удалить расписание?"
                              onConfirm={async () => {
                                await apiFetch(`/api/schedules/${r.id}`, { method: 'DELETE' });
                                loadAll();
                              }}
                            >
                              <Button size="small" danger>
                                Удалить
                              </Button>
                            </Popconfirm>
                          </Space>
                        ),
                    },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'cmd_logs',
            label: 'Журнал команд телеуправления',
            children: (
              <Card
                title="История выполнения команд и обратной связи"
                extra={<Button icon={<ReloadOutlined />} onClick={loadAll}>Обновить</Button>}
              >
                <Table
                  rowKey="id"
                  size="small"
                  loading={loading}
                  dataSource={logs}
                  scroll={{ x: 'max-content' }}
                  columns={[
                    { title: 'Время', dataIndex: 'created_at', width: 165 },
                    {
                      title: 'ШУНО',
                      render: (_, r: any) => `№${r.shuno_number} (${r.address})`,
                    },
                    { title: 'Цепь', dataIndex: 'circuit', width: 70 },
                    {
                      title: 'Команда',
                      dataIndex: 'action',
                      width: 95,
                      render: (a) => <Tag color={a === 'ON' ? 'success' : 'error'}>{a === 'ON' ? 'ВКЛ' : 'ВЫКЛ'}</Tag>,
                    },
                    { title: 'Оператор / Источник', dataIndex: 'user_name' },
                    {
                      title: 'Статус отправки',
                      dataIndex: 'soap_status',
                      render: (s) => {
                        const label =
                          s === 'sent'
                            ? 'Отправлено'
                            : s === 'failed'
                              ? 'Ошибка'
                              : s === 'queued'
                                ? 'В очереди'
                                : s;
                        return (
                          <Tag color={s === 'sent' ? 'processing' : s === 'failed' ? 'error' : 'default'}>
                            {label}
                          </Tag>
                        );
                      },
                    },
                    {
                      title: 'Обратная связь',
                      render: (_, r: any) => (
                        <Space size={4}>
                          <Tag color={r.relay_confirmed ? 'success' : 'default'}>
                            Реле: {r.relay_confirmed ? 'ОК' : 'ожид.'}
                          </Tag>
                          <Tag color={r.current_confirmed ? 'green' : 'default'}>
                            Ток: {r.current_confirmed ? 'ОК' : 'ожид.'}
                          </Tag>
                        </Space>
                      ),
                    },
                  ]}
                />
              </Card>
            ),
          },
        ]}
      />

      <Modal
        title={editingGrp ? 'Редактирование группы' : 'Новая группа ШУНО'}
        open={grpModal}
        onCancel={() => setGrpModal(false)}
        onOk={() => grpForm.submit()}
        width={640}
      >
        <Form form={grpForm} layout="vertical" onFinish={saveGroup}>
          <Row gutter={12}>
            <Col span={16}>
              <Form.Item name="name" label="Название группы / района" rules={[{ required: true }]}>
                <Input placeholder="Например: Центр / пр. Назарбаева" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="color" label="Цвет метки">
                <Select
                  options={[
                    { value: '#0ea5e9', label: 'Голубой' },
                    { value: '#16a34a', label: 'Зелёный' },
                    { value: '#f59e0b', label: 'Оранжевый' },
                    { value: '#9333ea', label: 'Фиолетовый' },
                  ]}
                />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="description" label="Описание">
            <Input />
          </Form.Item>
          <Form.Item name="schedule_id" label="Групповое расписание (необязательно)">
            <Select allowClear options={schedules.map((s) => ({ value: s.id, label: s.name }))} />
          </Form.Item>
          <Form.Item name="cabinet_ids" label="Выберите шкафы ШУНО">
            <Select
              mode="multiple"
              optionFilterProp="label"
              style={{ width: '100%' }}
              maxTagCount={8}
              options={cabinets.map((c) => ({
                value: c.id,
                label: `№${c.shuno_number} — ${c.object_name ? c.object_name + ', ' : ''}${c.address}`,
              }))}
            />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={editingSch ? 'Редактирование расписания' : 'Новое расписание'}
        open={schModal}
        onCancel={() => setSchModal(false)}
        onOk={() => schForm.submit()}
      >
        <Form form={schForm} layout="vertical" onFinish={saveSchedule}>
          <Form.Item name="name" label="Название" rules={[{ required: true }]}>
            <Input placeholder="Парковое освещение" />
          </Form.Item>
          <Form.Item name="mode" label="Тип расчёта времени">
            <Select
              options={[
                { value: 'twilight', label: 'Астрономические гражданские сумерки г. Уральск' },
                { value: 'fixed', label: 'Фиксированное время (ЧЧ:ММ)' },
              ]}
            />
          </Form.Item>
          <Form.Item noStyle shouldUpdate={(p, c) => p.mode !== c.mode}>
            {({ getFieldValue }) =>
              getFieldValue('mode') === 'twilight' ? (
                <Row gutter={12}>
                  <Col span={12}>
                    <Form.Item name="on_offset_min" label="Поправка ВКЛ (мин)">
                      <InputNumber style={{ width: '100%' }} min={-120} max={120} />
                    </Form.Item>
                  </Col>
                  <Col span={12}>
                    <Form.Item name="off_offset_min" label="Поправка ОТКЛ (мин)">
                      <InputNumber style={{ width: '100%' }} min={-120} max={120} />
                    </Form.Item>
                  </Col>
                </Row>
              ) : (
                <Row gutter={12}>
                  <Col span={12}>
                    <Form.Item name="on_time_str" label="Время ВКЛ (ЧЧ:ММ)">
                      <Input placeholder="19:00" />
                    </Form.Item>
                  </Col>
                  <Col span={12}>
                    <Form.Item name="off_time_str" label="Время ОТКЛ (ЧЧ:ММ)">
                      <Input placeholder="07:00" />
                    </Form.Item>
                  </Col>
                </Row>
              )
            }
          </Form.Item>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="circuit_mask" label="Управляемые цепи">
                <Select
                  options={[
                    { value: 0, label: 'Рабочая цепь (из паспорта каждого ШУНО)' },
                    { value: 1, label: 'Только Цепь 1' },
                    { value: 2, label: 'Только Цепь 2' },
                    { value: 3, label: 'Обе цепи (1 и 2)' },
                  ]}
                />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="is_active" label="Активно" valuePropName="checked">
                <Switch />
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </Modal>
    </div>
  );
};
