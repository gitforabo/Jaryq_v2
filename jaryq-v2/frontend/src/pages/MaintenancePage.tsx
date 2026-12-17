import React, { useEffect, useMemo, useState } from 'react';
import dayjs from 'dayjs';
import {
  Button,
  Card,
  Col,
  DatePicker,
  Form,
  Input,
  Modal,
  Popconfirm,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  AppstoreAddOutlined,
  BarChartOutlined,
  DeleteOutlined,
  EditOutlined,
  FileExcelOutlined,
  FilePdfOutlined,
  FileTextOutlined,
  MobileOutlined,
  PlusOutlined,
  ReloadOutlined,
  ToolOutlined,
} from '@ant-design/icons';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiFetch, downloadWithAuth, hasPerm, UserInfo } from '../api';

const { RangePicker } = DatePicker;

interface Props {
  user: UserInfo;
  onOpenCabinetOnMap?: (cabinetId: number) => void;
}

interface PartOption {
  code: string;
  label: string;
  is_default: boolean;
}

export const MaintenancePage: React.FC<Props> = ({ user, onOpenCabinetOnMap }) => {
  const [cabinets, setCabinets] = useState<any[]>([]);
  const [partsCatalog, setPartsCatalog] = useState<PartOption[]>([]);
  const [rows, setRows] = useState<any[]>([]);
  const [analytics, setAnalytics] = useState<any>(null);
  const [loading, setLoading] = useState<boolean>(false);

  // Filters
  const [dates, setDates] = useState<[dayjs.Dayjs, dayjs.Dayjs] | null>(null);
  const [cabFilter, setCabFilter] = useState<number | undefined>(undefined);
  const [selectedParts, setSelectedParts] = useState<string[]>([]);
  const [search, setSearch] = useState<string>('');

  // Create / Edit record modal
  const [recordModalOpen, setRecordModalOpen] = useState<boolean>(false);
  const [editingRecord, setEditingRecord] = useState<any>(null);
  const [recordSaving, setRecordSaving] = useState<boolean>(false);
  const [recordForm] = Form.useForm();

  // Parts catalog modal
  const [partsModalOpen, setPartsModalOpen] = useState<boolean>(false);
  const [newPartLabel, setNewPartLabel] = useState<string>('');
  const [addingPart, setAddingPart] = useState<boolean>(false);

  // Notes tab & modal
  const [notesSearch, setNotesSearch] = useState<string>('');
  const [onlyWithNotes, setOnlyWithNotes] = useState<boolean>(true);
  const [noteModalOpen, setNoteModalOpen] = useState<boolean>(false);
  const [noteSaving, setNoteSaving] = useState<boolean>(false);
  const [noteForm] = Form.useForm();

  const canEditMaint = hasPerm(user, 'maintenance_edit');
  const canDeleteMaint = hasPerm(user, 'maintenance_delete');
  const canEditSimPhone = hasPerm(user, 'cabinets_edit');

  // SIM cards tab
  const [simRows, setSimRows] = useState<any[]>([]);
  const [simStats, setSimStats] = useState<any>({ total: 0, beeline: 0, kcell: 0, empty: 0, with_phone: 0 });
  const [simLoading, setSimLoading] = useState<boolean>(false);
  const [simSearch, setSimSearch] = useState<string>('');
  const [simOperator, setSimOperator] = useState<string>('');
  const [simPhoneModalOpen, setSimPhoneModalOpen] = useState<boolean>(false);
  const [editingSimRow, setEditingSimRow] = useState<any>(null);
  const [simPhoneVal, setSimPhoneVal] = useState<string>('');
  const [simPhoneSaving, setSimPhoneSaving] = useState<boolean>(false);

  const buildSimQuery = (extra?: Record<string, string>) => {
    const p = new URLSearchParams();
    if (simSearch.trim()) p.set('q', simSearch.trim());
    if (simOperator) p.set('operator', simOperator);
    if (extra) {
      Object.entries(extra).forEach(([k, v]) => p.set(k, v));
    }
    return p.toString();
  };

  const loadSims = async (qOverride?: string, opOverride?: string) => {
    setSimLoading(true);
    try {
      const p = new URLSearchParams();
      const qVal = (qOverride !== undefined ? qOverride : simSearch).trim();
      const opVal = opOverride !== undefined ? opOverride : simOperator;
      if (qVal) p.set('q', qVal);
      if (opVal) p.set('operator', opVal);
      const res = await apiFetch(`/api/maintenance/sims${p.toString() ? `?${p.toString()}` : ''}`);
      setSimRows(res.rows || []);
      if (res.stats) setSimStats(res.stats);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSimLoading(false);
    }
  };

  const handleSaveSimPhone = async () => {
    if (!editingSimRow) return;
    setSimPhoneSaving(true);
    try {
      await apiFetch(`/api/maintenance/sims/${editingSimRow.cabinet_id}/phone`, {
        method: 'PUT',
        body: JSON.stringify({ sim_phone: simPhoneVal.trim() }),
      });
      message.success(`Номер телефона для ШУНО №${editingSimRow.shuno_number} сохранён`);
      setSimPhoneModalOpen(false);
      loadSims();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSimPhoneSaving(false);
    }
  };

  const buildQueryParams = (extra?: Record<string, string>) => {
    const p = new URLSearchParams();
    if (dates && dates[0] && dates[1]) {
      p.set('dt_from', dates[0].format('YYYY-MM-DD'));
      p.set('dt_to', dates[1].format('YYYY-MM-DD'));
    }
    if (cabFilter) p.set('cabinet_id', String(cabFilter));
    if (selectedParts.length > 0) p.set('parts', selectedParts.join(','));
    if (search.trim()) p.set('search', search.trim());
    if (extra) {
      Object.entries(extra).forEach(([k, v]) => p.set(k, v));
    }
    return p.toString();
  };

  const loadAll = async () => {
    setLoading(true);
    try {
      const qList = buildQueryParams();
      const pAn = new URLSearchParams();
      if (dates && dates[0] && dates[1]) {
        pAn.set('dt_from', dates[0].format('YYYY-MM-DD'));
        pAn.set('dt_to', dates[1].format('YYYY-MM-DD'));
      }
      if (cabFilter) pAn.set('cabinet_id', String(cabFilter));

      const [listRes, anRes] = await Promise.all([
        apiFetch(`/api/maintenance${qList ? `?${qList}` : ''}`),
        apiFetch(`/api/maintenance/analytics${pAn.toString() ? `?${pAn.toString()}` : ''}`),
      ]);
      setRows(listRes.rows || []);
      if (Array.isArray(listRes.parts_catalog)) {
        setPartsCatalog(listRes.parts_catalog);
      }
      setAnalytics(anRes);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  };

  const loadCabinets = async () => {
    try {
      const data = await apiFetch('/api/cabinets');
      if (Array.isArray(data)) setCabinets(data);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadCabinets();
    loadSims('', '');
  }, []);

  useEffect(() => {
    loadAll();
  }, [dates, cabFilter, selectedParts]);

  const togglePartChip = (code: string) => {
    setSelectedParts((prev) =>
      prev.includes(code) ? prev.filter((x) => x !== code) : [...prev, code]
    );
  };

  const openCreateModal = () => {
    setEditingRecord(null);
    recordForm.resetFields();
    recordForm.setFieldsValue({
      cabinet_id: cabFilter || undefined,
      parts: [],
      performed_at: dayjs(),
      comment: '',
    });
    setRecordModalOpen(true);
  };

  const openEditModal = (rec: any) => {
    setEditingRecord(rec);
    recordForm.resetFields();
    recordForm.setFieldsValue({
      cabinet_id: rec.cabinet_id,
      parts: rec.parts || [],
      performed_at: rec.performed_at_iso ? dayjs(rec.performed_at_iso) : dayjs(),
      comment: rec.comment || '',
    });
    setRecordModalOpen(true);
  };

  const handleSaveRecord = async (vals: any) => {
    setRecordSaving(true);
    try {
      const body = {
        cabinet_id: vals.cabinet_id,
        parts: vals.parts || [],
        comment: vals.comment || '',
        performed_at: vals.performed_at ? vals.performed_at.format('YYYY-MM-DD HH:mm:ss') : undefined,
      };
      if (editingRecord) {
        await apiFetch(`/api/cabinets/${editingRecord.cabinet_id}/maintenance/${editingRecord.id}`, {
          method: 'PUT',
          body: JSON.stringify(body),
        });
        message.success('Запись обслуживания обновлена');
      } else {
        await apiFetch(`/api/cabinets/${vals.cabinet_id}/maintenance`, {
          method: 'POST',
          body: JSON.stringify(body),
        });
        message.success('Запись добавлена в историю обслуживания');
      }
      setRecordModalOpen(false);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setRecordSaving(false);
    }
  };

  const handleDeleteRecord = async (rec: any) => {
    try {
      await apiFetch(`/api/cabinets/${rec.cabinet_id}/maintenance/${rec.id}`, {
        method: 'DELETE',
      });
      message.success('Запись удалена');
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleAddPartOption = async () => {
    const lbl = newPartLabel.trim();
    if (lbl.length < 2) {
      message.warning('Введите название детали (минимум 2 символа)');
      return;
    }
    setAddingPart(true);
    try {
      const res = await apiFetch('/api/maintenance/parts', {
        method: 'POST',
        body: JSON.stringify({ label: lbl }),
      });
      if (Array.isArray(res.parts)) {
        setPartsCatalog(res.parts);
      }
      if (recordModalOpen && res.item?.code) {
        const cur: string[] = recordForm.getFieldValue('parts') || [];
        if (!cur.includes(res.item.code)) {
          recordForm.setFieldValue('parts', [...cur, res.item.code]);
        }
      }
      setNewPartLabel('');
      message.success(`Позиция «${lbl}» добавлена в справочник`);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setAddingPart(false);
    }
  };

  const handleDeletePartOption = async (code: string) => {
    try {
      await apiFetch(`/api/maintenance/parts/${code}`, { method: 'DELETE' });
      message.success('Позиция удалена из справочника');
      setSelectedParts((prev) => prev.filter((x) => x !== code));
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const partCountMap = useMemo(() => {
    const map: Record<string, number> = {};
    (analytics?.by_part || []).forEach((it: any) => {
      map[it.code] = it.count || 0;
    });
    return map;
  }, [analytics]);

  const openNoteModal = (cab?: any) => {
    noteForm.resetFields();
    noteForm.setFieldsValue({
      cabinet_id: cab?.id ?? undefined,
      notes: cab?.notes || '',
    });
    setNoteModalOpen(true);
  };

  const handleSaveNote = async (vals: any) => {
    if (!vals.cabinet_id) return;
    setNoteSaving(true);
    try {
      const res = await apiFetch(`/api/cabinets/${vals.cabinet_id}/notes`, {
        method: 'PUT',
        body: JSON.stringify({ notes: vals.notes || '' }),
      });
      setCabinets((prev) =>
        prev.map((c) => (c.id === vals.cabinet_id ? { ...c, notes: res.notes || '' } : c))
      );
      message.success('Заметка сохранена');
      setNoteModalOpen(false);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setNoteSaving(false);
    }
  };

  const handleClearNote = async (cabId: number) => {
    try {
      await apiFetch(`/api/cabinets/${cabId}/notes`, {
        method: 'PUT',
        body: JSON.stringify({ notes: '' }),
      });
      setCabinets((prev) => prev.map((c) => (c.id === cabId ? { ...c, notes: '' } : c)));
      message.success('Заметка очищена');
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const notesCount = useMemo(
    () => cabinets.filter((c) => (c.notes || '').trim().length > 0).length,
    [cabinets]
  );

  const filteredNoteCabinets = useMemo(() => {
    const q = notesSearch.trim().toLowerCase();
    return cabinets.filter((c) => {
      const noteText = (c.notes || '').trim();
      if (onlyWithNotes && !noteText) return false;
      if (!q) return true;
      const hay = `${c.shuno_number ?? ''} ${c.object_name ?? ''} ${c.address ?? ''} ${noteText}`.toLowerCase();
      return hay.includes(q);
    });
  }, [cabinets, notesSearch, onlyWithNotes]);

  const topPart = useMemo(() => {
    const list = analytics?.by_part || [];
    if (!list.length || !list[0].count) return '—';
    return `${list[0].label} (${list[0].count})`;
  }, [analytics]);

  const cabinetSelectOptions = useMemo(
    () =>
      cabinets.map((c) => ({
        value: c.id,
        label: `ШУНО №${c.shuno_number}${c.object_name ? ` (${c.object_name})` : ''} — ${c.address}`,
      })),
    [cabinets]
  );

  return (
    <div style={{ padding: 16 }}>
      <Tabs
        defaultActiveKey="journal"
        items={[
          {
            key: 'journal',
            label: (
              <Space size={6}>
                <ToolOutlined />
                <span>Журнал обслуживания ({rows.length})</span>
              </Space>
            ),
            children: (
              <Card
                title={
                  <Space wrap size={8}>
                    <RangePicker
                      value={dates}
                      onChange={(v) => setDates(v && v[0] && v[1] ? [v[0], v[1]] : null)}
                      format="DD.MM.YYYY"
                      placeholder={['Дата с', 'Дата по']}
                      allowClear
                    />
                    <Select
                      allowClear
                      showSearch
                      optionFilterProp="label"
                      style={{ width: 250 }}
                      placeholder="Фильтр по ШУНО"
                      value={cabFilter}
                      onChange={(v) => setCabFilter(v ?? undefined)}
                      options={cabinetSelectOptions}
                    />
                    <Input.Search
                      allowClear
                      style={{ width: 230 }}
                      placeholder="Поиск: адрес, коммент, автор..."
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      onSearch={() => loadAll()}
                    />
                  </Space>
                }
                extra={
                  <Space wrap>
                    {canEditMaint && (
                      <Button type="primary" icon={<PlusOutlined />} onClick={openCreateModal}>
                        Добавить запись
                      </Button>
                    )}
                    {(canEditMaint || canDeleteMaint) && (
                      <Button icon={<AppstoreAddOutlined />} onClick={() => setPartsModalOpen(true)}>
                        Детали ({partsCatalog.length})
                      </Button>
                    )}
                    <Button
                      icon={<FileExcelOutlined />}
                      onClick={() =>
                        downloadWithAuth(`/api/maintenance?${buildQueryParams({ export: 'xlsx' })}`).catch((e) =>
                          message.error(e.message)
                        )
                      }
                    >
                      Excel
                    </Button>
                    <Button
                      icon={<FilePdfOutlined />}
                      onClick={() =>
                        downloadWithAuth(`/api/maintenance?${buildQueryParams({ export: 'pdf' })}`).catch((e) =>
                          message.error(e.message)
                        )
                      }
                    >
                      PDF
                    </Button>
                    <Button icon={<ReloadOutlined />} onClick={loadAll} />
                  </Space>
                }
              >
                {/* Быстрые кликабельные плашки по видам заменённых деталей */}
                <div style={{ marginBottom: 12, display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
                  <Tag
                    style={{
                      cursor: 'pointer',
                      padding: '3px 10px',
                      marginInlineEnd: 0,
                      fontWeight: selectedParts.length === 0 ? 600 : 400,
                    }}
                    color={selectedParts.length === 0 ? 'blue' : 'default'}
                    onClick={() => setSelectedParts([])}
                  >
                    Все детали ({analytics?.total_records ?? rows.length})
                  </Tag>
                  {partsCatalog.map((pt) => {
                    const active = selectedParts.includes(pt.code);
                    const cnt = partCountMap[pt.code] || 0;
                    return (
                      <Tag
                        key={pt.code}
                        style={{
                          cursor: 'pointer',
                          padding: '3px 10px',
                          marginInlineEnd: 0,
                          borderStyle: active ? 'solid' : 'dashed',
                          fontWeight: active ? 600 : 400,
                        }}
                        color={active ? 'geekblue' : 'default'}
                        onClick={() => togglePartChip(pt.code)}
                      >
                        {pt.label}: <b>{cnt}</b>
                      </Tag>
                    );
                  })}
                </div>

                <Table
                  rowKey="id"
                  size="small"
                  loading={loading}
                  dataSource={rows}
                  scroll={{ x: 900 }}
                  pagination={{ defaultPageSize: 25, showSizeChanger: true }}
                  columns={[
                    { title: 'Дата замены', dataIndex: 'performed_at', width: 140 },
                    {
                      title: 'ШУНО',
                      width: 150,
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
                              №{r.shuno_number}
                            </Button>
                          ) : (
                            <b>№{r.shuno_number}</b>
                          )}
                          {r.object_name && (
                            <Tag color="blue" style={{ marginLeft: 6, marginInlineEnd: 0 }}>
                              {r.object_name}
                            </Tag>
                          )}
                        </div>
                      ),
                    },
                    { title: 'Адрес', dataIndex: 'address', width: 210 },
                    {
                      title: 'Заменённые детали',
                      render: (_, r: any) => (
                        <Space size={4} wrap>
                          {(r.part_labels || []).map((lbl: string, idx: number) => (
                            <Tag key={idx} color="geekblue" style={{ marginInlineEnd: 0 }}>
                              {lbl}
                            </Tag>
                          ))}
                        </Space>
                      ),
                    },
                    { title: 'Комментарий', dataIndex: 'comment' },
                    { title: 'Исполнитель', dataIndex: 'author_name', width: 150 },
                    ...(canEditMaint || canDeleteMaint
                      ? [
                          {
                            title: 'Действия',
                            width: 110,
                            render: (_: any, r: any) => (
                              <Space size={4}>
                                {canEditMaint && (
                                  <Button
                                    size="small"
                                    icon={<EditOutlined />}
                                    onClick={() => openEditModal(r)}
                                  />
                                )}
                                {canDeleteMaint && (
                                  <Popconfirm
                                    title="Удалить эту запись?"
                                    okText="Удалить"
                                    okButtonProps={{ danger: true }}
                                    cancelText="Отмена"
                                    onConfirm={() => handleDeleteRecord(r)}
                                  >
                                    <Button size="small" danger icon={<DeleteOutlined />} />
                                  </Popconfirm>
                                )}
                              </Space>
                            ),
                          },
                        ]
                      : []),
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'analytics',
            label: (
              <Space size={6}>
                <BarChartOutlined />
                <span>Аналитика по заменам</span>
              </Space>
            ),
            children: (
              <Space direction="vertical" size={14} style={{ width: '100%' }}>
                <Card size="small">
                  <Space wrap size={10}>
                    <RangePicker
                      value={dates}
                      onChange={(v) => setDates(v && v[0] && v[1] ? [v[0], v[1]] : null)}
                      format="DD.MM.YYYY"
                      placeholder={['Период с', 'Период по']}
                      allowClear
                    />
                    <Select
                      allowClear
                      showSearch
                      optionFilterProp="label"
                      style={{ width: 260 }}
                      placeholder="Все ШУНО (или выберите один)"
                      value={cabFilter}
                      onChange={(v) => setCabFilter(v ?? undefined)}
                      options={cabinetSelectOptions}
                    />
                    <Button icon={<ReloadOutlined />} onClick={loadAll}>
                      Обновить
                    </Button>
                  </Space>
                </Card>

                <Row gutter={[12, 12]}>
                  <Col xs={12} md={6}>
                    <Card size="small">
                      <Statistic title="Всего записей / выездов" value={analytics?.total_records ?? 0} />
                    </Card>
                  </Col>
                  <Col xs={12} md={6}>
                    <Card size="small">
                      <Statistic
                        title="Всего заменено деталей"
                        value={analytics?.total_parts_replaced ?? 0}
                        valueStyle={{ color: '#0284c7' }}
                      />
                    </Card>
                  </Col>
                  <Col xs={12} md={6}>
                    <Card size="small">
                      <Statistic title="Обслужено ШУНО" value={analytics?.unique_cabinets ?? 0} />
                    </Card>
                  </Col>
                  <Col xs={12} md={6}>
                    <Card size="small">
                      <Statistic
                        title="Самая частая замена"
                        value={topPart}
                        valueStyle={{ fontSize: 18, color: '#dc2626' }}
                      />
                    </Card>
                  </Col>
                </Row>

                <Row gutter={[12, 12]}>
                  <Col xs={24} lg={14}>
                    <Card size="small" title="Количество замен по видам деталей">
                      {(analytics?.by_part || []).some((x: any) => x.count > 0) ? (
                        <div style={{ width: '100%', height: 300 }}>
                          <ResponsiveContainer>
                            <BarChart
                              data={(analytics?.by_part || []).filter((x: any) => x.count > 0)}
                              margin={{ top: 10, right: 16, left: 0, bottom: 45 }}
                            >
                              <CartesianGrid strokeDasharray="3 3" />
                              <XAxis dataKey="label" angle={-22} textAnchor="end" interval={0} fontSize={11} />
                              <YAxis allowDecimals={false} />
                              <Tooltip />
                              <Bar dataKey="count" name="Замен (шт.)" fill="#0284c7" radius={[4, 4, 0, 0]} />
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      ) : (
                        <Typography.Text type="secondary">Нет данных за выбранный период</Typography.Text>
                      )}
                    </Card>
                  </Col>

                  <Col xs={24} lg={10}>
                    <Card size="small" title="Динамика замен по месяцам">
                      {(analytics?.by_month || []).length > 0 ? (
                        <div style={{ width: '100%', height: 300 }}>
                          <ResponsiveContainer>
                            <BarChart data={analytics.by_month} margin={{ top: 10, right: 16, left: 0, bottom: 15 }}>
                              <CartesianGrid strokeDasharray="3 3" />
                              <XAxis dataKey="label" fontSize={12} />
                              <YAxis allowDecimals={false} />
                              <Tooltip />
                              <Bar dataKey="parts" name="Заменено деталей" fill="#0d9488" radius={[4, 4, 0, 0]} />
                              <Bar dataKey="records" name="Записей" fill="#94a3b8" radius={[4, 4, 0, 0]} />
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      ) : (
                        <Typography.Text type="secondary">Нет данных за выбранный период</Typography.Text>
                      )}
                    </Card>
                  </Col>
                </Row>

                <Card size="small" title="ТОП проблемных ШУНО (повторные замены комплектующих)">
                  <Table
                    rowKey="cabinet_id"
                    size="small"
                    pagination={false}
                    dataSource={analytics?.top_cabinets || []}
                    scroll={{ x: 700 }}
                    columns={[
                      {
                        title: 'ШУНО',
                        width: 140,
                        render: (_, r: any) => (
                          <span>
                            {onOpenCabinetOnMap ? (
                              <Button
                                type="link"
                                size="small"
                                style={{ padding: 0, height: 'auto', fontWeight: 700 }}
                                title="Показать ШУНО на карте"
                                onClick={() => onOpenCabinetOnMap(r.cabinet_id)}
                              >
                                №{r.shuno_number}
                              </Button>
                            ) : (
                              <b>№{r.shuno_number}</b>
                            )}
                            {r.object_name && (
                              <Tag color="blue" style={{ marginLeft: 6, marginInlineEnd: 0 }}>
                                {r.object_name}
                              </Tag>
                            )}
                          </span>
                        ),
                      },
                      { title: 'Адрес', dataIndex: 'address', width: 220 },
                      {
                        title: 'Записей',
                        dataIndex: 'records_count',
                        width: 90,
                        align: 'center',
                      },
                      {
                        title: 'Деталей',
                        dataIndex: 'parts_count',
                        width: 90,
                        align: 'center',
                        render: (v: number) => <Tag color="volcano">{v}</Tag>,
                      },
                      { title: 'Разбивка по деталям', dataIndex: 'parts_summary' },
                    ]}
                  />
                </Card>
              </Space>
            ),
          },
          {
            key: 'notes',
            label: (
              <Space size={6}>
                <FileTextOutlined />
                <span>Заметки ({notesCount})</span>
              </Space>
            ),
            children: (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Card size="small">
                  <Space wrap size={10} style={{ width: '100%', justifyContent: 'space-between' }}>
                    <Space wrap size={10}>
                      <Input.Search
                        allowClear
                        style={{ width: 300 }}
                        placeholder="Поиск по ШУНО, адресу или тексту заметки..."
                        value={notesSearch}
                        onChange={(e) => setNotesSearch(e.target.value)}
                      />
                      <Button
                        type={onlyWithNotes ? 'primary' : 'default'}
                        ghost={onlyWithNotes}
                        onClick={() => setOnlyWithNotes((v) => !v)}
                      >
                        {onlyWithNotes ? `Только с заметками (${notesCount})` : `Все ШУНО (${cabinets.length})`}
                      </Button>
                    </Space>
                    <Space wrap size={8}>
                      {canEditMaint && (
                        <Button type="primary" icon={<PlusOutlined />} onClick={() => openNoteModal()}>
                          Добавить заметку
                        </Button>
                      )}
                      <Button icon={<ReloadOutlined />} onClick={loadCabinets} title="Обновить" />
                    </Space>
                  </Space>
                </Card>

                <Card size="small" bodyStyle={{ padding: 0 }}>
                  <Table
                    rowKey="id"
                    size="small"
                    dataSource={filteredNoteCabinets}
                    pagination={{ defaultPageSize: 25, showSizeChanger: true }}
                    scroll={{ x: 750 }}
                    locale={{
                      emptyText: onlyWithNotes
                        ? 'Заметок по ШУНО пока нет'
                        : 'ШУНО не найдены',
                    }}
                    columns={[
                      {
                        title: 'ШУНО',
                        width: 150,
                        sorter: (a: any, b: any) => (a.shuno_number || 0) - (b.shuno_number || 0),
                        render: (_, c: any) => (
                          <span>
                            {onOpenCabinetOnMap ? (
                              <Button
                                type="link"
                                size="small"
                                style={{ padding: 0, height: 'auto', fontWeight: 700 }}
                                title="Показать ШУНО на карте"
                                onClick={() => onOpenCabinetOnMap(c.id)}
                              >
                                №{c.shuno_number}
                              </Button>
                            ) : (
                              <b>№{c.shuno_number}</b>
                            )}
                            {c.object_name && (
                              <Tag color="blue" style={{ marginLeft: 6, marginInlineEnd: 0 }}>
                                {c.object_name}
                              </Tag>
                            )}
                          </span>
                        ),
                      },
                      {
                        title: 'Адрес',
                        dataIndex: 'address',
                        width: 220,
                        ellipsis: true,
                      },
                      {
                        title: 'Заметка',
                        dataIndex: 'notes',
                        render: (v: string) =>
                          v && v.trim() ? (
                            <div style={{ whiteSpace: 'pre-wrap', color: '#0f172a' }}>{v}</div>
                          ) : (
                            <Typography.Text type="secondary">—</Typography.Text>
                          ),
                      },
                      ...(canEditMaint
                        ? [
                            {
                              title: '',
                              key: 'actions',
                              width: 84,
                              render: (_: any, c: any) => (
                                <Space size={2}>
                                  <Button
                                    type="text"
                                    size="small"
                                    icon={<EditOutlined />}
                                    title="Редактировать заметку"
                                    onClick={() => openNoteModal(c)}
                                  />
                                  {(c.notes || '').trim() && (
                                    <Popconfirm
                                      title={`Очистить заметку для ШУНО №${c.shuno_number}?`}
                                      okText="Очистить"
                                      okButtonProps={{ danger: true }}
                                      cancelText="Отмена"
                                      onConfirm={() => handleClearNote(c.id)}
                                    >
                                      <Button
                                        type="text"
                                        danger
                                        size="small"
                                        icon={<DeleteOutlined />}
                                        title="Очистить заметку"
                                      />
                                    </Popconfirm>
                                  )}
                                </Space>
                              ),
                            },
                          ]
                        : []),
                    ]}
                  />
                </Card>
              </Space>
            ),
          },
          {
            key: 'sims',
            label: (
              <Space size={6}>
                <MobileOutlined />
                <span>СИМ ({simStats.total || cabinets.length})</span>
              </Space>
            ),
            children: (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Row gutter={[12, 12]}>
                  <Col xs={12} sm={6} md={4}>
                    <Card size="small">
                      <Statistic title="Всего ШУНО" value={simStats.total || 0} />
                    </Card>
                  </Col>
                  <Col xs={12} sm={6} md={5}>
                    <Card size="small">
                      <Statistic
                        title="Beeline"
                        value={simStats.beeline || 0}
                        valueStyle={{ color: '#d97706' }}
                      />
                    </Card>
                  </Col>
                  <Col xs={12} sm={6} md={5}>
                    <Card size="small">
                      <Statistic
                        title="Kcell"
                        value={simStats.kcell || 0}
                        valueStyle={{ color: '#7c3aed' }}
                      />
                    </Card>
                  </Col>
                  <Col xs={12} sm={6} md={5}>
                    <Card size="small">
                      <Statistic
                        title="Нет данных"
                        value={simStats.empty || 0}
                        valueStyle={{ color: '#64748b' }}
                      />
                    </Card>
                  </Col>
                  <Col xs={24} sm={12} md={5}>
                    <Card size="small">
                      <Statistic
                        title="С телефоном"
                        value={simStats.with_phone || 0}
                        valueStyle={{ color: '#16a34a' }}
                      />
                    </Card>
                  </Col>
                </Row>

                <Card size="small">
                  <Space wrap size={10} style={{ width: '100%', justifyContent: 'space-between', marginBottom: 12 }}>
                    <Space wrap size={8}>
                      <Input.Search
                        placeholder="Поиск: № ШУНО, адрес, ICCID, телефон..."
                        allowClear
                        value={simSearch}
                        onChange={(e) => {
                          setSimSearch(e.target.value);
                          if (!e.target.value) loadSims('', simOperator);
                        }}
                        onSearch={(val) => loadSims(val, simOperator)}
                        style={{ width: 290 }}
                      />
                      <Select
                        style={{ width: 170 }}
                        value={simOperator}
                        onChange={(val) => {
                          setSimOperator(val);
                          loadSims(simSearch, val);
                        }}
                        options={[
                          { value: '', label: 'Все операторы' },
                          { value: 'Beeline', label: 'Beeline' },
                          { value: 'Kcell', label: 'Kcell' },
                          { value: 'none', label: 'Нет данных' },
                        ]}
                      />
                    </Space>
                    <Space wrap size={8}>
                      <Button
                        icon={<FileExcelOutlined />}
                        onClick={() =>
                          downloadWithAuth(`/api/maintenance/sims?${buildSimQuery({ export: 'xlsx' })}`).catch((e) =>
                            message.error(e.message)
                          )
                        }
                      >
                        Excel
                      </Button>
                      <Button
                        icon={<FilePdfOutlined />}
                        onClick={() =>
                          downloadWithAuth(`/api/maintenance/sims?${buildSimQuery({ export: 'pdf' })}`).catch((e) =>
                            message.error(e.message)
                          )
                        }
                      >
                        PDF
                      </Button>
                      <Button icon={<ReloadOutlined />} onClick={() => loadSims()}>
                        Обновить
                      </Button>
                    </Space>
                  </Space>

                  <Table
                    rowKey="cabinet_id"
                    size="small"
                    loading={simLoading}
                    dataSource={simRows}
                    pagination={{ defaultPageSize: 50, showSizeChanger: true, pageSizeOptions: ['25', '50', '100', '500'] }}
                    scroll={{ x: 820 }}
                    columns={[
                      {
                        title: '№ ШУНО',
                        dataIndex: 'shuno_number',
                        width: 100,
                        sorter: (a: any, b: any) => (a.shuno_number || 0) - (b.shuno_number || 0),
                        render: (v: number, r: any) =>
                          onOpenCabinetOnMap ? (
                            <Button
                              type="link"
                              size="small"
                              style={{ padding: 0, height: 'auto', fontWeight: 700 }}
                              title="Показать ШУНО на карте"
                              onClick={() => onOpenCabinetOnMap(r.cabinet_id)}
                            >
                              №{v}
                            </Button>
                          ) : (
                            <b>№{v}</b>
                          ),
                      },
                      {
                        title: 'Адрес',
                        dataIndex: 'address',
                        ellipsis: true,
                      },
                      {
                        title: 'ICCID',
                        dataIndex: 'sim_iccid',
                        width: 215,
                        render: (v: string) =>
                          v ? (
                            <Typography.Text copyable style={{ fontFamily: 'monospace', fontSize: 12.5 }}>
                              {v}
                            </Typography.Text>
                          ) : (
                            <Typography.Text type="secondary">—</Typography.Text>
                          ),
                      },
                      {
                        title: 'Оператор',
                        dataIndex: 'sim_operator',
                        width: 115,
                        align: 'center',
                        render: (op: string) =>
                          op === 'Beeline' ? (
                            <Tag color="gold" style={{ fontWeight: 600, marginInlineEnd: 0 }}>Beeline</Tag>
                          ) : op === 'Kcell' ? (
                            <Tag color="purple" style={{ fontWeight: 600, marginInlineEnd: 0 }}>Kcell</Tag>
                          ) : op ? (
                            <Tag style={{ marginInlineEnd: 0 }}>{op}</Tag>
                          ) : (
                            <Typography.Text type="secondary">—</Typography.Text>
                          ),
                      },
                      {
                        title: 'Телефон',
                        dataIndex: 'sim_phone',
                        width: 180,
                        render: (v: string, r: any) => (
                          <Space size={4}>
                            {v ? (
                              <Typography.Text copyable>{v}</Typography.Text>
                            ) : (
                              <Typography.Text type="secondary">—</Typography.Text>
                            )}
                            {canEditSimPhone && (
                              <Button
                                type="text"
                                size="small"
                                icon={<EditOutlined />}
                                title="Указать номер телефона SIM"
                                onClick={() => {
                                  setEditingSimRow(r);
                                  setSimPhoneVal(r.sim_phone || '');
                                  setSimPhoneModalOpen(true);
                                }}
                              />
                            )}
                          </Space>
                        ),
                      },
                      {
                        title: 'Дата активности',
                        dataIndex: 'sim_active_at',
                        width: 155,
                        sorter: (a: any, b: any) => (a.sim_active_at_iso || '').localeCompare(b.sim_active_at_iso || ''),
                        render: (v: string) => v || <Typography.Text type="secondary">—</Typography.Text>,
                      },
                    ]}
                  />
                </Card>
              </Space>
            ),
          },
        ]}
      />

      {/* Modal: Edit SIM Phone Number */}
      <Modal
        title={editingSimRow ? `Номер телефона SIM — ШУНО №${editingSimRow.shuno_number}` : 'Номер телефона SIM'}
        open={simPhoneModalOpen}
        onCancel={() => setSimPhoneModalOpen(false)}
        onOk={handleSaveSimPhone}
        confirmLoading={simPhoneSaving}
        okText="Сохранить"
        cancelText="Отмена"
        width={420}
      >
        {editingSimRow && (
          <Space direction="vertical" size={10} style={{ width: '100%' }}>
            <Typography.Text type="secondary">
              {editingSimRow.address || '—'} · ICCID: <b>{editingSimRow.sim_iccid || '—'}</b>
            </Typography.Text>
            <Input
              placeholder="Например: +7 705 123 45 67"
              value={simPhoneVal}
              onChange={(e) => setSimPhoneVal(e.target.value)}
              onPressEnter={handleSaveSimPhone}
              allowClear
              maxLength={32}
            />
          </Space>
        )}
      </Modal>

      {/* Modal: Create / Edit Maintenance Record */}
      <Modal
        title={editingRecord ? `Редактирование записи #${editingRecord.id}` : 'Новая запись об обслуживании'}
        open={recordModalOpen}
        onCancel={() => setRecordModalOpen(false)}
        onOk={() => recordForm.submit()}
        confirmLoading={recordSaving}
        okText="Сохранить"
        cancelText="Отмена"
      >
        <Form form={recordForm} layout="vertical" onFinish={handleSaveRecord}>
          <Form.Item name="cabinet_id" label="ШУНО" rules={[{ required: true, message: 'Выберите ШУНО' }]}>
            <Select showSearch optionFilterProp="label" placeholder="Выберите ШУНО" options={cabinetSelectOptions} />
          </Form.Item>
          <Form.Item
            name="parts"
            label={
              <Space size={8}>
                <span>Заменённые детали</span>
                <Button
                  type="link"
                  size="small"
                  style={{ padding: 0, height: 'auto' }}
                  onClick={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    setPartsModalOpen(true);
                  }}
                >
                  + добавить новую позицию
                </Button>
              </Space>
            }
            rules={[{ required: true, message: 'Выберите хотя бы одну деталь' }]}
          >
            <Select
              mode="multiple"
              allowClear
              placeholder="Выберите заменённые детали..."
              options={partsCatalog.map((p) => ({ value: p.code, label: p.label }))}
            />
          </Form.Item>
          <Form.Item name="performed_at" label="Дата и время замены" rules={[{ required: true }]}>
            <DatePicker showTime style={{ width: '100%' }} format="DD.MM.YYYY HH:mm" allowClear={false} />
          </Form.Item>
          <Form.Item name="comment" label="Комментарий (номинал, модель, серийный №)">
            <Input.TextArea rows={2} placeholder="Например: Пускатель ПМЛ-2100 25А / Автомат С25" />
          </Form.Item>
        </Form>
      </Modal>

      {/* Modal: Manage Custom Maintenance Part Positions */}
      <Modal
        title="Справочник деталей для истории обслуживания"
        open={partsModalOpen}
        zIndex={1200}
        onCancel={() => setPartsModalOpen(false)}
        footer={
          <Button onClick={() => setPartsModalOpen(false)}>Закрыть</Button>
        }
      >
        {canEditMaint && (
          <Space.Compact style={{ width: '100%', marginBottom: 14 }}>
            <Input
              placeholder="Название новой детали (например: Клеммник, Модем, Реле...)"
              value={newPartLabel}
              onChange={(e) => setNewPartLabel(e.target.value)}
              onPressEnter={handleAddPartOption}
            />
            <Button type="primary" icon={<PlusOutlined />} loading={addingPart} onClick={handleAddPartOption}>
              Добавить
            </Button>
          </Space.Compact>
        )}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 340, overflowY: 'auto' }}>
          {partsCatalog.map((pt) => (
            <div
              key={pt.code}
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: '6px 10px',
                borderRadius: 6,
                border: '1px solid #e2e8f0',
                background: pt.is_default ? '#f8fafc' : '#ffffff',
              }}
            >
              <Space size={6}>
                <b>{pt.label}</b>
                {pt.is_default ? (
                  <Tag style={{ marginInlineEnd: 0 }}>Базовая</Tag>
                ) : (
                  <Tag color="blue" style={{ marginInlineEnd: 0 }}>Добавлена</Tag>
                )}
              </Space>
              {!pt.is_default && canDeleteMaint && (
                <Popconfirm
                  title={`Удалить позицию «${pt.label}» из справочника?`}
                  okText="Удалить"
                  okButtonProps={{ danger: true }}
                  cancelText="Отмена"
                  onConfirm={() => handleDeletePartOption(pt.code)}
                >
                  <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                </Popconfirm>
              )}
            </div>
          ))}
        </div>
      </Modal>
      {/* Modal: Create / Edit Cabinet Note */}
      <Modal
        title="Заметка по ШУНО"
        open={noteModalOpen}
        onCancel={() => setNoteModalOpen(false)}
        onOk={() => noteForm.submit()}
        confirmLoading={noteSaving}
        okText="Сохранить"
        cancelText="Отмена"
      >
        <Form form={noteForm} layout="vertical" onFinish={handleSaveNote}>
          <Form.Item name="cabinet_id" label="ШУНО" rules={[{ required: true, message: 'Выберите ШУНО' }]}>
            <Select
              showSearch
              optionFilterProp="label"
              placeholder="Выберите ШУНО"
              options={cabinetSelectOptions}
              onChange={(cabId) => {
                const found = cabinets.find((c) => c.id === cabId);
                noteForm.setFieldValue('notes', found?.notes || '');
              }}
            />
          </Form.Item>
          <Form.Item name="notes" label="Текст заметки">
            <Input.TextArea
              rows={4}
              placeholder="Особенности шкафа, доступ, ключи, временные замечания..."
            />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
};
