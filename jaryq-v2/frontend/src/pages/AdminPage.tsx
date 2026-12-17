import React, { useEffect, useState } from 'react';
import dayjs from 'dayjs';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  DatePicker,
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
  DeleteOutlined,
  FileExcelOutlined,
  FilePdfOutlined,
  PlusOutlined,
  PoweroffOutlined,
  ReloadOutlined,
  SaveOutlined,
  SearchOutlined,
  SyncOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { apiFetch, downloadWithAuth, hasPerm, UserInfo } from '../api';

const { RangePicker } = DatePicker;

interface Props {
  user: UserInfo;
}

const PERMISSION_LABELS: Record<string, string> = {
  cabinets_view: 'Карта: просмотр ГИС-карты и ШУНО',
  cabinets_edit: 'Карта: создание и редактирование паспортов ШУНО',
  cabinets_delete: 'Карта: удаление ШУНО из базы',
  lights_edit: 'Карта: рисование и удаление фидеров',
  control_switch: 'Управление: одиночное ВКЛ/ВЫКЛ цепей ШУНО',
  control_group: 'Управление: групповое ВКЛ/ВЫКЛ и управление группами',
  groups_schedules_view: 'Раздел «Группы и Расписания»: просмотр',
  schedules_manage: 'Раздел «Группы и Расписания»: создание и правка расписаний',
  incidents_view: 'Аварии: просмотр аварий и уведомлений',
  incidents_manage: 'Аварии: оперативное подтверждение и закрытие аварий',
  work_orders_view: 'Заявки бригад: просмотр нарядов-заявок',
  work_orders_manage: 'Заявки бригад: создание и распределение заявок',
  work_orders_execute: 'Заявки бригад: выполнение и закрытие заявок бригадой',
  maintenance_view: 'История обслуживания и Заметки: просмотр раздела',
  maintenance_edit: 'История обслуживания и Заметки: добавление и редактирование',
  maintenance_delete: 'История обслуживания: удаление записей и позиций деталей',
  reports_view: 'Отчёты и Графики: просмотр и выгрузка Excel/PDF',
  rules_manage: 'Администрирование: настройка правил и порогов диагностики',
  sensors_manage: 'Администрирование: управление датчиками видимости',
  audit_view: 'Администрирование: просмотр «Журнала действий пользователей»',
  users_manage: 'Администрирование: управление пользователями и матрицей ролей',
  settings_manage: 'Администрирование: управление системными режимами',
};

const RULE_THRESHOLD_META: Record<
  string,
  { label: string; unit: string; hint: string; step: number; hidden?: boolean; format: (v: number) => string }
> = {
  door_open: {
    label: 'Порог срабатывания',
    unit: '',
    hint: 'Срабатывает автоматически по датчику открытия двери шкафа (числовой порог не требуется).',
    step: 1,
    hidden: true,
    format: () => 'Датчик двери',
  },
  conn_lost: {
    label: 'Таймаут потери связи',
    unit: 'мин',
    hint: 'Через сколько минут без новых показаний счётчика ШУНО переходит в статус «Нет связи».',
    step: 5,
    format: (v) => `${v} мин`,
  },
  voltage_high: {
    label: 'Макс. допустимое напряжение',
    unit: 'В',
    hint: 'Авария срабатывает с относительным допуском +1.5% выше порога и закрывается с гистерезисом −1.5% ниже порога.',
    step: 1,
    format: (v) => `> ${v} В (±1.5%)`,
  },
  voltage_low: {
    label: 'Мин. допустимое напряжение',
    unit: 'В',
    hint: 'При включённом ШУНО срабатывает с допуском −1.5% ниже порога и закрывается с гистерезисом +1.5% выше порога.',
    step: 1,
    format: (v) => `< ${v} В (±1.5%)`,
  },
  current_high_on: {
    label: 'Допуск превышения тока сверх уставки',
    unit: 'А',
    hint: 'Срабатывает при превышении уставки фазы на max(порог А, +15% уставки) и удерживается с гистерезисом 50%.',
    step: 0.5,
    format: (v) => `+${v} А / +15%`,
  },
  current_low_on: {
    label: 'Мин. ток на фазе при ВКЛ',
    unit: 'А',
    hint: 'Если ШУНО включён, но ток активной фазы ниже этого порога — фиксируется «Отключён автомат».',
    step: 0.1,
    format: (v) => `< ${v} А`,
  },
  current_leak_off: {
    label: 'Порог тока при ВЫКЛ',
    unit: 'А',
    hint: 'Фиксирует нагрузку при выключенном ШУНО (с защитным окном 60 мин после утреннего ОТКЛ и за 60 мин до вечернего ВКЛ для фотореле).',
    step: 0.1,
    format: (v) => `> ${v} А`,
  },
  off_lights: {
    label: 'Мин. число не горящих светильников',
    unit: 'шт.',
    hint: 'Авария фиксируется в вечернем окне (40–180 мин после ВКЛ), если расчётно не горит столько или больше светильников.',
    step: 1,
    format: (v) => `≥ ${v} шт.`,
  },
};

export const AdminPage: React.FC<Props> = ({ user }) => {
  const [sysSettings, setSysSettings] = useState<Record<string, string>>({});
  const [users, setUsers] = useState<any[]>([]);
  const [roles, setRoles] = useState<any[]>([]);
  const [rules, setRules] = useState<any[]>([]);
  const [sensors, setSensors] = useState<any[]>([]);
  const [syncing, setSyncing] = useState(false);

  const [userModal, setUserModal] = useState(false);
  const [editingUser, setEditingUser] = useState<any>(null);
  const [userForm] = Form.useForm();

  const [ruleModal, setRuleModal] = useState(false);
  const [editingRule, setEditingRule] = useState<any>(null);
  const [ruleForm] = Form.useForm();

  const [sensorModal, setSensorModal] = useState(false);
  const [editingSensor, setEditingSensor] = useState<any>(null);
  const [sensorForm] = Form.useForm();

  // Audit log tab
  const [audDates, setAudDates] = useState<[dayjs.Dayjs, dayjs.Dayjs]>([
    dayjs().subtract(7, 'day'),
    dayjs(),
  ]);
  const [audRows, setAudRows] = useState<any[]>([]);
  const [audLoading, setAudLoading] = useState(false);

  const canUsers = hasPerm(user, 'users_manage');
  const canSettings = hasPerm(user, 'settings_manage');
  const canSensors = hasPerm(user, 'sensors_manage');
  const canRules = hasPerm(user, 'rules_manage');
  const canAudit = hasPerm(user, 'audit_view');
  const canEditCabs = hasPerm(user, 'cabinets_edit');

  // Bulk current setpoints auto-calibration modal
  const [calibModal, setCalibModal] = useState(false);
  const [calibDate, setCalibDate] = useState<dayjs.Dayjs | null>(null);
  const [calibLoading, setCalibLoading] = useState(false);
  const [calibApplying, setCalibApplying] = useState(false);
  const [calibRows, setCalibRows] = useState<any[]>([]);
  const [calibWindowInfo, setCalibWindowInfo] = useState<string>('');
  const [calibOnlyDiff, setCalibOnlyDiff] = useState(true);
  const [calibSearch, setCalibSearch] = useState('');
  const [selectedCalibKeys, setSelectedCalibKeys] = useState<React.Key[]>([]);

  // MCC Energy 6 top-level Windows services status & restart
  const [mccStatus, setMccStatus] = useState<any>(null);
  const [mccLoading, setMccLoading] = useState(false);
  const [mccRestarting, setMccRestarting] = useState(false);

  // Telegram Bot & Group config
  const [tgConfig, setTgConfig] = useState<any>(null);
  const [tgTokenInput, setTgTokenInput] = useState('');
  const [tgGroupInput, setTgGroupInput] = useState('');
  const [tgSaving, setTgSaving] = useState(false);
  const [tgTesting, setTgTesting] = useState(false);

  const loadTgConfig = async () => {
    if (!canSettings) return;
    try {
      const res = await apiFetch('/api/settings/telegram');
      setTgConfig(res);
      setTgGroupInput(res.group_chat_id || '');
    } catch {
      // ignore if lacks permission
    }
  };

  const handleSaveTgConfig = async () => {
    setTgSaving(true);
    try {
      const payload: any = { group_chat_id: tgGroupInput.trim() };
      if (tgTokenInput.trim()) {
        payload.bot_token = tgTokenInput.trim();
      }
      const res = await apiFetch('/api/settings/telegram', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      setTgConfig(res);
      setTgTokenInput('');
      if (res.last_error) {
        message.error(res.last_error);
      } else if (res.running) {
        message.success(`Telegram-бот ${res.bot_username || ''} подключён и запущен`);
      } else {
        message.success('Настройки Telegram сохранены');
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setTgSaving(false);
    }
  };

  const handleTestTg = async () => {
    setTgTesting(true);
    try {
      const res = await apiFetch('/api/settings/telegram/test', { method: 'POST' });
      if (res.ok) {
        message.success(`Тестовое сообщение отправлено (чаты: ${(res.sent_to || []).join(', ')})`);
      } else {
        message.error((res.errors || []).join('; ') || 'Не удалось отправить тестовое сообщение');
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setTgTesting(false);
    }
  };

  const loadMccStatus = async () => {
    if (!canSettings) return;
    setMccLoading(true);
    try {
      const st = await apiFetch('/api/settings/mcc-services');
      setMccStatus(st);
    } catch {
      // ignore if lacks permission
    } finally {
      setMccLoading(false);
    }
  };

  const handleRestartMccServices = async () => {
    setMccRestarting(true);
    try {
      const res = await apiFetch('/api/settings/mcc-services/restart', { method: 'POST' });
      if (res?.status) {
        setMccStatus({
          ...res.status,
          last_restart_at: res.last_restart_at,
          last_restart_reason: res.last_restart_reason,
        });
      } else {
        await loadMccStatus();
      }
      message.success(
        `Все 3 службы MCC Energy 6 перезапущены за ${res.elapsed_sec || '—'} сек. Модемы ШУНО выйдут на связь в течение 10–15 мин.`
      );
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setMccRestarting(false);
    }
  };

  const loadAll = async () => {
    try {
      const [st, us, rl, ru, sn] = await Promise.all([
        apiFetch('/api/settings'),
        apiFetch('/api/users'),
        apiFetch('/api/roles'),
        apiFetch('/api/rules'),
        apiFetch('/api/sensors/visibility'),
      ]);
      const map: Record<string, string> = {};
      st.forEach((x: any) => (map[x.key] = x.value));
      setSysSettings(map);
      setUsers(us);
      setRoles(rl);
      setRules(ru);
      setSensors(sn);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const loadAuditReport = async () => {
    setAudLoading(true);
    try {
      const p = new URLSearchParams({
        dt_from: audDates[0].format('YYYY-MM-DD'),
        dt_to: audDates[1].format('YYYY-MM-DD'),
      });
      const res = await apiFetch(`/api/reports/audit?${p.toString()}`);
      setAudRows(res.rows || []);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setAudLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
    if (canSettings) {
      loadMccStatus();
      loadTgConfig();
    }
    if (canAudit) {
      loadAuditReport();
    }
  }, []);

  const toggleSystemFlag = async (key: string, val: boolean) => {
    const next = { ...sysSettings, [key]: String(val) };
    setSysSettings(next);
    try {
      await apiFetch('/api/settings', {
        method: 'PUT',
        body: JSON.stringify({ settings: { [key]: String(val) } }),
      });
      message.success('Настройка сохранена');
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleManualSync = async () => {
    setSyncing(true);
    try {
      await apiFetch('/api/settings/sync-now', { method: 'POST' });
      message.success('Синхронизация с MS SQL ENERGY и SOAP выполнена');
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSyncing(false);
    }
  };

  const handleSaveUser = async (vals: any) => {
    try {
      if (editingUser) {
        await apiFetch(`/api/users/${editingUser.id}`, { method: 'PUT', body: JSON.stringify(vals) });
      } else {
        await apiFetch('/api/users', { method: 'POST', body: JSON.stringify(vals) });
      }
      message.success('Пользователь сохранён');
      setUserModal(false);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleDeleteUser = async (userId: number) => {
    try {
      await apiFetch(`/api/users/${userId}`, { method: 'DELETE' });
      message.success('Пользователь удалён');
      setUserModal(false);
      setEditingUser(null);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleSaveRolePerms = async (role: any) => {
    try {
      await apiFetch(`/api/roles/${role.id}/permissions`, {
        method: 'PUT',
        body: JSON.stringify({ permissions: role.permissions }),
      });
      message.success(`Права роли «${role.name}» обновлены`);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleSaveRule = async (vals: any) => {
    if (!editingRule) return;
    try {
      const emailList: string[] = Array.isArray(vals.email_recipients_list) ? vals.email_recipients_list : [];
      const payload = {
        name: vals.name,
        threshold: vals.threshold !== undefined && vals.threshold !== null ? Number(vals.threshold) : editingRule.threshold,
        severity: vals.severity || 'warning',
        is_active: !!vals.is_active,
        notify_telegram: !!vals.notify_telegram,
        notify_telegram_group: !!vals.notify_telegram_group,
        telegram_user_ids: Array.isArray(vals.telegram_user_ids) ? vals.telegram_user_ids.map(Number) : [],
        notify_email: !!vals.notify_email,
        email_recipients: emailList.map((x) => String(x).trim()).filter(Boolean).join(', '),
      };
      await apiFetch(`/api/rules/${editingRule.id}`, { method: 'PUT', body: JSON.stringify(payload) });
      message.success('Правило обновлено');
      setRuleModal(false);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const loadCalibrationPreview = async (dt?: dayjs.Dayjs | null) => {
    setCalibLoading(true);
    try {
      const qs = dt ? `?target_date=${dt.format('YYYY-MM-DD')}` : '';
      const res = await apiFetch(`/api/cabinets/calibrate-amps/preview${qs}`);
      const list = res.rows || [];
      setCalibRows(list);
      if (res.target_date && !dt) {
        setCalibDate(dayjs(res.target_date));
      }
      setCalibWindowInfo(`${res.window_start} — ${res.window_end} (ВКЛ по расписанию: ${res.on_time})`);
      const autoSelected = list
        .filter((r: any) => r.category !== 'ok' && !r.has_breaker_alarm)
        .map((r: any) => r.cabinet_id);
      setSelectedCalibKeys(autoSelected);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setCalibLoading(false);
    }
  };

  const handleApplyCalibration = async () => {
    const selectedSet = new Set(selectedCalibKeys.map(Number));
    const items = calibRows
      .filter((r) => selectedSet.has(r.cabinet_id))
      .map((r) => ({
        cabinet_id: r.cabinet_id,
        ph1_amp: r.new_ph1_amp,
        ph2_amp: r.new_ph2_amp,
        ph3_amp: r.new_ph3_amp,
      }));
    if (!items.length) {
      message.warning('Отметьте хотя бы один ШУНО для применения уставок');
      return;
    }
    setCalibApplying(true);
    try {
      const res = await apiFetch('/api/cabinets/calibrate-amps/apply', {
        method: 'POST',
        body: JSON.stringify({
          items,
          target_date: calibDate ? calibDate.format('YYYY-MM-DD') : undefined,
        }),
      });
      message.success(
        `Обновлены уставки для ${res.updated} ШУНО (закрыто устаревших аварий off_lights: ${res.resolved_incidents})`
      );
      loadCalibrationPreview(calibDate);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setCalibApplying(false);
    }
  };

  const filteredCalibRows = calibRows.filter((r) => {
    if (calibOnlyDiff && r.category === 'ok') return false;
    const q = calibSearch.trim().toLowerCase();
    if (!q) return true;
    return `${r.shuno_number} ${r.object_name || ''} ${r.address || ''}`.toLowerCase().includes(q);
  });

  const handleSaveSensor = async (vals: any) => {
    try {
      if (editingSensor) {
        await apiFetch(`/api/sensors/visibility/${editingSensor.id}`, {
          method: 'PUT',
          body: JSON.stringify(vals),
        });
      } else {
        await apiFetch('/api/sensors/visibility', {
          method: 'POST',
          body: JSON.stringify(vals),
        });
      }
      message.success('Датчик видимости сохранён');
      setSensorModal(false);
      loadAll();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  return (
    <div style={{ padding: 16 }}>
      <Tabs
        items={[
          ...(canSettings
            ? [
                {
                  key: 'system',
                  label: 'Режимы работы и синхронизация',
                  children: (
              <Space direction="vertical" size={16} style={{ width: '100%' }}>
              <Card
                title="Системные режимы и параллельный запуск"
                extra={
                  <Button type="primary" icon={<SyncOutlined spin={syncing} />} onClick={handleManualSync}>
                    Синхронизировать сейчас
                  </Button>
                }
              >
                <Space direction="vertical" size={16} style={{ width: '100%' }}>
                  <Row align="middle" justify="space-between">
                    <Col>
                      <b>Уведомления в Telegram-бот</b>
                      <div style={{ fontSize: 12, color: '#64748b' }}>
                        Отправлять оповещения об авариях и заявках в Telegram-группу и привязанным сотрудникам
                      </div>
                    </Col>
                    <Col>
                      <Switch
                        disabled={!canSettings}
                        checked={sysSettings.telegram_enabled === 'true'}
                        onChange={(v) => toggleSystemFlag('telegram_enabled', v)}
                      />
                    </Col>
                  </Row>

                  {canSettings && (
                    <div
                      style={{
                        background: '#f8fafc',
                        border: '1px solid #e2e8f0',
                        borderRadius: 8,
                        padding: 12,
                      }}
                    >
                      <Space direction="vertical" size={10} style={{ width: '100%' }}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                          <b>Подключение Telegram-бота и группы</b>
                          <Space size={6}>
                            {tgConfig?.running ? (
                              <Tag color="success">Бот активен {tgConfig.bot_username || ''}</Tag>
                            ) : tgConfig?.token_set ? (
                              <Tag color="warning">Бот остановлен</Tag>
                            ) : (
                              <Tag>Бот не подключён</Tag>
                            )}
                          </Space>
                        </div>

                        {tgConfig?.last_error && (
                          <Alert type="error" showIcon message={tgConfig.last_error} />
                        )}

                        <Row gutter={[10, 10]}>
                          <Col xs={24} md={12}>
                            <div style={{ fontSize: 12, color: '#475569', marginBottom: 4 }}>
                              Токен бота (от @BotFather)
                            </div>
                            <Input.Password
                              value={tgTokenInput}
                              onChange={(e) => setTgTokenInput(e.target.value)}
                              placeholder={
                                tgConfig?.token_set
                                  ? 'Токен сохранён — введите новый, чтобы заменить'
                                  : '123456789:ABCdef...'
                              }
                              autoComplete="new-password"
                            />
                          </Col>
                          <Col xs={24} md={12}>
                            <div style={{ fontSize: 12, color: '#475569', marginBottom: 4 }}>
                              ID Telegram-группы (можно несколько через запятую)
                            </div>
                            <Input
                              value={tgGroupInput}
                              onChange={(e) => setTgGroupInput(e.target.value)}
                              placeholder="Например: -1001234567890"
                            />
                          </Col>
                        </Row>

                        <div style={{ fontSize: 12, color: '#64748b' }}>
                          Подсказка: сохраните токен бота, добавьте бота в нужную Telegram-группу и напишите в группе команду <b>/id</b> — бот пришлёт ID этой группы.
                        </div>

                        <Space wrap>
                          <Button type="primary" loading={tgSaving} onClick={handleSaveTgConfig}>
                            Сохранить и подключить
                          </Button>
                          <Button loading={tgTesting} disabled={!tgConfig?.running} onClick={handleTestTg}>
                            Отправить тест
                          </Button>
                        </Space>
                      </Space>
                    </div>
                  )}

                  <Row align="middle" justify="space-between">
                    <Col>
                      <b>Резервная Email-рассылка об авариях</b>
                      <div style={{ fontSize: 12, color: '#64748b' }}>
                        Отправлять оповещения об авариях на указанные адреса электронной почты
                      </div>
                    </Col>
                    <Col>
                      <Switch
                        disabled={!canSettings}
                        checked={sysSettings.email_enabled === 'true'}
                        onChange={(v) => toggleSystemFlag('email_enabled', v)}
                      />
                    </Col>
                  </Row>

                  <Row align="middle" justify="space-between">
                    <Col>
                      <b>Подстраховка расписанием Jaryq v2 — для ШУНО в режиме «Управление командой (УК)»</b>
                      <div style={{ fontSize: 12, color: '#64748b' }}>
                        При получении CTLMODE=0 команда не отправляется сразу. ШУНО в режиме «УК» переключаются строго 1 раз в сутки: ВКЛ после «Расписание MCC: ВКЛ + 3 мин», ВЫКЛ после «Расписание MCC: ВЫКЛ + 3 мин».
                      </div>
                    </Col>
                    <Col>
                      <Switch
                        disabled={!canSettings}
                        checked={sysSettings.manual_fallback_enabled === 'true'}
                        onChange={(v) => toggleSystemFlag('manual_fallback_enabled', v)}
                      />
                    </Col>
                  </Row>

                  <Row align="middle" justify="space-between">
                    <Col>
                      <b>Автоматическое выполнение индивидуальных расписаний Jaryq v2</b>
                      <div style={{ fontSize: 12, color: '#64748b' }}>
                        Включайте, когда отдельные ШУНО/группы переведены с MCC Energy 6 на собственное расписание
                      </div>
                    </Col>
                    <Col>
                      <Switch
                        disabled={!canSettings}
                        checked={sysSettings.custom_schedules_enabled === 'true'}
                        onChange={(v) => toggleSystemFlag('custom_schedules_enabled', v)}
                      />
                    </Col>
                  </Row>
                </Space>
              </Card>

              <Card
                title="Службы верхнего уровня MCC Energy 6 (OlympSMService / OlympISService / OlympWAService)"
                extra={
                  <Space wrap>
                    <Button icon={<ReloadOutlined spin={mccLoading} />} onClick={loadMccStatus}>
                      Обновить статус
                    </Button>
                    <Popconfirm
                      title="Перезапустить все 3 службы MCC Energy 6?"
                      description="Каскадный перезапуск займёт ~30–40 секунд. Все модемы EET2.04 переподключатся в течение 10–15 минут."
                      okText="Да, перезапустить"
                      okButtonProps={{ danger: true }}
                      cancelText="Отмена"
                      onConfirm={handleRestartMccServices}
                    >
                      <Button danger type="primary" icon={<PoweroffOutlined />} loading={mccRestarting}>
                        Перезапустить службы MCC Energy 6
                      </Button>
                    </Popconfirm>
                  </Space>
                }
              >
                <Space direction="vertical" size={14} style={{ width: '100%' }}>
                  {mccStatus && (
                    <>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                        <Tag color={mccStatus.healthy ? 'success' : 'error'}>
                          {mccStatus.healthy ? 'Все службы и порты в норме' : 'Обнаружена проблема со службами/портами'}
                        </Tag>
                        <Tag color={mccStatus.port_1280_open ? 'blue' : 'error'}>
                          Порт ядра 1280: {mccStatus.port_1280_open ? 'открыт' : 'закрыт'}
                        </Tag>
                        <Tag color={mccStatus.port_1081_open ? 'blue' : 'error'}>
                          SOAP 1081: {mccStatus.port_1081_open ? 'открыт' : 'закрыт'}
                        </Tag>
                        <Tag color={(mccStatus.iss_log_size_gb || 0) >= 2.8 ? 'warning' : 'default'}>
                          Текущий лог ISS: {mccStatus.iss_log_size_gb ?? 0} ГБ ({mccStatus.iss_log_name || '—'})
                        </Tag>
                        {mccStatus.iss_worker ? (
                          <Tag color="geekblue">
                            Рабочий процесс iss.exe: PID {mccStatus.iss_worker.pid} · {mccStatus.iss_worker.mem_mb} МБ · аптайм {mccStatus.iss_worker.uptime_hours} ч
                          </Tag>
                        ) : (
                          <Tag color="error">Рабочий процесс iss.exe НЕ ЗАПУЩЕН</Tag>
                        )}
                      </div>

                      <Table
                        rowKey="name"
                        size="small"
                        pagination={false}
                        dataSource={mccStatus.services || []}
                        scroll={{ x: 'max-content' }}
                        columns={[
                          { title: 'Служба Windows', dataIndex: 'name', width: 170, render: (v: string) => <b>{v}</b> },
                          { title: 'Описание', dataIndex: 'display_name' },
                          {
                            title: 'Статус',
                            dataIndex: 'status',
                            width: 110,
                            render: (s: string) => (
                              <Tag color={s === 'Running' ? 'success' : 'error'}>{s}</Tag>
                            ),
                          },
                          { title: 'PID', dataIndex: 'pid', width: 85, render: (v: any) => v || '—' },
                          {
                            title: 'Память',
                            dataIndex: 'mem_mb',
                            width: 105,
                            render: (v: any) => (v != null ? `${v} МБ` : '—'),
                          },
                          { title: 'Запущена', dataIndex: 'started_at', width: 165 },
                          {
                            title: 'Аптайм',
                            dataIndex: 'uptime_hours',
                            width: 100,
                            render: (v: number) => `${v || 0} ч`,
                          },
                        ]}
                      />

                      {mccStatus.last_restart_at && (
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          Последний перезапуск из Jaryq v2: <b>{mccStatus.last_restart_at}</b> — {mccStatus.last_restart_reason}
                        </Typography.Text>
                      )}
                    </>
                  )}

                  <Row align="middle" justify="space-between">
                    <Col>
                      <b>Авто-восстановление служб MCC Energy 6 при зависании опроса (Watchdog)</b>
                      <div style={{ fontSize: 12, color: '#64748b' }}>
                        Если в MS SQL [ENERGY] более 25 минут нет новых показаний и контроллеры ушли с связи (или упала одна из служб / iss.exe), Jaryq v2 автоматически выполнит каскадный перезапуск всех 3 служб и пришлёт уведомление в Telegram.
                      </div>
                    </Col>
                    <Col>
                      <Switch
                        disabled={!canSettings}
                        checked={(sysSettings.mcc_watchdog_enabled ?? 'true') !== 'false'}
                        onChange={(v) => toggleSystemFlag('mcc_watchdog_enabled', v)}
                      />
                    </Col>
                  </Row>

                  <Row align="middle" justify="space-between">
                    <Col>
                      <b>Профилактический дневной перезапуск (защита от 32-битного лимита 4 ГБ)</b>
                      <div style={{ fontSize: 12, color: '#64748b' }}>
                        Выполняется только днём (12:30–14:30, когда освещение выключено), если аптайм служб превысил 5 суток или размер лога ISS достиг 3.0 ГБ, с автоочисткой закрытых логов старше 14 дней.
                      </div>
                    </Col>
                    <Col>
                      <Switch
                        disabled={!canSettings}
                        checked={(sysSettings.mcc_preventive_restart_enabled ?? 'true') !== 'false'}
                        onChange={(v) => toggleSystemFlag('mcc_preventive_restart_enabled', v)}
                      />
                    </Col>
                  </Row>
                </Space>
              </Card>
              </Space>
            ),
          },
              ]
            : []),
          ...(canUsers
            ? [
                {
                  key: 'users',
                  label: 'Пользователи и Telegram ID',
                  children: (
              <Card
                title="Учётные записи сотрудников"
                extra={
                  canUsers && (
                    <Button
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={() => {
                        setEditingUser(null);
                        userForm.resetFields();
                        userForm.setFieldsValue({ timezone: '+05', is_active: true, role_id: roles[1]?.id || 1 });
                        setUserModal(true);
                      }}
                    >
                      Добавить пользователя
                    </Button>
                  )
                }
              >
                <Table
                  rowKey="id"
                  size="small"
                  dataSource={users}
                  scroll={{ x: 'max-content' }}
                  columns={[
                    { title: 'ФИО', dataIndex: 'full_name' },
                    { title: 'Логин', dataIndex: 'email' },
                    {
                      title: 'Роль',
                      dataIndex: 'role_name',
                      render: (v) => <Tag color="blue">{v}</Tag>,
                    },
                    {
                      title: 'Email',
                      dataIndex: 'notify_email',
                      render: (v) => (v ? <span>{v}</span> : <span style={{ color: '#94a3b8' }}>не указан</span>),
                    },
                    {
                      title: 'Telegram ID',
                      dataIndex: 'telegram_id',
                      render: (v) => (v ? <code>{v}</code> : <span style={{ color: '#94a3b8' }}>не привязан</span>),
                    },
                    {
                      title: 'Статус',
                      dataIndex: 'is_active',
                      render: (a) => (a ? <Tag color="success">Активен</Tag> : <Tag>Отключён</Tag>),
                    },
                    {
                      title: 'Действие',
                      render: (_, r: any) =>
                        canUsers && (
                          <Space size={6}>
                            <Button
                              size="small"
                              onClick={() => {
                                setEditingUser(r);
                                userForm.setFieldsValue({ ...r, password: '' });
                                setUserModal(true);
                              }}
                            >
                              Изменить
                            </Button>
                            {r.id !== user.id && (
                              <Popconfirm
                                title={`Удалить пользователя ${r.email}?`}
                                description="История действий и обслуживания сохранится."
                                okText="Удалить"
                                okButtonProps={{ danger: true }}
                                cancelText="Отмена"
                                onConfirm={() => handleDeleteUser(r.id)}
                              >
                                <Button size="small" danger icon={<DeleteOutlined />} title="Удалить пользователя" />
                              </Popconfirm>
                            )}
                          </Space>
                        ),
                    },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'roles',
            label: 'Матрица прав ролей',
            children: (
              <Row gutter={[16, 16]}>
                {roles.map((role) => (
                  <Col xs={24} md={12} key={role.id}>
                    <Card
                      size="small"
                      title={`${role.name} (${role.code})`}
                      extra={
                        role.code !== 'admin' &&
                        canUsers && (
                          <Button
                            size="small"
                            type="primary"
                            icon={<SaveOutlined />}
                            onClick={() => handleSaveRolePerms(role)}
                          >
                            Сохранить
                          </Button>
                        )
                      }
                    >
                      <Space direction="vertical" size={6} style={{ width: '100%' }}>
                        {Object.entries(PERMISSION_LABELS).map(([permKey, label]) => (
                          <Checkbox
                            key={permKey}
                            disabled={role.code === 'admin' || !canUsers}
                            checked={Boolean(role.permissions?.[permKey])}
                            onChange={(e) => {
                              setRoles((prev) =>
                                prev.map((r) =>
                                  r.id === role.id
                                    ? {
                                        ...r,
                                        permissions: { ...r.permissions, [permKey]: e.target.checked },
                                      }
                                    : r
                                )
                              );
                            }}
                          >
                            {label}
                          </Checkbox>
                        ))}
                      </Space>
                    </Card>
                  </Col>
                ))}
              </Row>
            ),
          },
              ]
            : []),
          ...(canRules
            ? [
                {
                  key: 'rules',
                  label: 'Правила диагностики аварий',
                  children: (
              <Card
                title="Настройка порогов срабатывания и каналов оповещения"
                extra={
                  canEditCabs && (
                    <Button
                      type="primary"
                      icon={<ThunderboltOutlined />}
                      onClick={() => {
                        setCalibModal(true);
                        loadCalibrationPreview(calibDate);
                      }}
                    >
                      Автокалибровка уставок токов ШУНО
                    </Button>
                  )
                }
              >
                <Table
                  rowKey="id"
                  size="small"
                  dataSource={rules}
                  scroll={{ x: 'max-content' }}
                  columns={[
                    { title: 'Код', dataIndex: 'code', width: 150 },
                    { title: 'Наименование правила', dataIndex: 'name' },
                    {
                      title: 'Условие / Порог',
                      dataIndex: 'threshold',
                      width: 155,
                      render: (v: number, r: any) => {
                        const meta = RULE_THRESHOLD_META[r.rule_type || r.code];
                        return meta ? <b>{meta.format(v)}</b> : v;
                      },
                    },
                    {
                      title: 'Важность',
                      dataIndex: 'severity',
                      width: 115,
                      render: (s) => (
                        <Tag color={s === 'critical' ? 'error' : 'warning'}>
                          {s === 'critical' ? 'Критическая' : 'Предупр.'}
                        </Tag>
                      ),
                    },
                    {
                      title: 'Оповещения',
                      render: (_, r: any) => {
                        const tgCnt = Array.isArray(r.telegram_user_ids) ? r.telegram_user_ids.length : 0;
                        const emCnt = (r.email_recipients || '')
                          .split(',')
                          .map((x: string) => x.trim())
                          .filter(Boolean).length;
                        return (
                          <Space size={4} wrap>
                            {r.notify_telegram_group && <Tag color="blue">ТГ группа</Tag>}
                            {r.notify_telegram && (
                              <Tag color={tgCnt > 0 ? 'cyan' : 'default'}>
                                Telegram ({tgCnt})
                              </Tag>
                            )}
                            {r.notify_email && (
                              <Tag color={emCnt > 0 ? 'purple' : 'default'}>
                                Email ({emCnt})
                              </Tag>
                            )}
                          </Space>
                        );
                      },
                    },
                    {
                      title: 'Активно',
                      dataIndex: 'is_active',
                      render: (a) => (a ? <Tag color="success">ВКЛ</Tag> : <Tag>ВЫКЛ</Tag>),
                    },
                    {
                      title: 'Изменить',
                      render: (_, r: any) =>
                        canRules && (
                          <Button
                            size="small"
                            onClick={() => {
                              setEditingRule(r);
                              const emList = (r.email_recipients || '')
                                .split(',')
                                .map((x: string) => x.trim())
                                .filter(Boolean);
                              ruleForm.setFieldsValue({
                                ...r,
                                notify_telegram_group:
                                  r.notify_telegram_group !== undefined ? r.notify_telegram_group : true,
                                telegram_user_ids: Array.isArray(r.telegram_user_ids) ? r.telegram_user_ids : [],
                                email_recipients_list: emList,
                              });
                              setRuleModal(true);
                            }}
                          >
                            Настроить
                          </Button>
                        ),
                    },
                  ]}
                />
              </Card>
            ),
          },
              ]
            : []),
          ...(canSensors
            ? [
                {
                  key: 'visibility',
                  label: 'Датчики видимости (API интеграции)',
                  children: (
              <Card
                title="Реестр датчиков видимости и метеопостов"
                extra={
                  canSensors && (
                    <Button
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={() => {
                        setEditingSensor(null);
                        sensorForm.resetFields();
                        sensorForm.setFieldsValue({
                          lat: 51.233175,
                          lon: 51.417403,
                          threshold_km: 5.0,
                          is_active: true,
                        });
                        setSensorModal(true);
                      }}
                    >
                      Добавить датчик
                    </Button>
                  )
                }
              >
                <Alert
                  type="success"
                  showIcon
                  style={{ marginBottom: 14 }}
                  message="Готовый REST-протокол для интеграции оборудования"
                  description={
                    <div>
                      Любой контроллер или метеостанция может передавать показания POST-запросом на{' '}
                      <code>POST /api/integrations/visibility</code> с заголовком <code>X-API-Key: &lt;ключ_датчика&gt;</code> и телом{' '}
                      <code>{`{"sensor_code": "VIS-01", "visibility_km": 12.4, "temperature_c": -5.2}`}</code>.
                    </div>
                  }
                />
                <Table
                  rowKey="id"
                  size="small"
                  dataSource={sensors}
                  scroll={{ x: 'max-content' }}
                  columns={[
                    { title: 'Код', dataIndex: 'code', width: 100 },
                    { title: 'Наименование', dataIndex: 'name' },
                    { title: 'Расположение', dataIndex: 'location_desc' },
                    {
                      title: 'Текущая видимость',
                      render: (_, r: any) =>
                        r.visibility_km !== null ? <b>{r.visibility_km} км</b> : 'Ожидание данных',
                    },
                    {
                      title: 'X-API-Key',
                      dataIndex: 'api_key',
                      render: (k) =>
                        k ? (
                          <Typography.Text copyable code>
                            {k}
                          </Typography.Text>
                        ) : (
                          <Typography.Text type="secondary">скрыт</Typography.Text>
                        ),
                    },
                    {
                      title: 'Статус',
                      dataIndex: 'status',
                      render: (s) => <Tag color={s === 'online' ? 'success' : 'default'}>{s}</Tag>,
                    },
                    {
                      title: 'Действие',
                      render: (_, r: any) =>
                        canSensors && (
                          <Button
                            size="small"
                            onClick={() => {
                              setEditingSensor(r);
                              sensorForm.setFieldsValue(r);
                              setSensorModal(true);
                            }}
                          >
                            Изменить
                          </Button>
                        ),
                    },
                  ]}
                />
              </Card>
            ),
          },
              ]
            : []),
          ...(canAudit
            ? [
                {
                  key: 'audit_log',
                  label: 'Журнал действий пользователей',
                  children: (
              <Card>
                <Space wrap style={{ marginBottom: 16 }}>
                  <RangePicker
                    value={audDates}
                    onChange={(vals) => vals && vals[0] && vals[1] && setAudDates([vals[0], vals[1]])}
                  />
                  <Button type="primary" icon={<SearchOutlined />} onClick={loadAuditReport} loading={audLoading}>
                    Показать
                  </Button>
                  <Button
                    icon={<FileExcelOutlined />}
                    onClick={() =>
                      downloadWithAuth(
                        `/api/reports/audit?dt_from=${audDates[0].format('YYYY-MM-DD')}&dt_to=${audDates[1].format('YYYY-MM-DD')}&export=xlsx`
                      ).catch((e) => message.error(e.message))
                    }
                  >
                    Excel
                  </Button>
                  <Button
                    icon={<FilePdfOutlined />}
                    onClick={() =>
                      downloadWithAuth(
                        `/api/reports/audit?dt_from=${audDates[0].format('YYYY-MM-DD')}&dt_to=${audDates[1].format('YYYY-MM-DD')}&export=pdf`
                      ).catch((e) => message.error(e.message))
                    }
                  >
                    PDF
                  </Button>
                </Space>
                <Table
                  rowKey="id"
                  size="small"
                  loading={audLoading}
                  dataSource={audRows}
                  scroll={{ x: 750 }}
                  columns={[
                    { title: 'Время', dataIndex: 'time', width: 170 },
                    { title: 'Пользователь', dataIndex: 'user_email', width: 210 },
                    { title: 'IP-адрес', dataIndex: 'ip_address', width: 140 },
                    { title: 'Действие', dataIndex: 'action' },
                    { title: 'Объект', render: (_, r: any) => `${r.entity_type} ${r.entity_id}` },
                  ]}
                />
              </Card>
            ),
          },
              ]
            : []),
        ]}
      />

      {/* User Modal */}
      <Modal
        title={editingUser ? 'Редактирование пользователя' : 'Новый пользователь'}
        open={userModal}
        onCancel={() => setUserModal(false)}
        footer={
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              {editingUser && editingUser.id !== user.id && (
                <Popconfirm
                  title={`Удалить пользователя ${editingUser.email}?`}
                  description="История действий и обслуживания сохранится."
                  okText="Удалить"
                  okButtonProps={{ danger: true }}
                  cancelText="Отмена"
                  onConfirm={() => handleDeleteUser(editingUser.id)}
                >
                  <Button danger icon={<DeleteOutlined />}>
                    Удалить пользователя
                  </Button>
                </Popconfirm>
              )}
            </div>
            <Space>
              <Button onClick={() => setUserModal(false)}>Отмена</Button>
              <Button type="primary" onClick={() => userForm.submit()}>
                Сохранить
              </Button>
            </Space>
          </div>
        }
      >
        <Form form={userForm} layout="vertical" onFinish={handleSaveUser} autoComplete="off">
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="email" label="Логин" rules={[{ required: true }]}>
                <Input autoComplete="off" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item
                name="password"
                label={editingUser ? 'Новый пароль (оставьте пустым)' : 'Пароль (мин. 8 символов)'}
                rules={
                  editingUser
                    ? [{ min: 8, message: 'Пароль должен содержать минимум 8 символов' }]
                    : [
                        { required: true, message: 'Введите пароль' },
                        { min: 8, message: 'Пароль должен содержать минимум 8 символов' },
                      ]
                }
              >
                <Input.Password autoComplete="new-password" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="last_name" label="Фамилия">
                <Input />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="first_name" label="Имя">
                <Input />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="middle_name" label="Отчество">
                <Input />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="role_id" label="Роль" rules={[{ required: true }]}>
                <Select options={roles.map((r) => ({ value: r.id, label: r.name }))} />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="telegram_id" label="Telegram ID (из команды /id в боте)">
                <InputNumber style={{ width: '100%' }} placeholder="Например: 123456789" />
              </Form.Item>
            </Col>
            <Col span={24}>
              <Form.Item name="notify_email" label="Email для уведомлений">
                <Input placeholder="Например: disp@oraljaryq.kz" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="is_active" label="Учётная запись активна" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>

      {/* Rule Modal */}
      <Modal
        title="Настройка правила диагностики"
        open={ruleModal}
        onCancel={() => setRuleModal(false)}
        onOk={() => ruleForm.submit()}
        width={560}
      >
        {(() => {
          const meta = RULE_THRESHOLD_META[editingRule?.rule_type || editingRule?.code || ''];
          const tgUserOptions = users
            .filter((u) => u.is_active && u.telegram_id)
            .map((u) => ({
              value: u.id,
              label: `${u.full_name} (${u.role_name}) — ID ${u.telegram_id}`,
            }));
          const emailUserOptions = users
            .filter((u) => u.is_active && (u.notify_email || '').trim())
            .map((u) => ({
              value: (u.notify_email || '').trim(),
              label: `${u.full_name} (${u.notify_email})`,
            }));
          return (
            <Form form={ruleForm} layout="vertical" onFinish={handleSaveRule}>
              <Form.Item name="name" label="Название события" rules={[{ required: true }]}>
                <Input />
              </Form.Item>
              <Row gutter={12}>
                <Col span={meta?.hidden ? 24 : 12}>
                  {meta?.hidden ? (
                    <Alert
                      type="info"
                      showIcon
                      style={{ marginBottom: 16 }}
                      message={meta.hint}
                    />
                  ) : (
                    <Form.Item
                      name="threshold"
                      label={meta ? meta.label : 'Порог срабатывания'}
                      extra={meta ? <span style={{ fontSize: 12 }}>{meta.hint}</span> : undefined}
                    >
                      <InputNumber
                        style={{ width: '100%' }}
                        step={meta?.step || 0.1}
                        addonAfter={meta?.unit || undefined}
                      />
                    </Form.Item>
                  )}
                </Col>
                <Col span={meta?.hidden ? 24 : 12}>
                  <Form.Item name="severity" label="Важность">
                    <Select
                      options={[
                        { value: 'warning', label: 'Предупреждение' },
                        { value: 'critical', label: 'Критическая авария' },
                      ]}
                    />
                  </Form.Item>
                </Col>
              </Row>

              <Form.Item
                name="telegram_user_ids"
                label="Получатели Telegram (личные сообщения)"
                extra={
                  <span style={{ fontSize: 12 }}>
                    Отправляется строго выбранным сотрудникам (у которых привязан Telegram ID). Если список пуст — личные сообщения не отправляются.
                  </span>
                }
              >
                <Select
                  mode="multiple"
                  allowClear
                  placeholder="Выберите получателей Telegram..."
                  options={tgUserOptions}
                  notFoundContent="Нет пользователей с привязанным Telegram ID"
                />
              </Form.Item>

              <Form.Item
                name="email_recipients_list"
                label="Получатели Email"
                extra={
                  <span style={{ fontSize: 12 }}>
                    Выберите сотрудников (у которых заполнен Email в профиле) или введите адрес вручную. Если список пуст — письма не отправляются.
                  </span>
                }
              >
                <Select
                  mode="tags"
                  allowClear
                  placeholder="Выберите пользователей или введите email..."
                  options={emailUserOptions}
                  tokenSeparators={[',', ';', ' ']}
                />
              </Form.Item>

              <Space size={16} wrap>
                <Form.Item name="is_active" valuePropName="checked" noStyle>
                  <Checkbox>Правило включено</Checkbox>
                </Form.Item>
                <Form.Item name="notify_telegram" valuePropName="checked" noStyle>
                  <Checkbox>Telegram</Checkbox>
                </Form.Item>
                <Form.Item name="notify_telegram_group" valuePropName="checked" noStyle>
                  <Checkbox>ТГ группа</Checkbox>
                </Form.Item>
                <Form.Item name="notify_email" valuePropName="checked" noStyle>
                  <Checkbox>Email</Checkbox>
                </Form.Item>
              </Space>
            </Form>
          );
        })()}
      </Modal>

      {/* Visibility Sensor Modal */}
      <Modal
        title={editingSensor ? 'Редактирование датчика видимости' : 'Новый датчик видимости'}
        open={sensorModal}
        onCancel={() => setSensorModal(false)}
        onOk={() => sensorForm.submit()}
      >
        <Form form={sensorForm} layout="vertical" onFinish={handleSaveSensor}>
          <Row gutter={12}>
            <Col span={8}>
              <Form.Item name="code" label="Код (ID)" rules={[{ required: true }]}>
                <Input placeholder="VIS-05" />
              </Form.Item>
            </Col>
            <Col span={16}>
              <Form.Item name="name" label="Наименование" rules={[{ required: true }]}>
                <Input placeholder="Метеопост аэропорт" />
              </Form.Item>
            </Col>
            <Col span={24}>
              <Form.Item name="location_desc" label="Описание места установки">
                <Input />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="lat" label="Широта">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="lon" label="Долгота">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="threshold_km" label="Порог тумана (км)">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="is_active" label="Активен" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>

      {/* Bulk Current Setpoints Auto-Calibration Modal */}
      <Modal
        title="Автокалибровка уставок фазных токов ШУНО (окно 100% мощности: 40–180 мин после ВКЛ)"
        open={calibModal}
        onCancel={() => setCalibModal(false)}
        width={980}
        okText={`Применить уставки к выбранным (${selectedCalibKeys.length})`}
        cancelText="Закрыть"
        confirmLoading={calibApplying}
        onOk={handleApplyCalibration}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message={`Эталонное окно 100% мощности (до ночного диммирования): ${calibWindowInfo || 'загрузка...'}`}
            description="Средние фазные токи рассчитываются строго по архиву включённых ШУНО через 40–180 минут после вечернего включения. ШУНО с активной аварией «Отключён автомат» автоматически сняты с выбора."
          />
          <Space wrap style={{ width: '100%', justifyContent: 'space-between' }}>
            <Space wrap>
              <DatePicker
                value={calibDate}
                allowClear={false}
                format="DD.MM.YYYY"
                onChange={(d) => {
                  setCalibDate(d);
                  if (d) loadCalibrationPreview(d);
                }}
              />
              <Button
                type={calibOnlyDiff ? 'primary' : 'default'}
                ghost={calibOnlyDiff}
                onClick={() => setCalibOnlyDiff((v) => !v)}
              >
                {calibOnlyDiff
                  ? `Требуют калибровки (${calibRows.filter((r) => r.category !== 'ok').length})`
                  : `Все ШУНО (${calibRows.length})`}
              </Button>
              <Input.Search
                allowClear
                style={{ width: 250 }}
                placeholder="Поиск: № ШУНО, адрес..."
                value={calibSearch}
                onChange={(e) => setCalibSearch(e.target.value)}
              />
            </Space>
            <Button icon={<SyncOutlined spin={calibLoading} />} onClick={() => loadCalibrationPreview(calibDate)}>
              Пересчитать
            </Button>
          </Space>

          <Table
            rowKey="cabinet_id"
            size="small"
            loading={calibLoading}
            dataSource={filteredCalibRows}
            pagination={{ defaultPageSize: 15, showSizeChanger: true }}
            scroll={{ x: 860 }}
            rowSelection={{
              selectedRowKeys: selectedCalibKeys,
              onChange: (keys) => setSelectedCalibKeys(keys),
            }}
            columns={[
              {
                title: 'ШУНО',
                width: 150,
                render: (_, r: any) => (
                  <div>
                    <b>№{r.shuno_number}</b>{' '}
                    {r.object_name && <Tag color="blue" style={{ marginInlineEnd: 0 }}>{r.object_name}</Tag>}
                    <div style={{ fontSize: 11, color: '#64748b' }}>{r.address}</div>
                  </div>
                ),
              },
              {
                title: 'Свет.',
                dataIndex: 'light_count',
                width: 65,
                align: 'center',
              },
              {
                title: 'Текущие уставки (А)',
                width: 195,
                render: (_, r: any) => (
                  <span>
                    {r.old_ph1_amp} / {r.old_ph2_amp} / {r.old_ph3_amp}{' '}
                    <Typography.Text type="secondary">(Σ {r.old_sum})</Typography.Text>
                  </span>
                ),
              },
              {
                title: 'Замер 100% окна (А)',
                width: 205,
                render: (_, r: any) => (
                  <span>
                    <b>{r.new_ph1_amp} / {r.new_ph2_amp} / {r.new_ph3_amp}</b>{' '}
                    <Tag color="geekblue" style={{ marginInlineEnd: 0 }}>Σ {r.new_sum}</Tag>
                  </span>
                ),
              },
              {
                title: 'Разница Σ',
                dataIndex: 'diff_pct',
                width: 95,
                align: 'center',
                sorter: (a: any, b: any) => Math.abs(a.diff_pct) - Math.abs(b.diff_pct),
                render: (v: number, r: any) =>
                  r.old_sum <= 0.1 ? (
                    <Tag color="warning">было 0 А</Tag>
                  ) : (
                    <span style={{ color: Math.abs(v) > 15 ? '#dc2626' : '#334155', fontWeight: 600 }}>
                      {v > 0 ? `+${v}%` : `${v}%`}
                    </span>
                  ),
              },
              {
                title: 'Диагноз',
                width: 165,
                render: (_, r: any) => (
                  <Space size={4} wrap>
                    {r.has_breaker_alarm && <Tag color="error">Отключён автомат</Tag>}
                    {r.category === 'zero' && <Tag color="warning">Нулевые уставки</Tag>}
                    {r.category === 'swapped' && <Tag color="purple">Перекинуты фазы</Tag>}
                    {r.category === 'outdated' && <Tag color="volcano">Устарели (&gt;15%)</Tag>}
                    {r.category === 'ok' && <Tag color="success">В норме</Tag>}
                  </Space>
                ),
              },
            ]}
          />
        </Space>
      </Modal>
    </div>
  );
};
