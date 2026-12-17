import React, { useEffect, useState } from 'react';
import dayjs from 'dayjs';
import {
  Button,
  Card,
  Col,
  DatePicker,
  Empty,
  Row,
  Segmented,
  Select,
  Space,
  Statistic,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  AlertOutlined,
  ClockCircleOutlined,
  ClusterOutlined,
  FileExcelOutlined,
  FilePdfOutlined,
  FieldTimeOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiFetch, downloadWithAuth } from '../api';

const { RangePicker } = DatePicker;

interface Props {
  cabinets: any[];
  onOpenCabinetOnMap?: (cabinetId: number) => void;
}

function formatMttr(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined) return '—';
  if (minutes < 60) return `${Math.round(minutes)} мин`;
  const h = Math.floor(minutes / 60);
  const m = Math.round(minutes % 60);
  return m > 0 ? `${h} ч ${m} мин` : `${h} ч`;
}

export const IncidentsAnalyticsTab: React.FC<Props> = ({ cabinets, onOpenCabinetOnMap }) => {
  const [dates, setDates] = useState<[dayjs.Dayjs, dayjs.Dayjs]>([
    dayjs().subtract(7, 'day'),
    dayjs(),
  ]);
  const [cabId, setCabId] = useState<number | undefined>(undefined);
  const [includeDoor, setIncludeDoor] = useState<boolean>(false);
  const [excludeShort, setExcludeShort] = useState<boolean>(true);
  const [dailyMetric, setDailyMetric] = useState<'events' | 'unique' | 'hours'>('events');

  const [analytics, setAnalytics] = useState<any>(null);
  const [rows, setRows] = useState<any[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [tablePage, setTablePage] = useState<number>(1);
  const [tablePageSize, setTablePageSize] = useState<number>(25);

  const loadAll = async (
    overrideCabId?: number | null,
    overrideDates?: [dayjs.Dayjs, dayjs.Dayjs],
    overrideDoor?: boolean,
    overrideExcludeShort?: boolean
  ) => {
    const useDates = overrideDates || dates;
    const useCab = overrideCabId === undefined ? cabId : overrideCabId || undefined;
    const useDoor = overrideDoor === undefined ? includeDoor : overrideDoor;
    const useExcl = overrideExcludeShort === undefined ? excludeShort : overrideExcludeShort;

    setLoading(true);
    try {
      const p = new URLSearchParams({
        dt_from: useDates[0].format('YYYY-MM-DD'),
        dt_to: useDates[1].format('YYYY-MM-DD'),
        include_door: String(useDoor),
        min_duration_min: useExcl ? '5' : '0',
      });
      if (useCab) p.set('cabinet_id', String(useCab));

      const [anRes, tblRes] = await Promise.all([
        apiFetch(`/api/reports/incidents/analytics?${p.toString()}`),
        apiFetch(`/api/reports/incidents?${p.toString()}`),
      ]);
      setAnalytics(anRes);
      setRows(tblRes.rows || []);
      setTablePage(1);
    } catch (e: any) {
      message.error(e.message || 'Ошибка загрузки аналитики');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleExport = (fmt: 'xlsx' | 'pdf') => {
    const p = new URLSearchParams({
      dt_from: dates[0].format('YYYY-MM-DD'),
      dt_to: dates[1].format('YYYY-MM-DD'),
      export: fmt,
    });
    if (cabId) p.set('cabinet_id', String(cabId));
    downloadWithAuth(`/api/reports/incidents?${p.toString()}`).catch((e) => message.error(e.message));
  };

  const kpi = analytics?.kpi;
  const ruleSeriesMeta: Array<{ code: string; label: string; color: string }> =
    analytics?.rule_series_meta || [];
  const dailyData =
    dailyMetric === 'unique'
      ? analytics?.daily_unique || []
      : dailyMetric === 'hours'
        ? analytics?.daily_hours || []
        : analytics?.daily_events || [];
  const byRule: any[] = analytics?.by_rule || [];
  const topCabinets: any[] = analytics?.top_cabinets || [];

  const handleSelectTopCabinet = (selectedId: number) => {
    setCabId(selectedId);
    loadAll(selectedId);
  };

  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      {/* Панель фильтров */}
      <Card size="small">
        <Space wrap size={12} align="center">
          <RangePicker
            value={dates}
            onChange={(vals) => vals && vals[0] && vals[1] && setDates([vals[0], vals[1]])}
          />
          <Select
            allowClear
            showSearch
            optionFilterProp="label"
            placeholder="Все ШУНО"
            style={{ width: 260 }}
            value={cabId}
            onChange={(v) => setCabId(v)}
            options={cabinets.map((c) => ({
              value: c.id,
              label: `ШУНО №${c.shuno_number} — ${c.object_name || c.address}`,
            }))}
          />
          <Space size={6}>
            <Switch
              size="small"
              checked={includeDoor}
              onChange={(checked) => {
                setIncludeDoor(checked);
                loadAll(undefined, undefined, checked, undefined);
              }}
            />
            <span style={{ fontSize: 13 }}>Учитывать двери</span>
          </Space>
          <Space size={6}>
            <Switch
              size="small"
              checked={excludeShort}
              onChange={(checked) => {
                setExcludeShort(checked);
                loadAll(undefined, undefined, undefined, checked);
              }}
            />
            <span style={{ fontSize: 13 }}>Без всплесков &lt; 5 мин</span>
          </Space>
          <Button type="primary" icon={<SearchOutlined />} onClick={() => loadAll()} loading={loading}>
            Показать
          </Button>
          <Button icon={<FileExcelOutlined />} onClick={() => handleExport('xlsx')}>
            Excel
          </Button>
          <Button icon={<FilePdfOutlined />} onClick={() => handleExport('pdf')}>
            PDF
          </Button>
          {cabId && (
            <Button
              size="small"
              onClick={() => {
                setCabId(undefined);
                loadAll(null);
              }}
            >
              Сбросить ШУНО
            </Button>
          )}
        </Space>
      </Card>

      {/* KPI-карточки */}
      <Row gutter={[12, 12]}>
        <Col xs={12} md={6}>
          <Card size="small" loading={loading && !kpi}>
            <Statistic
              title="Всего событий за период"
              value={kpi?.total_events ?? 0}
              prefix={<AlertOutlined style={{ color: '#ef4444' }} />}
            />
            <div style={{ fontSize: 12, color: '#64748b', marginTop: 4 }}>
              Закрыто: <b>{kpi?.resolved_count ?? 0}</b> · Активно: <b>{kpi?.active_count ?? 0}</b>
              {(kpi?.filtered_short_count ?? 0) > 0 && (
                <span> · скрыто &lt;5м: {kpi.filtered_short_count}</span>
              )}
            </div>
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small" loading={loading && !kpi}>
            <Statistic
              title="Уникальных ШУНО"
              value={kpi?.unique_cabinets ?? 0}
              suffix={kpi?.total_enabled_cabinets ? `/ ${kpi.total_enabled_cabinets}` : ''}
              prefix={<ClusterOutlined style={{ color: '#0284c7' }} />}
            />
            <div style={{ fontSize: 12, color: '#64748b', marginTop: 4 }}>
              Шкафы с авариями за выбранный период
            </div>
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small" loading={loading && !kpi}>
            <Statistic
              title="Суммарный простой"
              value={kpi?.total_downtime_hours ?? 0}
              suffix="ч"
              prefix={<ClockCircleOutlined style={{ color: '#f59e0b' }} />}
            />
            <div style={{ fontSize: 12, color: '#64748b', marginTop: 4 }}>
              С учётом границ выбранного периода
            </div>
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small" loading={loading && !kpi}>
            <Statistic
              title="Ср. время устранения (MTTR)"
              value={formatMttr(kpi?.avg_mttr_minutes)}
              prefix={<FieldTimeOutlined style={{ color: '#16a34a' }} />}
            />
            <div style={{ fontSize: 12, color: '#64748b', marginTop: 4 }}>
              По закрытым инцидентам ({kpi?.resolved_count ?? 0} шт.)
            </div>
          </Card>
        </Col>
      </Row>

      {/* График 1: Динамика по дням */}
      <Card
        size="small"
        title="Динамика нештатных ситуаций по дням"
        extra={
          <Segmented
            size="small"
            value={dailyMetric}
            onChange={(v) => setDailyMetric(v as 'events' | 'unique' | 'hours')}
            options={[
              { label: 'События', value: 'events' },
              { label: 'Уникальные ШУНО', value: 'unique' },
              { label: 'Часы простоя', value: 'hours' },
            ]}
          />
        }
      >
        {dailyData.length > 0 && ruleSeriesMeta.length > 0 ? (
          <div style={{ height: 300 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={dailyData} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                <YAxis allowDecimals={dailyMetric === 'hours'} />
                <Tooltip
                  formatter={(value: any, name: any) => [
                    dailyMetric === 'hours' ? `${value} ч` : value,
                    name,
                  ]}
                  labelFormatter={(lbl, payload) => {
                    const rawDate = payload?.[0]?.payload?.date;
                    const tot = payload?.[0]?.payload?.total;
                    const unit =
                      dailyMetric === 'hours' ? ' ч' : dailyMetric === 'unique' ? ' ШУНО' : ' шт.';
                    return `${rawDate || lbl} (итого: ${tot ?? 0}${unit})`;
                  }}
                />
                <Legend />
                {ruleSeriesMeta.map((rm) => (
                  <Bar
                    key={rm.code}
                    dataKey={rm.code}
                    name={rm.label}
                    stackId="a"
                    fill={rm.color}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <Empty description="Нет данных за выбранный период" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        )}
      </Card>

      {/* Графики 2 и 3: Структура по типам + ТОП-15 ШУНО */}
      <Row gutter={[14, 14]}>
        <Col xs={24} xl={12}>
          <Card size="small" title="Структура по типам нештатных ситуаций" style={{ height: '100%' }}>
            {byRule.length > 0 ? (
              <Row gutter={[12, 12]} align="middle">
                <Col xs={24} sm={10}>
                  <div style={{ height: 240 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie
                          data={byRule}
                          dataKey="count"
                          nameKey="label"
                          cx="50%"
                          cy="50%"
                          innerRadius={48}
                          outerRadius={82}
                          paddingAngle={2}
                        >
                          {byRule.map((entry) => (
                            <Cell key={entry.rule_code} fill={entry.color} />
                          ))}
                        </Pie>
                        <Tooltip formatter={(val: any, name: any) => [`${val} шт.`, name]} />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                </Col>
                <Col xs={24} sm={14}>
                  <Table
                    rowKey="rule_code"
                    size="small"
                    pagination={false}
                    dataSource={byRule}
                    scroll={{ x: 'max-content' }}
                    columns={[
                      {
                        title: 'Тип',
                        dataIndex: 'label',
                        render: (v, r) => (
                          <Space size={6}>
                            <span
                              style={{
                                display: 'inline-block',
                                width: 10,
                                height: 10,
                                borderRadius: 2,
                                background: r.color,
                                flexShrink: 0,
                              }}
                            />
                            <span style={{ fontSize: 12 }}>{v}</span>
                          </Space>
                        ),
                      },
                      {
                        title: 'Шт.',
                        dataIndex: 'count',
                        width: 55,
                        align: 'right',
                        render: (v) => <b>{v}</b>,
                      },
                      {
                        title: '%',
                        dataIndex: 'share_pct',
                        width: 52,
                        align: 'right',
                        render: (v) => `${v}%`,
                      },
                      {
                        title: 'Простой',
                        dataIndex: 'downtime_hours',
                        width: 72,
                        align: 'right',
                        render: (v) => `${v} ч`,
                      },
                      {
                        title: 'MTTR',
                        dataIndex: 'mttr_minutes',
                        width: 82,
                        align: 'right',
                        render: (v) => formatMttr(v),
                      },
                    ]}
                  />
                </Col>
              </Row>
            ) : (
              <Empty description="Нет данных за период" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            )}
          </Card>
        </Col>

        <Col xs={24} xl={12}>
          <Card
            size="small"
            title="ТОП-15 проблемных ШУНО"
            extra={
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                Кликните по шкафу для фильтрации
              </Typography.Text>
            }
            style={{ height: '100%' }}
          >
            {topCabinets.length > 0 ? (
              <Table
                rowKey="cabinet_id"
                size="small"
                pagination={false}
                scroll={{ y: 260, x: 'max-content' }}
                dataSource={topCabinets}
                onRow={(rec) => ({
                  onClick: () => handleSelectTopCabinet(rec.cabinet_id),
                  style: { cursor: 'pointer' },
                })}
                columns={[
                  {
                    title: 'ШУНО',
                    dataIndex: 'shuno_number',
                    width: 90,
                    render: (v, r) => (
                      <div>
                        <b>№{v}</b>
                        {r.object_name && (
                          <div style={{ fontSize: 11, color: '#64748b' }}>{r.object_name}</div>
                        )}
                      </div>
                    ),
                  },
                  {
                    title: 'Частая причина',
                    dataIndex: 'top_rule_label',
                    width: 145,
                    render: (v, r) => <Tag color={r.top_rule_color}>{v}</Tag>,
                  },
                  {
                    title: 'Аварий',
                    dataIndex: 'count',
                    width: 72,
                    align: 'right',
                    render: (v, r) => (
                      <span>
                        <b>{v}</b>
                        {r.active_count > 0 && (
                          <Tag color="red" style={{ marginLeft: 4, fontSize: 10 }}>
                            +{r.active_count}
                          </Tag>
                        )}
                      </span>
                    ),
                  },
                  {
                    title: 'Простой',
                    dataIndex: 'downtime_hours',
                    width: 82,
                    align: 'right',
                    render: (v) => `${v} ч`,
                  },
                  {
                    title: 'Адрес',
                    dataIndex: 'address',
                    ellipsis: true,
                  },
                ]}
              />
            ) : (
              <Empty description="Нет данных за период" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            )}
          </Card>
        </Col>
      </Row>

      {/* Детальная таблица событий */}
      <Card size="small" title={`Журнал нештатных ситуаций (${rows.length})`}>
        <Table
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={rows}
          scroll={{ x: 'max-content' }}
          pagination={{
            current: tablePage,
            pageSize: tablePageSize,
            showSizeChanger: true,
            pageSizeOptions: ['10', '25', '50', '100', '200'],
            showTotal: (total, range) => `${range[0]}–${range[1]} из ${total}`,
            onChange: (page, size) => {
              if (size !== tablePageSize) {
                setTablePageSize(size);
                setTablePage(1);
              } else {
                setTablePage(page);
              }
            },
          }}
          columns={[
            {
              title: 'ШУНО №',
              dataIndex: 'shuno_number',
              width: 95,
              render: (v: number, r: any) =>
                onOpenCabinetOnMap && r.cabinet_id ? (
                  <Button
                    type="link"
                    size="small"
                    style={{ padding: 0, fontWeight: 700 }}
                    title="Показать ШУНО на карте"
                    onClick={() => onOpenCabinetOnMap(r.cabinet_id)}
                  >
                    №{v}
                  </Button>
                ) : (
                  <b>№{v}</b>
                ),
            },
            { title: 'Адрес', dataIndex: 'address' },
            { title: 'Событие', dataIndex: 'title' },
            { title: 'Детали', dataIndex: 'details' },
            {
              title: 'Статус',
              dataIndex: 'status',
              width: 110,
              render: (v) => (
                <Tag color={v === 'active' ? 'red' : v === 'acknowledged' ? 'orange' : 'green'}>
                  {v === 'active' ? 'Активна' : v === 'acknowledged' ? 'В работе' : 'Закрыта'}
                </Tag>
              ),
            },
            { title: 'Начало', dataIndex: 'opened_at', width: 165 },
            { title: 'Закрытие', dataIndex: 'resolved_at', width: 165 },
          ]}
        />
      </Card>
    </Space>
  );
};
