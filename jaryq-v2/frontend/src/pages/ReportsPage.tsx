import React, { useEffect, useState } from 'react';
import dayjs from 'dayjs';
import {
  Button,
  Card,
  Col,
  DatePicker,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Statistic,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  AlertOutlined,
  ClockCircleOutlined,
  FileExcelOutlined,
  FilePdfOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiFetch, downloadWithAuth } from '../api';

const { RangePicker } = DatePicker;

interface Props {
  onOpenCabinetOnMap?: (cabinetId: number) => void;
}

export const ReportsPage: React.FC<Props> = ({ onOpenCabinetOnMap }) => {
  const [cabinets, setCabinets] = useState<any[]>([]);
  const [groups, setGroups] = useState<any[]>([]);

  // Point-in-time meter readings state
  const [snapTime, setSnapTime] = useState<dayjs.Dayjs>(dayjs());
  const [snapCabId, setSnapCabId] = useState<number | undefined>(undefined);
  const [snapGrpId, setSnapGrpId] = useState<number | undefined>(undefined);
  const [snapSearch, setSnapSearch] = useState<string>('');
  const [snapRows, setSnapRows] = useState<any[]>([]);
  const [snapLoading, setSnapLoading] = useState<boolean>(false);

  // Consumption state
  const [consDates, setConsDates] = useState<[dayjs.Dayjs, dayjs.Dayjs]>([
    dayjs().subtract(7, 'day'),
    dayjs(),
  ]);
  const [interval, setInterval] = useState<string>('day');
  const [mode, setMode] = useState<string>('summary');
  const [cabId, setCabId] = useState<number | undefined>(undefined);
  const [grpId, setGrpId] = useState<number | undefined>(undefined);
  const [consRows, setConsRows] = useState<any[]>([]);
  const [consIsSummary, setConsIsSummary] = useState(true);
  const [consLoading, setConsLoading] = useState(false);

  // Charts state
  const [chartCabId, setChartCabId] = useState<number | undefined>(undefined);
  const [chartDates, setChartDates] = useState<[dayjs.Dayjs, dayjs.Dayjs]>([
    dayjs().subtract(2, 'day'),
    dayjs(),
  ]);
  const [chartPoints, setChartPoints] = useState<any[]>([]);
  const [chartLoading, setChartLoading] = useState(false);

  // Consumption anomalies state (yesterday vs 7-day average)
  const [anomDate, setAnomDate] = useState<dayjs.Dayjs>(dayjs().subtract(1, 'day'));
  const [anomBaseDays, setAnomBaseDays] = useState<number>(7);
  const [anomThreshold, setAnomThreshold] = useState<number>(25);
  const [anomGrpId, setAnomGrpId] = useState<number | undefined>(undefined);
  const [anomOnly, setAnomOnly] = useState<boolean>(true);
  const [anomData, setAnomData] = useState<any>(null);
  const [anomLoading, setAnomLoading] = useState<boolean>(false);

  useEffect(() => {
    Promise.all([apiFetch('/api/cabinets'), apiFetch('/api/groups')])
      .then(([c, g]) => {
        setCabinets(c);
        setGroups(g);
        if (c.length > 0) setChartCabId(c[0].id);
      })
      .catch(() => {});
  }, []);

  const buildSnapParams = (exportFmt?: string) => {
    const p = new URLSearchParams({
      at_time: snapTime.format('YYYY-MM-DD HH:mm:ss'),
    });
    if (snapCabId) p.set('cabinet_id', String(snapCabId));
    if (snapGrpId) p.set('group_id', String(snapGrpId));
    if (snapSearch.trim()) p.set('search', snapSearch.trim());
    if (exportFmt) p.set('export', exportFmt);
    return p.toString();
  };

  const loadSnapReadings = async () => {
    setSnapLoading(true);
    try {
      const res = await apiFetch(`/api/reports/readings-on-time?${buildSnapParams()}`);
      setSnapRows(res.rows || []);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSnapLoading(false);
    }
  };

  const buildConsParams = (exportFmt?: string) => {
    const p = new URLSearchParams({
      dt_from: consDates[0].format('YYYY-MM-DD'),
      dt_to: consDates[1].format('YYYY-MM-DD'),
      interval,
      mode,
    });
    if (cabId) p.set('cabinet_id', String(cabId));
    if (grpId) p.set('group_id', String(grpId));
    if (exportFmt) p.set('export', exportFmt);
    return p.toString();
  };

  const loadConsumption = async () => {
    setConsLoading(true);
    try {
      const res = await apiFetch(`/api/reports/consumption?${buildConsParams()}`);
      setConsIsSummary(res.is_summary);
      setConsRows(res.rows || []);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setConsLoading(false);
    }
  };

  const loadCharts = async () => {
    if (!chartCabId) {
      message.warning('Выберите ШУНО для построения графика');
      return;
    }
    setChartLoading(true);
    try {
      const q = new URLSearchParams({
        dt_from: chartDates[0].format('YYYY-MM-DD'),
        dt_to: chartDates[1].format('YYYY-MM-DD'),
      }).toString();
      const res = await apiFetch(`/api/reports/charts/${chartCabId}?${q}`);
      setChartPoints(res.points || []);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setChartLoading(false);
    }
  };

  const buildAnomParams = (exportFmt?: string) => {
    const p = new URLSearchParams({
      target_date: anomDate.format('YYYY-MM-DD'),
      baseline_days: String(anomBaseDays),
      threshold_pct: String(anomThreshold),
      only_anomalies: String(anomOnly),
    });
    if (anomGrpId) p.set('group_id', String(anomGrpId));
    if (exportFmt) p.set('export', exportFmt);
    return p.toString();
  };

  const loadAnomalies = async (onlyOverride?: boolean) => {
    setAnomLoading(true);
    try {
      const p = new URLSearchParams({
        target_date: anomDate.format('YYYY-MM-DD'),
        baseline_days: String(anomBaseDays),
        threshold_pct: String(anomThreshold),
        only_anomalies: String(onlyOverride !== undefined ? onlyOverride : anomOnly),
      });
      if (anomGrpId) p.set('group_id', String(anomGrpId));
      const res = await apiFetch(`/api/reports/consumption/anomalies?${p.toString()}`);
      setAnomData(res);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setAnomLoading(false);
    }
  };

  const renderShunoLink = (shunoNum: number | null | undefined, cabIdVal?: number | null) => {
    if (!shunoNum) return '—';
    if (onOpenCabinetOnMap && cabIdVal) {
      return (
        <Button
          type="link"
          size="small"
          style={{ padding: 0, height: 'auto', fontWeight: 700 }}
          title="Показать ШУНО на карте"
          onClick={() => onOpenCabinetOnMap(cabIdVal)}
        >
          №{shunoNum}
        </Button>
      );
    }
    return <Tag color="blue">№{shunoNum}</Tag>;
  };

  const totalKwh = consRows.reduce(
    (acc, r) => acc + Number(consIsSummary ? r.total_consumption || 0 : r.consumption || 0),
    0
  );

  return (
    <div style={{ padding: 16 }}>
      <Tabs
        defaultActiveKey="on_time"
        items={[
          {
            key: 'on_time',
            label: 'Показания на момент времени',
            children: (
              <Card>
                <Space wrap style={{ marginBottom: 16 }}>
                  <DatePicker
                    showTime
                    format="DD.MM.YYYY HH:mm:ss"
                    value={snapTime}
                    onChange={(val) => val && setSnapTime(val)}
                    allowClear={false}
                    style={{ width: 215 }}
                  />
                  <Button
                    icon={<ClockCircleOutlined />}
                    onClick={() => setSnapTime(dayjs())}
                  >
                    Сейчас
                  </Button>
                  <Select
                    allowClear
                    placeholder="Группа ШУНО"
                    style={{ width: 175 }}
                    value={snapGrpId}
                    onChange={(v) => {
                      setSnapGrpId(v);
                      if (v) setSnapCabId(undefined);
                    }}
                    options={groups.map((g) => ({ value: g.id, label: g.name }))}
                  />
                  <Select
                    allowClear
                    showSearch
                    optionFilterProp="label"
                    placeholder="Конкретный ШУНО (или все)"
                    style={{ width: 235 }}
                    value={snapCabId}
                    onChange={(v) => {
                      setSnapCabId(v);
                      if (v) setSnapGrpId(undefined);
                    }}
                    options={cabinets.map((c) => ({
                      value: c.id,
                      label: `ШУНО №${c.shuno_number} — ${c.address}`,
                    }))}
                  />
                  <Input
                    allowClear
                    placeholder="Поиск: сер. номер, КТП, улица..."
                    style={{ width: 220 }}
                    value={snapSearch}
                    onChange={(e) => setSnapSearch(e.target.value)}
                    onPressEnter={loadSnapReadings}
                  />
                  <Button
                    type="primary"
                    icon={<SearchOutlined />}
                    onClick={loadSnapReadings}
                    loading={snapLoading}
                  >
                    Получить показания
                  </Button>
                  <Button
                    icon={<FileExcelOutlined />}
                    onClick={() =>
                      downloadWithAuth(`/api/reports/readings-on-time?${buildSnapParams('xlsx')}`).catch((e) =>
                        message.error(e.message)
                      )
                    }
                  >
                    Excel
                  </Button>
                  <Button
                    icon={<FilePdfOutlined />}
                    onClick={() =>
                      downloadWithAuth(`/api/reports/readings-on-time?${buildSnapParams('pdf')}`).catch((e) =>
                        message.error(e.message)
                      )
                    }
                  >
                    PDF
                  </Button>
                </Space>

                {snapRows.length > 0 && (
                  <div style={{ marginBottom: 10 }}>
                    <Typography.Text type="secondary">
                      Найдено приборов учёта: <b>{snapRows.length}</b> (срез показаний не позднее{' '}
                      <b>{snapTime.format('DD.MM.YYYY HH:mm:ss')}</b>)
                    </Typography.Text>
                  </div>
                )}

                <Table
                  rowKey="meter_sid"
                  size="small"
                  bordered
                  loading={snapLoading}
                  dataSource={snapRows}
                  scroll={{ x: 'max-content' }}
                  pagination={{ defaultPageSize: 25, showSizeChanger: true }}
                  columns={[
                    {
                      title: 'ШУНО',
                      dataIndex: 'shuno_number',
                      width: 85,
                      align: 'center',
                      render: (v: number | null, r: any) => renderShunoLink(v, r.cabinet_id),
                    },
                    {
                      title: 'Серийный номер',
                      dataIndex: 'serial_number',
                      width: 170,
                      align: 'center',
                      render: (v) => v || '—',
                    },
                    {
                      title: 'Прибор',
                      dataIndex: 'device_name',
                      width: 130,
                      align: 'center',
                    },
                    {
                      title: 'Адрес',
                      dataIndex: 'address',
                    },
                    {
                      title: 'Объект',
                      dataIndex: 'object_name',
                      width: 160,
                      align: 'center',
                    },
                    {
                      title: 'Показания',
                      dataIndex: 'reading',
                      width: 145,
                      align: 'right',
                      render: (v: number | null) =>
                        v !== null && v !== undefined ? (
                          <b>{v.toFixed(3).replace('.', ',')}</b>
                        ) : (
                          <span style={{ color: '#94a3b8' }}>нет данных</span>
                        ),
                    },
                    {
                      title: 'Ед. измер.',
                      dataIndex: 'unit',
                      width: 95,
                      align: 'center',
                    },
                    {
                      title: 'Дата',
                      dataIndex: 'reading_at',
                      width: 175,
                      align: 'center',
                    },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'consumption',
            label: 'Потребление электроэнергии (Сводный / По ШУНО)',
            children: (
              <Card>
                <Space wrap style={{ marginBottom: 16 }}>
                  <RangePicker
                    value={consDates}
                    onChange={(vals) => vals && vals[0] && vals[1] && setConsDates([vals[0], vals[1]])}
                  />
                  <Select
                    value={interval}
                    onChange={setInterval}
                    style={{ width: 155 }}
                    options={[
                      { value: 'minute', label: '10-минутные' },
                      { value: 'day', label: 'Суточные' },
                      { value: 'month', label: 'Месячные' },
                    ]}
                  />
                  <Select
                    value={mode}
                    onChange={setMode}
                    style={{ width: 175 }}
                    options={[
                      { value: 'summary', label: 'Сводный по ШУНО' },
                      { value: 'detailed', label: 'Детально по времени' },
                    ]}
                  />
                  <Select
                    allowClear
                    placeholder="Фильтр по группе"
                    style={{ width: 180 }}
                    value={grpId}
                    onChange={(v) => {
                      setGrpId(v);
                      if (v) setCabId(undefined);
                    }}
                    options={groups.map((g) => ({ value: g.id, label: g.name }))}
                  />
                  <Select
                    allowClear
                    showSearch
                    optionFilterProp="label"
                    placeholder="Конкретный ШУНО (или все)"
                    style={{ width: 240 }}
                    value={cabId}
                    onChange={(v) => {
                      setCabId(v);
                      if (v) setGrpId(undefined);
                    }}
                    options={cabinets.map((c) => ({
                      value: c.id,
                      label: `ШУНО №${c.shuno_number} — ${c.address}`,
                    }))}
                  />
                  <Button type="primary" icon={<SearchOutlined />} onClick={loadConsumption} loading={consLoading}>
                    Показать
                  </Button>
                  <Button
                    icon={<FileExcelOutlined />}
                    onClick={() =>
                      downloadWithAuth(`/api/reports/consumption?${buildConsParams('xlsx')}`).catch((e) =>
                        message.error(e.message)
                      )
                    }
                  >
                    Excel
                  </Button>
                  <Button
                    icon={<FilePdfOutlined />}
                    onClick={() =>
                      downloadWithAuth(`/api/reports/consumption?${buildConsParams('pdf')}`).catch((e) =>
                        message.error(e.message)
                      )
                    }
                  >
                    PDF
                  </Button>
                </Space>

                {consRows.length > 0 && (
                  <div style={{ marginBottom: 10 }}>
                    <Typography.Text strong>
                      Итого расход по выборке: {totalKwh.toLocaleString('ru-RU', { maximumFractionDigits: 2 })} кВт·ч
                    </Typography.Text>
                  </div>
                )}

                <Table
                  rowKey={(_, idx) => String(idx)}
                  size="small"
                  loading={consLoading}
                  dataSource={consRows}
                  scroll={{ x: 'max-content' }}
                  columns={
                    consIsSummary
                      ? [
                          {
                            title: 'ШУНО №',
                            dataIndex: 'shuno_number',
                            width: 95,
                            render: (v: number, r: any) => renderShunoLink(v, r.cabinet_id),
                          },
                          { title: 'Объект', dataIndex: 'object_name', width: 140 },
                          { title: 'Адрес', dataIndex: 'address' },
                          { title: 'Нач. показания (кВт·ч)', dataIndex: 'min_reading' },
                          { title: 'Кон. показания (кВт·ч)', dataIndex: 'max_reading' },
                          {
                            title: 'Расход за период (кВт·ч)',
                            dataIndex: 'total_consumption',
                            render: (v) => <b>{v}</b>,
                          },
                        ]
                      : [
                          {
                            title: 'ШУНО №',
                            dataIndex: 'shuno_number',
                            width: 95,
                            render: (v: number, r: any) => renderShunoLink(v, r.cabinet_id),
                          },
                          { title: 'Адрес', dataIndex: 'address' },
                          { title: 'Время', dataIndex: 'time', width: 175 },
                          { title: 'Показания (кВт·ч)', dataIndex: 'reading' },
                          { title: 'Потребление (кВт·ч)', dataIndex: 'consumption', render: (v) => <b>{v}</b> },
                        ]
                  }
                />
              </Card>
            ),
          },
          {
            key: 'anomalies',
            label: (
              <Space size={6}>
                <AlertOutlined />
                <span>Контроль аномалий (вчера vs 7 дн.)</span>
              </Space>
            ),
            children: (
              <Space direction="vertical" size={14} style={{ width: '100%' }}>
                <Card size="small">
                  <Space wrap size={10}>
                    <DatePicker
                      value={anomDate}
                      format="DD.MM.YYYY"
                      allowClear={false}
                      onChange={(d) => d && setAnomDate(d)}
                    />
                    <Space size={6}>
                      <Typography.Text type="secondary" style={{ fontSize: 13 }}>
                        База (дней):
                      </Typography.Text>
                      <InputNumber
                        min={3}
                        max={30}
                        value={anomBaseDays}
                        onChange={(v) => v && setAnomBaseDays(Number(v))}
                        style={{ width: 68 }}
                      />
                    </Space>
                    <Space size={6}>
                      <Typography.Text type="secondary" style={{ fontSize: 13 }}>
                        Порог (±%):
                      </Typography.Text>
                      <InputNumber
                        min={5}
                        max={100}
                        step={5}
                        value={anomThreshold}
                        onChange={(v) => v && setAnomThreshold(Number(v))}
                        style={{ width: 72 }}
                      />
                    </Space>
                    <Select
                      allowClear
                      placeholder="Группа ШУНО"
                      style={{ width: 175 }}
                      value={anomGrpId}
                      onChange={setAnomGrpId}
                      options={groups.map((g) => ({ value: g.id, label: g.name }))}
                    />
                    <Space size={6}>
                      <Switch
                        size="small"
                        checked={anomOnly}
                        onChange={(checked) => {
                          setAnomOnly(checked);
                          if (anomData) loadAnomalies(checked);
                        }}
                      />
                      <span style={{ fontSize: 13 }}>Только аномалии</span>
                    </Space>
                    <Button
                      type="primary"
                      icon={<SearchOutlined />}
                      onClick={() => loadAnomalies()}
                      loading={anomLoading}
                    >
                      Проверить
                    </Button>
                    <Button
                      icon={<FileExcelOutlined />}
                      onClick={() =>
                        downloadWithAuth(`/api/reports/consumption/anomalies?${buildAnomParams('xlsx')}`).catch((e) =>
                          message.error(e.message)
                        )
                      }
                    >
                      Excel
                    </Button>
                    <Button
                      icon={<FilePdfOutlined />}
                      onClick={() =>
                        downloadWithAuth(`/api/reports/consumption/anomalies?${buildAnomParams('pdf')}`).catch((e) =>
                          message.error(e.message)
                        )
                      }
                    >
                      PDF
                    </Button>
                  </Space>
                </Card>

                {anomData?.kpi && (
                  <Row gutter={[12, 12]}>
                    <Col xs={12} md={6}>
                      <Card size="small">
                        <Statistic
                          title={`Аномалий за ${anomData.target_date_display}`}
                          value={anomData.kpi.anomalies_total}
                          suffix={`/ ${anomData.kpi.checked}`}
                          valueStyle={{ color: anomData.kpi.anomalies_total > 0 ? '#dc2626' : '#16a34a' }}
                        />
                      </Card>
                    </Col>
                    <Col xs={12} md={6}>
                      <Card size="small">
                        <Statistic
                          title={`Перерасход (≥ +${anomData.threshold_pct}%)`}
                          value={anomData.kpi.high_count}
                          valueStyle={{ color: '#ea580c' }}
                        />
                      </Card>
                    </Col>
                    <Col xs={12} md={6}>
                      <Card size="small">
                        <Statistic
                          title={`Спад (≤ −${anomData.threshold_pct}%) / 0 кВт·ч`}
                          value={`${anomData.kpi.low_count} / ${anomData.kpi.zero_count}`}
                          valueStyle={{ color: '#0284c7' }}
                        />
                      </Card>
                    </Col>
                    <Col xs={12} md={6}>
                      <Card size="small">
                        <Statistic
                          title="Итого кВт·ч (день / средн.)"
                          value={`${Number(anomData.kpi.total_target_kwh).toLocaleString('ru-RU')} / ${Number(anomData.kpi.total_avg_kwh).toLocaleString('ru-RU')}`}
                          valueStyle={{ fontSize: 16 }}
                        />
                      </Card>
                    </Col>
                  </Row>
                )}

                <Card size="small">
                  <Table
                    rowKey="cabinet_id"
                    size="small"
                    bordered
                    loading={anomLoading}
                    dataSource={anomData?.rows || []}
                    scroll={{ x: 'max-content' }}
                    pagination={{ defaultPageSize: 25, showSizeChanger: true }}
                    columns={[
                      {
                        title: 'ШУНО',
                        dataIndex: 'shuno_number',
                        width: 90,
                        align: 'center',
                        sorter: (a: any, b: any) => (a.shuno_number || 0) - (b.shuno_number || 0),
                        render: (v: number, r: any) => renderShunoLink(v, r.cabinet_id),
                      },
                      { title: 'Объект', dataIndex: 'object_name', width: 135 },
                      { title: 'Адрес', dataIndex: 'address' },
                      {
                        title: `За ${anomData?.target_date_display || 'день'} (кВт·ч)`,
                        dataIndex: 'target_kwh',
                        width: 140,
                        align: 'right',
                        sorter: (a: any, b: any) => a.target_kwh - b.target_kwh,
                        render: (v: number, r: any) =>
                          r.has_target_data ? <b>{v.toFixed(2)}</b> : <Typography.Text type="secondary">нет данных</Typography.Text>,
                      },
                      {
                        title: `Среднее за ${anomData?.baseline_days || anomBaseDays} дн.`,
                        dataIndex: 'avg_kwh',
                        width: 145,
                        align: 'right',
                        render: (v: number) => `${v.toFixed(2)} кВт·ч`,
                      },
                      {
                        title: 'Разница (кВт·ч)',
                        dataIndex: 'diff_kwh',
                        width: 130,
                        align: 'right',
                        sorter: (a: any, b: any) => a.diff_kwh - b.diff_kwh,
                        render: (v: number) => (
                          <span style={{ color: v > 0 ? '#dc2626' : v < 0 ? '#0284c7' : '#334155' }}>
                            {v > 0 ? `+${v.toFixed(2)}` : v.toFixed(2)}
                          </span>
                        ),
                      },
                      {
                        title: 'Отклонение',
                        dataIndex: 'diff_pct',
                        width: 115,
                        align: 'right',
                        sorter: (a: any, b: any) => Math.abs(a.diff_pct) - Math.abs(b.diff_pct),
                        render: (v: number) => (
                          <b style={{ color: v > 0 ? '#dc2626' : v < 0 ? '#0284c7' : '#16a34a' }}>
                            {v > 0 ? `+${v}%` : `${v}%`}
                          </b>
                        ),
                      },
                      {
                        title: 'Статус',
                        dataIndex: 'status',
                        width: 155,
                        render: (s: string) => {
                          if (s === 'high') return <Tag color="error">Перерасход</Tag>;
                          if (s === 'low') return <Tag color="warning">Спад расхода</Tag>;
                          if (s === 'zero') return <Tag color="purple">Нет расхода (0)</Tag>;
                          return <Tag color="success">Норма</Tag>;
                        },
                      },
                    ]}
                  />
                </Card>
              </Space>
            ),
          },
          {
            key: 'charts',
            label: 'Графики U / I / P по ШУНО',
            children: (
              <Card>
                <Space wrap style={{ marginBottom: 16 }}>
                  <Select
                    showSearch
                    optionFilterProp="label"
                    style={{ width: 290 }}
                    value={chartCabId}
                    onChange={setChartCabId}
                    placeholder="Выберите ШУНО"
                    options={cabinets.map((c) => ({
                      value: c.id,
                      label: `ШУНО №${c.shuno_number} — ${c.address}`,
                    }))}
                  />
                  <RangePicker
                    value={chartDates}
                    onChange={(vals) => vals && vals[0] && vals[1] && setChartDates([vals[0], vals[1]])}
                  />
                  <Button type="primary" icon={<SearchOutlined />} onClick={loadCharts} loading={chartLoading}>
                    Построить графики
                  </Button>
                </Space>

                <Row gutter={[16, 16]}>
                  <Col xs={24} lg={12}>
                    <Card size="small" title="Напряжение по фазам U1 / U2 / U3 (В)">
                      <div style={{ height: 300 }}>
                        <ResponsiveContainer width="100%" height="100%">
                          <LineChart data={chartPoints}>
                            <CartesianGrid strokeDasharray="3 3" />
                            <XAxis dataKey="time" tick={{ fontSize: 11 }} />
                            <YAxis domain={['auto', 'auto']} />
                            <Tooltip />
                            <Legend />
                            <Line type="monotone" dataKey="U1" stroke="#ef4444" dot={false} />
                            <Line type="monotone" dataKey="U2" stroke="#eab308" dot={false} />
                            <Line type="monotone" dataKey="U3" stroke="#0284c7" dot={false} />
                          </LineChart>
                        </ResponsiveContainer>
                      </div>
                    </Card>
                  </Col>
                  <Col xs={24} lg={12}>
                    <Card size="small" title="Ток по фазам I1 / I2 / I3 (А) и мощность (кВт)">
                      <div style={{ height: 300 }}>
                        <ResponsiveContainer width="100%" height="100%">
                          <LineChart data={chartPoints}>
                            <CartesianGrid strokeDasharray="3 3" />
                            <XAxis dataKey="time" tick={{ fontSize: 11 }} />
                            <YAxis />
                            <Tooltip />
                            <Legend />
                            <Line type="monotone" dataKey="I1" stroke="#dc2626" dot={false} />
                            <Line type="monotone" dataKey="I2" stroke="#16a34a" dot={false} />
                            <Line type="monotone" dataKey="I3" stroke="#2563eb" dot={false} />
                            <Line type="monotone" dataKey="PP" stroke="#9333ea" dot={false} />
                          </LineChart>
                        </ResponsiveContainer>
                      </div>
                    </Card>
                  </Col>
                </Row>
              </Card>
            ),
          },
        ]}
      />
    </div>
  );
};
