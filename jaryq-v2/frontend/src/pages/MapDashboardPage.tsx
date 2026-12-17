import React, { useEffect, useRef, useState, useMemo } from 'react';
import dayjs from 'dayjs';
import L from 'leaflet';
import {
  AutoComplete,
  Badge,
  Button,
  Card,
  Checkbox,
  Col,
  DatePicker,
  Descriptions,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Popover,
  Progress,
  Row,
  Segmented,
  Select,
  Space,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  AimOutlined,
  AlertOutlined,
  BranchesOutlined,
  ClockCircleOutlined,
  CloseCircleFilled,
  ControlOutlined,
  DeleteOutlined,
  DownOutlined,
  EditOutlined,
  EyeOutlined,
  LineChartOutlined,
  MenuOutlined,
  PlusOutlined,
  PoweroffOutlined,
  QuestionCircleOutlined,
  ReloadOutlined,
  SaveOutlined,
  ThunderboltOutlined,
  ToolOutlined,
  UpOutlined,
} from '@ant-design/icons';
import { apiFetch, escapeHtml, hasPerm, UserInfo } from '../api';
import { PhaseHistoryModal, PhaseChartKind, PhaseSelection } from '../components/PhaseHistoryModal';

const DEFAULT_MAINTENANCE_PART_OPTIONS = [
  { value: 'rsu', label: 'RSU' },
  { value: 'terminal', label: 'Инженерный терминал' },
  { value: 'contactor', label: 'Пускатель' },
  { value: 'photorelay', label: 'Фотореле' },
  { value: 'meter', label: 'Счётчик' },
  { value: 'breaker', label: 'Автомат' },
  { value: 'psu', label: 'Блок питания' },
  { value: 'antenna', label: 'Антенна' },
  { value: 'sim', label: 'Сим-карта' },
];

interface Props {
  user: UserInfo;
  wsTick: number;
  lastCmdProgress: any;
  focusCabinetReq?: { cabinetId: number; ts: number } | null;
  onClearFocusCabinet?: () => void;
  onOpenNav: () => void;
  onOpenHelp: () => void;
  onOpenIncidents?: () => void;
}

// Коды неисправностей, у которых есть собственные кнопки в Панели фильтров карты
const TOOLBAR_DEDICATED_RULE_CODES = new Set(['conn_lost', 'door_open', 'current_low_on', 'off_lights']);

const hasCabinetRule = (c: any, ruleCode: string): boolean =>
  Array.isArray(c.incident_codes) && c.incident_codes.includes(ruleCode);

const hasOtherCabinetAlarm = (c: any): boolean =>
  Array.isArray(c.incident_codes) && c.incident_codes.some((rc: string) => !TOOLBAR_DEDICATED_RULE_CODES.has(rc));

const MARKER_BORDER_RULE_CODES = new Set(['off_lights', 'current_high_on']);

const hasMarkerRedBorder = (c: any): boolean =>
  c.online_status !== 'lost' &&
  Array.isArray(c.incident_codes) &&
  c.incident_codes.some((rc: string) => MARKER_BORDER_RULE_CODES.has(rc));

const hasMarkerLeakBlink = (c: any): boolean =>
  c.online_status !== 'lost' && hasCabinetRule(c, 'current_leak_off');

export const MapDashboardPage: React.FC<Props> = ({
  user,
  wsTick,
  lastCmdProgress,
  focusCabinetReq,
  onClearFocusCabinet,
  onOpenNav,
  onOpenHelp,
  onOpenIncidents,
}) => {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const shunoLayerRef = useRef<L.LayerGroup | null>(null);
  const feedersLayerRef = useRef<L.LayerGroup | null>(null);
  const drawTempLayerRef = useRef<L.LayerGroup | null>(null);

  const [summary, setSummary] = useState<any>(null);
  const [cabinets, setCabinets] = useState<any[]>([]);
  const [feeders, setFeeders] = useState<any[]>([]);
  const [groups, setGroups] = useState<any[]>([]);
  const [schedules, setSchedules] = useState<any[]>([]);

  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [showFeeders, setShowFeeders] = useState<boolean>(false);
  const [todayOnly, setTodayOnly] = useState<boolean>(false);
  const [searchVal, setSearchVal] = useState<string>('');
  const [toolbarCollapsed, setToolbarCollapsed] = useState<boolean>(() => {
    try {
      return sessionStorage.getItem('jaryq_toolbar_collapsed') === '1';
    } catch {
      return false;
    }
  });

  const toggleToolbarCollapsed = () => {
    setToolbarCollapsed((prev) => {
      const next = !prev;
      try {
        sessionStorage.setItem('jaryq_toolbar_collapsed', next ? '1' : '0');
      } catch {
        // ignore
      }
      return next;
    });
  };

  const [selectedCabId, setSelectedCabId] = useState<number | null>(null);
  const [cabDetail, setCabDetail] = useState<any>(null);
  const [drawerOpen, setDrawerOpen] = useState<boolean>(false);
  const [showTelecontrol, setShowTelecontrol] = useState<boolean>(false);
  const [noteDraft, setNoteDraft] = useState<string>('');
  const [savingNote, setSavingNote] = useState<boolean>(false);
  const [showMaintForm, setShowMaintForm] = useState<boolean>(false);
  const [editingMaintId, setEditingMaintId] = useState<number | null>(null);
  const [maintPartOptions, setMaintPartOptions] = useState<{ value: string; label: string }[]>(
    DEFAULT_MAINTENANCE_PART_OPTIONS
  );
  const [maintParts, setMaintParts] = useState<string[]>([]);
  const [maintComment, setMaintComment] = useState<string>('');
  const [maintDate, setMaintDate] = useState<dayjs.Dayjs>(dayjs());
  const [savingMaint, setSavingMaint] = useState<boolean>(false);

  // GIS Editor Modes: 'none' | 'move_shuno' | 'add_shuno' | 'draw_feeder'
  const [editMode, setEditMode] = useState<'none' | 'move_shuno' | 'add_shuno' | 'draw_feeder'>('none');
  const [editMenuOpen, setEditMenuOpen] = useState(false);
  const [drawingCabinet, setDrawingCabinet] = useState<any>(null);
  const drawingCabinetRef = useRef<any>(null);
  const [drawingPoints, setDrawingPoints] = useState<[number, number][]>([]);
  const drawingPointsRef = useRef<[number, number][]>([]);
  const editModeRef = useRef<'none' | 'move_shuno' | 'add_shuno' | 'draw_feeder'>('none');

  // Modals
  const [cabModalOpen, setCabModalOpen] = useState(false);
  const [editingCab, setEditingCab] = useState<any>(null);
  const [calibratingSingle, setCalibratingSingle] = useState(false);
  const [cabForm] = Form.useForm();

  const [groupSwitchModal, setGroupSwitchModal] = useState(false);
  const [groupSwitchForm] = Form.useForm();
  const [activeBatchId, setActiveBatchId] = useState<string | null>(null);

  const [woModalOpen, setWoModalOpen] = useState(false);
  const [woForm] = Form.useForm();
  const [brigades, setBrigades] = useState<any[]>([]);
  const [phaseChartState, setPhaseChartState] = useState<{
    open: boolean;
    kind: PhaseChartKind;
    phase: PhaseSelection;
  }>({ open: false, kind: 'current', phase: 'all' });

  const canEditCab = hasPerm(user, 'cabinets_edit');
  const canDeleteCab = hasPerm(user, 'cabinets_delete');
  const canEditLights = hasPerm(user, 'lights_edit');
  const canSwitch = hasPerm(user, 'control_switch');
  const canGroupSwitch = hasPerm(user, 'control_group');
  const canManageWo = hasPerm(user, 'work_orders_manage');
  const canViewMaint = hasPerm(user, 'maintenance_view');
  const canEditMaint = hasPerm(user, 'maintenance_edit');
  const canDeleteMaint = hasPerm(user, 'maintenance_delete');

  useEffect(() => {
    editModeRef.current = editMode;
  }, [editMode]);

  useEffect(() => {
    drawingPointsRef.current = drawingPoints;
  }, [drawingPoints]);

  useEffect(() => {
    drawingCabinetRef.current = drawingCabinet;
  }, [drawingCabinet]);

  const loadLiveTelemetry = async () => {
    try {
      const [sumData, cabData] = await Promise.all([
        apiFetch('/api/dashboard/summary'),
        apiFetch('/api/cabinets'),
      ]);
      setSummary(sumData);
      setCabinets(cabData);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const loadCoreData = async () => {
    try {
      const [sumData, cabData, grpData, schData, fdrData] = await Promise.all([
        apiFetch('/api/dashboard/summary'),
        apiFetch('/api/cabinets'),
        apiFetch('/api/groups'),
        apiFetch('/api/schedules'),
        apiFetch('/api/feeders'),
      ]);
      setSummary(sumData);
      setCabinets(cabData);
      setGroups(grpData);
      setSchedules(schData);
      setFeeders(fdrData);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const syncCabinetInList = (detail: any) => {
    if (!detail?.id) return;
    setCabinets((prev) => prev.map((c) => (c.id === detail.id ? { ...c, ...detail } : c)));
  };

  useEffect(() => {
    loadCoreData();
    apiFetch('/api/users')
      .then((us: any[]) => setBrigades(us.filter((u) => u.is_active)))
      .catch(() => {});
  }, []);

  // Переход на конкретный ШУНО из таблиц «Аварии», «ТО» и «Отчёты»
  useEffect(() => {
    if (!focusCabinetReq?.cabinetId || cabinets.length === 0) return;
    const target = cabinets.find((c) => c.id === focusCabinetReq.cabinetId);
    if (!target) return;
    setStatusFilter('all');
    setTodayOnly(false);
    setSearchVal(`ШУНО №${target.shuno_number}`);
    mapRef.current?.setView([target.lat, target.lon], 16);
    openCabinetDrawer(target.id);
    onClearFocusCabinet?.();
  }, [focusCabinetReq, cabinets.length]);

  useEffect(() => {
    if (wsTick > 0) {
      loadLiveTelemetry();
      if (selectedCabId && drawerOpen) {
        apiFetch(`/api/cabinets/${selectedCabId}`).then(setCabDetail).catch(() => {});
      }
    }
  }, [wsTick]);

  useEffect(() => {
    if (!lastCmdProgress) return;
    if (lastCmdProgress.cabinet_id) {
      // Мгновенно обновляем состояние реле/режима из payload WebSocket без лавины из 431 HTTP-запроса
      setCabinets((prev) =>
        prev.map((c) => {
          if (c.id !== lastCmdProgress.cabinet_id) return c;
          const p1 = lastCmdProgress.power1 ?? c.power1;
          const p2 = lastCmdProgress.power2 ?? c.power2;
          const m1 = lastCmdProgress.ctl_mode1 ?? c.ctl_mode1;
          const m2 = lastCmdProgress.ctl_mode2 ?? c.ctl_mode2;
          const ac = c.active_circuit || 1;
          const isManual =
            !c.is_photorelay &&
            (ac === 2
              ? Boolean(c.switch_two_sid) && m2 === 0
              : ac === 3
                ? (Boolean(c.switch_one_sid) && m1 === 0) || (Boolean(c.switch_two_sid) && m2 === 0)
                : Boolean(c.switch_one_sid) && m1 === 0);
          return { ...c, power1: p1, power2: p2, ctl_mode1: m1, ctl_mode2: m2, is_manual: isManual };
        })
      );
      if (selectedCabId === lastCmdProgress.cabinet_id && drawerOpen) {
        apiFetch(`/api/cabinets/${lastCmdProgress.cabinet_id}`).then(setCabDetail).catch(() => {});
      }
    }
    if (lastCmdProgress.index >= lastCmdProgress.total) {
      loadLiveTelemetry();
    }
  }, [lastCmdProgress]);

  // Initialize Leaflet Map
  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return;
    const map = L.map(mapContainerRef.current, {
      center: [51.233175, 51.417403],
      zoom: 13,
      preferCanvas: true,
      zoomControl: false,
    });
    L.control.zoom({ position: 'bottomright' }).addTo(map);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap',
    }).addTo(map);

    feedersLayerRef.current = L.layerGroup().addTo(map);
    shunoLayerRef.current = L.layerGroup().addTo(map);
    drawTempLayerRef.current = L.layerGroup().addTo(map);

    map.on('click', (ev: L.LeafletMouseEvent) => {
      const mode = editModeRef.current;
      const lat = Number(ev.latlng.lat.toFixed(6));
      const lon = Number(ev.latlng.lng.toFixed(6));
      if (mode === 'add_shuno') {
        setEditingCab(null);
        cabForm.resetFields();
        cabForm.setFieldsValue({
          lat,
          lon,
          active_circuit: 1,
          photorelay_mode: false,
          ph1_active: true,
          ph2_active: true,
          ph3_active: true,
          is_enabled: true,
          schedule_mode: 'mcc_default',
        });
        setCabModalOpen(true);
        setEditMode('none');
      } else if (mode === 'draw_feeder') {
        if (!drawingCabinetRef.current) {
          message.warning('Сначала выберите ШУНО кликом по его иконке на карте');
          return;
        }
        setDrawingPoints((prev) => [...prev, [lat, lon]]);
      }
    });

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Lock page scroll on map screen (prevents iOS Safari/PWA from scrolling toolbar out of view)
  useEffect(() => {
    document.documentElement.classList.add('map-page-locked');
    document.body.classList.add('map-page-locked');
    window.scrollTo(0, 0);

    const handleViewportChange = () => {
      if (window.scrollY !== 0) window.scrollTo(0, 0);
      mapRef.current?.invalidateSize();
    };

    window.addEventListener('resize', handleViewportChange);
    window.addEventListener('orientationchange', handleViewportChange);
    const vv = window.visualViewport;
    vv?.addEventListener('resize', handleViewportChange);
    vv?.addEventListener('scroll', handleViewportChange);

    return () => {
      document.documentElement.classList.remove('map-page-locked');
      document.body.classList.remove('map-page-locked');
      window.removeEventListener('resize', handleViewportChange);
      window.removeEventListener('orientationchange', handleViewportChange);
      vv?.removeEventListener('resize', handleViewportChange);
      vv?.removeEventListener('scroll', handleViewportChange);
    };
  }, []);

  const workingCabinets = useMemo(() => {
    if (!todayOnly) return cabinets;
    return cabinets.filter((c) => Array.isArray(c.incident_codes_24h) && c.incident_codes_24h.length > 0);
  }, [cabinets, todayOnly]);

  // Live counters for every Toolbar filter button
  const toolbarCounts = useMemo(() => {
    let on = 0;
    let off = 0;
    let lost = 0;
    let photorelay = 0;
    let uk = 0;
    let photoUk = 0;
    let breaker = 0;
    let offLights = 0;
    let door = 0;
    let alarm = 0;

    workingCabinets.forEach((c) => {
      const codes: string[] = todayOnly
        ? Array.isArray(c.incident_codes_24h)
          ? c.incident_codes_24h
          : []
        : Array.isArray(c.incident_codes)
          ? c.incident_codes
          : [];

      if (c.online_status === 'lost') lost += 1;
      else if (c.state === 'on') on += 1;
      else off += 1;

      if (c.is_photorelay) photorelay += 1;
      if (c.is_manual) uk += 1;
      if (c.is_photorelay || c.is_manual) photoUk += 1;
      if (codes.includes('current_low_on')) breaker += 1;
      if (codes.includes('off_lights')) offLights += 1;
      if (todayOnly ? codes.includes('door_open') : c.door_open || codes.includes('door_open')) door += 1;
      if (codes.some((rc) => !TOOLBAR_DEDICATED_RULE_CODES.has(rc))) alarm += 1;
    });

    return {
      all: workingCabinets.length,
      on,
      off,
      lost,
      photorelay,
      uk,
      photo_uk: photoUk,
      breaker,
      off_lights: offLights,
      door,
      alarm,
    };
  }, [workingCabinets, todayOnly]);

  // Filtered Cabinets
  const filteredCabinets = useMemo(() => {
    return workingCabinets.filter((c) => {
      const codes: string[] = todayOnly
        ? Array.isArray(c.incident_codes_24h)
          ? c.incident_codes_24h
          : []
        : Array.isArray(c.incident_codes)
          ? c.incident_codes
          : [];
      if (statusFilter === 'on') return c.state === 'on' && c.online_status === 'online';
      if (statusFilter === 'off') return c.state === 'off' && c.online_status === 'online';
      if (statusFilter === 'lost') return c.online_status === 'lost';
      if (statusFilter === 'photo_uk') return Boolean(c.is_photorelay || c.is_manual);
      if (statusFilter === 'breaker') return codes.includes('current_low_on');
      if (statusFilter === 'off_lights') return codes.includes('off_lights');
      if (statusFilter === 'door') return todayOnly ? codes.includes('door_open') : Boolean(c.door_open) || codes.includes('door_open');
      if (statusFilter === 'alarm') return codes.some((rc) => !TOOLBAR_DEDICATED_RULE_CODES.has(rc));
      return true;
    });
  }, [workingCabinets, statusFilter, todayOnly]);

  // Render SHUNO Markers
  useEffect(() => {
    const layer = shunoLayerRef.current;
    if (!layer) return;
    layer.clearLayers();

    filteredCabinets.forEach((c) => {
      let stateCls = 'shuno-off';
      if (c.online_status === 'lost') stateCls = 'shuno-lost';
      else if (c.state === 'on') stateCls = 'shuno-on';

      const faultCls = hasMarkerLeakBlink(c)
        ? 'shuno-leak-blink'
        : hasMarkerRedBorder(c)
          ? 'shuno-red-border'
          : '';
      const isPhoto = Boolean(c.is_photorelay);
      const isManual = Boolean(c.is_manual);
      const isSelected = c.id === selectedCabId;
      const selCls = isSelected ? 'shuno-marker-selected' : '';

      const w = 28;
      const h = 18;

      const cornerBadge = isPhoto
        ? '<span class="shuno-photo-badge">Ф</span>'
        : isManual
          ? '<span class="shuno-uk-badge">УК</span>'
          : '';

      const icon = L.divIcon({
        className: '',
        html: `<div class="shuno-marker-wrap ${stateCls} ${faultCls} ${selCls}" style="position:relative;width:${w}px;height:${h}px;">${escapeHtml(c.shuno_number)}${cornerBadge}</div>`,
        iconSize: [w, h],
        iconAnchor: [w / 2, h / 2],
      });

      const marker = L.marker([c.lat, c.lon], {
        icon,
        draggable: canEditCab && editMode === 'move_shuno',
      });

      const modeNote = isPhoto
        ? ' <span style="color:#0284c7">[Фотореле]</span>'
        : isManual
          ? ' <span style="color:#ea580c">[Управление командой (УК)]</span>'
          : '';
      const safeObj = c.object_name ? `(${escapeHtml(c.object_name)})` : '';
      marker.bindTooltip(
        `<b>ШУНО №${escapeHtml(c.shuno_number)}</b> ${safeObj}${modeNote}<br/>${escapeHtml(c.address)}`,
        { direction: 'top', offset: [0, -12] }
      );

      marker.on('click', () => {
        if (editModeRef.current === 'draw_feeder') {
          if (!drawingCabinetRef.current) {
            setDrawingCabinet(c);
            setDrawingPoints([[c.lat, c.lon]]);
            message.success(`Выбран ШУНО №${c.shuno_number}. Кликайте по карте для прокладки линии фидера.`);
          } else {
            setDrawingPoints((prev) => [...prev, [c.lat, c.lon]]);
          }
          return;
        }
        openCabinetDrawer(c.id);
      });

      if (canEditCab && editMode === 'move_shuno') {
        marker.on('dragend', (ev) => {
          const m = ev.target as L.Marker;
          const pos = m.getLatLng();
          const newLat = Number(pos.lat.toFixed(6));
          const newLon = Number(pos.lng.toFixed(6));

          Modal.confirm({
            title: `Изменить координаты ШУНО №${c.shuno_number}?`,
            content: (
              <div>
                <div><b>Адрес:</b> {c.address || '—'}</div>
                <div style={{ marginTop: 6 }}><b>Было:</b> {c.lat}, {c.lon}</div>
                <div><b>Станет:</b> {newLat}, {newLon}</div>
              </div>
            ),
            okText: 'Сохранить новые координаты',
            cancelText: 'Отмена',
            onOk: async () => {
              try {
                await apiFetch(`/api/cabinets/${c.id}`, {
                  method: 'PUT',
                  body: JSON.stringify({
                    ...c,
                    lat: newLat,
                    lon: newLon,
                  }),
                });
                message.success(`Координаты ШУНО №${c.shuno_number} обновлены`);
                loadCoreData();
              } catch (err: any) {
                m.setLatLng([c.lat, c.lon]);
                message.error(err.message);
              }
            },
            onCancel: () => {
              m.setLatLng([c.lat, c.lon]);
            },
          });
        });
      }

      marker.addTo(layer);
    });
  }, [filteredCabinets, selectedCabId, canEditCab, editMode]);

  // Render Feeders (colored by parent SHUNO status, synced with active filter, click opens SHUNO drawer)
  useEffect(() => {
    const layer = feedersLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (!showFeeders) return;

    const cabMap = new Map<number, any>();
    filteredCabinets.forEach((c) => cabMap.set(c.id, c));

    feeders.forEach((f) => {
      if (!f.coordinates || f.coordinates.length < 2) return;
      const cab = cabMap.get(f.cabinet_id);
      if (!cab) return;

      const isSelected = selectedCabId === f.cabinet_id;
      let lineColor = '#64748b'; // ВЫКЛ (серый)
      if (cab.online_status === 'lost') {
        lineColor = '#eab308'; // Нет связи (жёлтый)
      } else if (
        hasCabinetRule(cab, 'current_low_on') ||
        hasCabinetRule(cab, 'current_leak_off') ||
        hasOtherCabinetAlarm(cab)
      ) {
        lineColor = '#dc2626'; // Отключён автомат / Авария (красный)
      } else if (cab.state === 'on') {
        lineColor = '#16a34a'; // ВКЛ (зелёный)
      }

      const poly = L.polyline(f.coordinates as L.LatLngExpression[], {
        color: lineColor,
        weight: isSelected ? 5 : 2.8,
        opacity: isSelected ? 1 : 0.78,
      });
      poly.bindTooltip(`<b>${escapeHtml(f.name)}</b><br/>ШУНО №${escapeHtml(cab.shuno_number)} — ${escapeHtml(cab.address || '')}`);
      poly.on('click', () => {
        if (editModeRef.current === 'none') {
          openCabinetDrawer(f.cabinet_id);
        }
      });
      if (canEditLights) {
        poly.on('contextmenu', () => {
          Modal.confirm({
            title: `Удалить линию «${f.name}»?`,
            okText: 'Удалить',
            okButtonProps: { danger: true },
            cancelText: 'Отмена',
            onOk: async () => {
              await apiFetch(`/api/feeders/${f.id}`, { method: 'DELETE' });
              message.success('Линия удалена');
              loadCoreData();
            },
          });
        });
      }
      poly.addTo(layer);
    });
  }, [feeders, showFeeders, filteredCabinets, selectedCabId, canEditLights]);

  // Render Temporary Drawing Polyline
  useEffect(() => {
    const layer = drawTempLayerRef.current;
    if (!layer) return;
    layer.clearLayers();
    if (drawingPoints.length === 0) return;

    drawingPoints.forEach((pt) => {
      L.circleMarker(pt, { radius: 5, color: '#dc2626', fillColor: '#ef4444', fillOpacity: 1 }).addTo(layer);
    });
    if (drawingPoints.length >= 2) {
      L.polyline(drawingPoints, { color: '#dc2626', weight: 3, dashArray: '6, 6' }).addTo(layer);
    }
  }, [drawingPoints]);

  const loadMaintPartOptions = async () => {
    try {
      const items = await apiFetch('/api/maintenance/parts');
      if (Array.isArray(items) && items.length > 0) {
        setMaintPartOptions(items.map((p: any) => ({ value: p.code, label: p.label })));
      }
    } catch {
      // fallback to defaults
    }
  };

  const openCabinetDrawer = async (cabId: number, resetUi: boolean = true) => {
    const switchingCabinet = cabId !== selectedCabId;
    setSelectedCabId(cabId);
    if (resetUi && switchingCabinet) {
      setShowTelecontrol(false);
      setShowMaintForm(false);
      setEditingMaintId(null);
    }
    setDrawerOpen(true);
    if (canViewMaint) {
      loadMaintPartOptions();
    }
    try {
      const detail = await apiFetch(`/api/cabinets/${cabId}`);
      setCabDetail(detail);
      syncCabinetInList(detail);
      if (resetUi) {
        setNoteDraft(detail.notes || '');
      }
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleSaveNotes = async () => {
    if (!cabDetail) return;
    setSavingNote(true);
    try {
      const res = await apiFetch(`/api/cabinets/${cabDetail.id}/notes`, {
        method: 'PUT',
        body: JSON.stringify({ notes: noteDraft }),
      });
      setCabDetail((prev: any) => (prev ? { ...prev, notes: res.notes } : prev));
      setNoteDraft(res.notes || '');
      message.success('Заметка сохранена');
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSavingNote(false);
    }
  };

  const handleAddMaintenance = async () => {
    if (!cabDetail) return;
    if (!maintParts.length) {
      message.warning('Выберите заменённую деталь');
      return;
    }
    setSavingMaint(true);
    try {
      const payload = {
        parts: maintParts,
        comment: maintComment,
        performed_at: maintDate.format('YYYY-MM-DD HH:mm:ss'),
      };
      if (editingMaintId) {
        await apiFetch(`/api/cabinets/${cabDetail.id}/maintenance/${editingMaintId}`, {
          method: 'PUT',
          body: JSON.stringify(payload),
        });
        message.success('Запись обновлена');
      } else {
        await apiFetch(`/api/cabinets/${cabDetail.id}/maintenance`, {
          method: 'POST',
          body: JSON.stringify(payload),
        });
        message.success('Запись добавлена в историю обслуживания');
      }
      setEditingMaintId(null);
      setMaintParts([]);
      setMaintComment('');
      setMaintDate(dayjs());
      setShowMaintForm(false);
      const updated = await apiFetch(`/api/cabinets/${cabDetail.id}`);
      setCabDetail(updated);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setSavingMaint(false);
    }
  };

  const handleStartEditMaintenance = (ml: any) => {
    setEditingMaintId(ml.id);
    setMaintParts(Array.isArray(ml.parts) ? ml.parts : []);
    setMaintComment(ml.comment || '');
    setMaintDate(ml.performed_at_iso ? dayjs(ml.performed_at_iso) : dayjs());
    setShowMaintForm(true);
  };

  const handleDeleteMaintenance = async (logId: number) => {
    if (!cabDetail) return;
    try {
      await apiFetch(`/api/cabinets/${cabDetail.id}/maintenance/${logId}`, { method: 'DELETE' });
      message.success('Запись удалена');
      const updated = await apiFetch(`/api/cabinets/${cabDetail.id}`);
      setCabDetail(updated);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleSwitchSingle = async (circuit: number, action: 'ON' | 'OFF') => {
    if (!cabDetail) return;
    try {
      const res = await apiFetch('/api/control/switch', {
        method: 'POST',
        body: JSON.stringify({
          cabinet_ids: [cabDetail.id],
          circuits: [circuit],
          action,
        }),
      });
      setActiveBatchId(res.batch_id);
      message.success(`Команда ${action === 'ON' ? 'ВКЛ' : 'ВЫКЛ'} (Цепь ${circuit}) поставлена в очередь`);
      const updated = await apiFetch(`/api/cabinets/${cabDetail.id}`);
      setCabDetail(updated);
      syncCabinetInList(updated);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleCalibrateSingleCabinet = async () => {
    if (!editingCab) return;
    setCalibratingSingle(true);
    try {
      const res = await apiFetch(`/api/cabinets/calibrate-amps/preview?cabinet_id=${editingCab.id}`);
      const row = res?.rows?.[0];
      if (!row) {
        message.warning('В архиве последнего вечера (окно 40–180 мин после ВКЛ) нет замеров нагрузки по этому ШУНО');
        return;
      }
      const patch: any = {
        ph1_amp: row.new_ph1_amp,
        ph2_amp: row.new_ph2_amp,
        ph3_amp: row.new_ph3_amp,
      };
      if (row.new_ph1_amp >= 0.8) patch.ph1_active = true;
      if (row.new_ph2_amp >= 0.8) patch.ph2_active = true;
      if (row.new_ph3_amp >= 0.8) patch.ph3_active = true;
      cabForm.setFieldsValue(patch);
      if (row.has_breaker_alarm) {
        message.warning(
          `Внимание: у ШУНО числится «Отключён автомат»! Подставлены токи (${res.window_start}–${res.window_end.slice(11)}): ${row.new_ph1_amp} / ${row.new_ph2_amp} / ${row.new_ph3_amp} А`
        );
      } else {
        message.success(
          `Подставлены вечерние токи 100% мощности (${res.window_start}–${res.window_end.slice(11)}, замеров: ${row.samples}): ${row.new_ph1_amp} / ${row.new_ph2_amp} / ${row.new_ph3_amp} А`
        );
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setCalibratingSingle(false);
    }
  };

  const handleSaveCabinet = async (vals: any) => {
    try {
      if (editingCab) {
        await apiFetch(`/api/cabinets/${editingCab.id}`, {
          method: 'PUT',
          body: JSON.stringify(vals),
        });
        message.success('Паспорт ШУНО сохранён');
      } else {
        await apiFetch('/api/cabinets', {
          method: 'POST',
          body: JSON.stringify(vals),
        });
        message.success('Новый ШУНО создан');
      }
      setCabModalOpen(false);
      loadCoreData();
      if (editingCab && selectedCabId === editingCab.id) {
        openCabinetDrawer(editingCab.id);
      }
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleSaveFeederDirect = async () => {
    const cab = drawingCabinetRef.current;
    if (!cab) {
      message.warning('Сначала выберите ШУНО кликом по его иконке на карте');
      return;
    }
    if (drawingPoints.length < 2) {
      message.warning('Укажите минимум 2 точки на карте');
      return;
    }
    const existingCount = feeders.filter((f) => f.cabinet_id === cab.id).length;
    try {
      await apiFetch('/api/feeders', {
        method: 'POST',
        body: JSON.stringify({
          cabinet_id: cab.id,
          name: `ШУНО №${cab.shuno_number} — Линия ${existingCount + 1}`,
          circuit: cab.active_circuit === 2 ? 2 : 1,
          color: '#16a34a',
          coordinates: drawingPoints,
        }),
      });
      message.success(`Фидер для ШУНО №${cab.shuno_number} сохранён`);
      setDrawingCabinet(null);
      setDrawingPoints([]);
      setEditMode('none');
      setShowFeeders(true);
      loadCoreData();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleGroupSwitch = async (vals: any) => {
    let targetIds: number[] = [];
    if (vals.scope === 'all') {
      targetIds = cabinets.map((c) => c.id);
    } else if (vals.group_id) {
      const grp = groups.find((g) => g.id === vals.group_id);
      targetIds = grp?.cabinet_ids || [];
    }
    if (!targetIds.length) {
      message.warning('В выбранной группе нет ШУНО');
      return;
    }
    try {
      const res = await apiFetch('/api/control/switch', {
        method: 'POST',
        body: JSON.stringify({
          cabinet_ids: targetIds,
          circuits: vals.circuits,
          action: vals.action,
        }),
      });
      setActiveBatchId(res.batch_id);
      message.success(`Групповая команда отправлена (${res.queued} операций)`);
      setGroupSwitchModal(false);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const handleCreateWorkOrder = async (vals: any) => {
    if (!cabDetail) return;
    try {
      await apiFetch('/api/work-orders', {
        method: 'POST',
        body: JSON.stringify({
          cabinet_id: cabDetail.id,
          title: vals.title,
          description: vals.description || '',
          priority: vals.priority || 'normal',
          assigned_to_id: vals.assigned_to_id || null,
          incident_ids: (cabDetail.incidents || []).map((x: any) => x.id),
        }),
      });
      message.success('Наряд-заявка создана и отправлена бригаде');
      setWoModalOpen(false);
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const searchOptions = useMemo(() => {
    const q = searchVal.trim().toLowerCase();
    if (!q) return [];
    return cabinets
      .filter(
        (c) =>
          String(c.shuno_number).includes(q) ||
          (c.object_name || '').toLowerCase().includes(q) ||
          (c.address || '').toLowerCase().includes(q)
      )
      .slice(0, 15)
      .map((c) => ({
        value: String(c.id),
        label: `ШУНО №${c.shuno_number} — ${c.object_name ? c.object_name + ', ' : ''}${c.address}`,
        cab: c,
      }));
  }, [cabinets, searchVal]);

  return (
    <div className="map-page-container">
      {/* Centered Top Floating Toolbar: Integrated Nav Menu, Search, Tools & Collapsible Filters */}
      <div className="map-overlay-top">
        <Card
          size="small"
          className={`map-toolbar-card ${toolbarCollapsed ? 'is-collapsed' : ''}`}
          styles={{ body: { padding: toolbarCollapsed ? '6px 8px' : '8px 10px' } }}
        >
          {/* Row 1: [Menu] -> [Search] -> [Фидеры, Групповое ВКЛ/ВЫКЛ, Изменить] -> Right Edge [Collapse] */}
          <div className="map-toolbar-top-row">
            <div className="toolbar-nav-btn">
              <Button icon={<MenuOutlined />} onClick={onOpenNav} />
            </div>

            <AutoComplete
              className="toolbar-search-input"
              options={searchOptions}
              value={searchVal}
              onChange={(val) => setSearchVal(val || '')}
              onSelect={(_, opt: any) => {
                setSearchVal(`ШУНО №${opt.cab.shuno_number}`);
                mapRef.current?.setView([opt.cab.lat, opt.cab.lon], 16);
                openCabinetDrawer(opt.cab.id);
              }}
            >
              <Input
                placeholder="Поиск: № ШУНО, ТП, улица..."
                onBlur={() => {
                  window.scrollTo(0, 0);
                }}
                suffix={
                  <span style={{ display: 'inline-flex', alignItems: 'center' }}>
                    {searchVal ? (
                      <button
                        type="button"
                        className="toolbar-search-clear-btn"
                        aria-label="Очистить поиск"
                        onMouseDown={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          setSearchVal('');
                        }}
                        onTouchEnd={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          setSearchVal('');
                        }}
                        onClick={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          setSearchVal('');
                        }}
                      >
                        <CloseCircleFilled />
                      </button>
                    ) : null}
                  </span>
                }
              />
            </AutoComplete>

            {!toolbarCollapsed && (
              <div className="toolbar-action-buttons">
                {summary && (
                  <div className="toolbar-mcc-pill">
                    <span className="toolbar-mcc-on">ВКЛ {summary.mcc_on_time?.slice(11, 16) || '—'}</span>
                    <span className="toolbar-mcc-sep">/</span>
                    <span className="toolbar-mcc-off">ОТКЛ {summary.mcc_off_time?.slice(11, 16) || '—'}</span>
                  </div>
                )}

                {(canEditCab || canEditLights) && (
                  <Popover
                    trigger="click"
                    open={editMenuOpen}
                    onOpenChange={setEditMenuOpen}
                    placement="bottomLeft"
                    content={
                      <Space direction="vertical" size={8} style={{ width: 230 }}>
                        {canEditCab && (
                          <>
                            <Button
                              block
                              type={editMode === 'add_shuno' ? 'primary' : 'default'}
                              icon={<PlusOutlined />}
                              onClick={() => {
                                const next = editMode === 'add_shuno' ? 'none' : 'add_shuno';
                                setEditMode(next);
                                setEditMenuOpen(false);
                                if (next === 'add_shuno') {
                                  message.info('Кликните по карте для добавления нового ШУНО');
                                }
                              }}
                            >
                              Добавить ШУНО
                            </Button>
                            <Button
                              block
                              type={editMode === 'move_shuno' ? 'primary' : 'default'}
                              danger={editMode === 'move_shuno'}
                              icon={<AimOutlined />}
                              onClick={() => {
                                const next = editMode === 'move_shuno' ? 'none' : 'move_shuno';
                                setEditMode(next);
                                setEditMenuOpen(false);
                                if (next === 'move_shuno') {
                                  message.warning('Режим перемещения ШУНО включён. После сдвига потребуется подтверждение.');
                                }
                              }}
                            >
                              {editMode === 'move_shuno' ? 'Перемещение ШУНО: ВКЛ' : 'Переместить ШУНО'}
                            </Button>
                          </>
                        )}
                        {canEditLights && (
                          <Button
                            block
                            type={editMode === 'draw_feeder' ? 'primary' : 'default'}
                            icon={<BranchesOutlined />}
                            onClick={() => {
                              setEditMenuOpen(false);
                              if (editMode === 'draw_feeder') {
                                setEditMode('none');
                                setDrawingCabinet(null);
                                setDrawingPoints([]);
                              } else {
                                setDrawingCabinet(null);
                                setDrawingPoints([]);
                                setEditMode('draw_feeder');
                                message.info('Сначала кликните по иконке ШУНО на карте, затем прокладывайте точки фидера');
                              }
                            }}
                          >
                            Нарисовать фидер
                          </Button>
                        )}
                        {editMode !== 'none' && (
                          <Button
                            block
                            type="text"
                            danger
                            onClick={() => {
                              setEditMode('none');
                              setDrawingCabinet(null);
                              setDrawingPoints([]);
                              setEditMenuOpen(false);
                            }}
                          >
                            Отменить режим
                          </Button>
                        )}
                      </Space>
                    }
                  >
                    <Button
                      type={editMode !== 'none' ? 'primary' : 'default'}
                      danger={editMode === 'move_shuno'}
                      icon={<EditOutlined />}
                    >
                      Изменить
                    </Button>
                  </Popover>
                )}

                {canGroupSwitch && (
                  <Button
                    danger
                    icon={<PoweroffOutlined />}
                    onClick={() => {
                      groupSwitchForm.setFieldsValue({ scope: 'group', circuits: [0], action: 'OFF' });
                      setGroupSwitchModal(true);
                    }}
                  >
                    Групповое ВКЛ/ВЫКЛ
                  </Button>
                )}

                <Button
                  type={showFeeders ? 'primary' : 'default'}
                  ghost={showFeeders}
                  icon={<BranchesOutlined />}
                  onClick={() => setShowFeeders((v) => !v)}
                >
                  Фидеры
                </Button>

                <Button
                  type={todayOnly ? 'primary' : 'default'}
                  danger={todayOnly}
                  ghost={todayOnly}
                  icon={<ClockCircleOutlined />}
                  title="Показать на карте только ШУНО с активными нештатными ситуациями за последние 24 часа"
                  onClick={() => setTodayOnly((v) => !v)}
                >
                  Сегодня{typeof summary?.active_incidents_24h === 'number' ? ` (${summary.active_incidents_24h})` : ''}
                </Button>

                {editMode !== 'none' && (
                  <Tag
                    color={editMode === 'move_shuno' ? 'red' : 'blue'}
                    closable
                    onClose={() => {
                      setEditMode('none');
                      setDrawingCabinet(null);
                      setDrawingPoints([]);
                    }}
                    style={{ marginInlineEnd: 0, padding: '4px 8px', fontSize: 12 }}
                  >
                    {editMode === 'add_shuno' && 'Кликните на карту: + ШУНО'}
                    {editMode === 'move_shuno' && 'Перетащите ШУНО'}
                    {editMode === 'draw_feeder' &&
                      (drawingCabinet
                        ? `Фидер ШУНО №${drawingCabinet.shuno_number}: ${drawingPoints.length} т.`
                        : 'Выберите иконку ШУНО на карте')}
                  </Tag>
                )}

                {editMode === 'draw_feeder' && drawingCabinet && drawingPoints.length >= 2 && (
                  <Button
                    type="primary"
                    style={{ background: '#16a34a' }}
                    onClick={handleSaveFeederDirect}
                  >
                    Сохранить фидер ({drawingPoints.length} т.)
                  </Button>
                )}
              </div>
            )}

            <div className="toolbar-collapse-wrap">
              <Button
                icon={<QuestionCircleOutlined />}
                title="Справка по карте и значкам"
                onClick={onOpenHelp}
              />
              <Badge dot={toolbarCollapsed && statusFilter !== 'all'} color="#0284c7">
                <Button
                  type={toolbarCollapsed && statusFilter !== 'all' ? 'primary' : 'default'}
                  ghost={toolbarCollapsed && statusFilter !== 'all'}
                  icon={toolbarCollapsed ? <DownOutlined /> : <UpOutlined />}
                  onClick={toggleToolbarCollapsed}
                />
              </Badge>
            </div>
          </div>

          {/* Row 2: Quick Clickable Filter Pills (hidden when collapsed) */}
          {!toolbarCollapsed && (
            <div className="map-toolbar-filters-row">
              {[
                { key: 'all', label: 'Все', count: toolbarCounts.all, accent: '#0284c7', showDot: false },
                { key: 'on', label: 'ВКЛ', count: toolbarCounts.on, accent: '#16a34a', showDot: true },
                { key: 'off', label: 'ВЫКЛ', count: toolbarCounts.off, accent: '#64748b', showDot: true },
                { key: 'lost', label: 'Нет связи', count: toolbarCounts.lost, accent: '#d97706', showDot: true },
                { key: 'photo_uk', label: 'Фотореле/УК', count: toolbarCounts.photo_uk, accent: '#0284c7', showDot: true },
              ].map((item) => {
                const active = statusFilter === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    className={`toolbar-filter-pill ${active ? 'is-active' : ''}`}
                    style={{ ['--pill-accent' as any]: item.accent }}
                    onClick={() => setStatusFilter(active && item.key !== 'all' ? 'all' : item.key)}
                  >
                    {item.showDot && <span className="toolbar-filter-dot" />}
                    <span>{item.label}</span>
                    <span className="toolbar-filter-count">{item.count}</span>
                  </button>
                );
              })}

              <span className="toolbar-divider" />

              {[
                { key: 'breaker', label: 'Отключён автомат', count: toolbarCounts.breaker, accent: '#dc2626' },
                { key: 'alarm', label: 'Аварии', count: toolbarCounts.alarm, accent: '#b91c1c' },
                { key: 'off_lights', label: 'Не горят светильники', count: toolbarCounts.off_lights, accent: '#ca8a04' },
                { key: 'door', label: 'Дверь', count: toolbarCounts.door, accent: '#e11d48' },
              ].map((item) => {
                const active = statusFilter === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    className={`toolbar-filter-pill ${active ? 'is-active' : ''}`}
                    style={{ ['--pill-accent' as any]: item.accent }}
                    onClick={() => setStatusFilter(active ? 'all' : item.key)}
                  >
                    <span className="toolbar-filter-dot" />
                    <span>{item.label}</span>
                    <span className="toolbar-filter-count">{item.count}</span>
                  </button>
                );
              })}
            </div>
          )}
        </Card>

        {lastCmdProgress && activeBatchId === lastCmdProgress.batch_id && (
          <Card size="small" style={{ borderRadius: 10, minWidth: 280 }}>
            <Typography.Text strong>
              Выполнение команд: {lastCmdProgress.index} / {lastCmdProgress.total}
            </Typography.Text>
            <Progress
              percent={Math.round((lastCmdProgress.index / Math.max(1, lastCmdProgress.total)) * 100)}
              size="small"
              status={lastCmdProgress.soap_status === 'failed' ? 'exception' : 'active'}
            />
          </Card>
        )}
      </div>

      {/* Map Canvas */}
      <div ref={mapContainerRef} style={{ width: '100%', height: '100%' }} />

      {/* Bottom KPI Strip */}
      {summary && (
        <div className="map-overlay-bottom hide-on-mobile">
          <Row gutter={[10, 10]} align="stretch">
            <Col xs={24} md={7}>
              <Card size="small" style={{ borderRadius: 10, height: '100%' }}>
                <Space align="start">
                  <ThunderboltOutlined style={{ fontSize: 26, color: '#0284c7' }} />
                  <div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      Суточное потребление (вчера)
                    </Typography.Text>
                    <div style={{ fontSize: 18, fontWeight: 700 }}>
                      {Number(summary.yesterday_kwh || 0).toLocaleString('ru-RU')} кВт·ч
                    </div>
                    <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                      Расписание: ВКЛ {summary.mcc_on_time?.slice(11, 16) || '—'} / ОТКЛ{' '}
                      {summary.mcc_off_time?.slice(11, 16) || '—'}
                    </Typography.Text>
                  </div>
                </Space>
              </Card>
            </Col>

            <Col xs={24} md={10}>
              <Card size="small" style={{ borderRadius: 10, height: '100%' }}>
                <Space align="start">
                  <EyeOutlined style={{ fontSize: 24, color: '#0d9488' }} />
                  <div style={{ width: '100%' }}>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      Датчики видимости (интеграция)
                    </Typography.Text>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 4 }}>
                      {(summary.visibility_sensors || []).map((s: any) => (
                        <Tag key={s.id} color={s.status === 'online' ? 'cyan' : 'default'}>
                          {s.code}: {s.visibility_km !== null ? `${s.visibility_km} км` : 'ожидание'}
                        </Tag>
                      ))}
                    </div>
                  </div>
                </Space>
              </Card>
            </Col>

            <Col xs={24} md={7}>
              <Card
                size="small"
                hoverable={Boolean(onOpenIncidents)}
                onClick={onOpenIncidents}
                title={undefined}
                style={{
                  borderRadius: 10,
                  height: '100%',
                  cursor: onOpenIncidents ? 'pointer' : undefined,
                }}
              >
                <Space align="start">
                  <AlertOutlined style={{ fontSize: 24, color: summary.active_incidents_total > 0 ? '#dc2626' : '#16a34a' }} />
                  <div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      Активные нештатные ситуации
                    </Typography.Text>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <span style={{ fontSize: 18, fontWeight: 700, color: summary.active_incidents_total > 0 ? '#dc2626' : '#16a34a' }}>
                        {summary.active_incidents_total} шт.
                      </span>
                      <Tag
                        color={(summary.active_incidents_24h || 0) > 0 ? 'red' : 'green'}
                        style={{ marginInlineEnd: 0, fontWeight: 600 }}
                      >
                        За 24 ч: {summary.active_incidents_24h ?? 0}
                      </Tag>
                    </div>
                    <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                      Всего светильников: {summary.total_lights} | Не горит ~{summary.estimated_off_lights}
                    </Typography.Text>
                  </div>
                </Space>
              </Card>
            </Col>
          </Row>
        </div>
      )}

      {/* Right Cabinet Telemetry & Control Drawer */}
      <Drawer
        title={
          cabDetail ? (
            <Space size={6} wrap>
              <span>ШУНО №{cabDetail.shuno_number}</span>
              {cabDetail.object_name && <Tag color="blue" style={{ marginInlineEnd: 0 }}>{cabDetail.object_name}</Tag>}
              {cabDetail.online_status === 'lost' ? (
                <Tag color="warning" style={{ marginInlineEnd: 0 }}>Нет связи</Tag>
              ) : (
                <Tag color={cabDetail.state === 'on' ? 'success' : 'default'} style={{ marginInlineEnd: 0 }}>
                  {cabDetail.state === 'on' ? 'ВКЛ' : 'ВЫКЛ'}
                </Tag>
              )}
            </Space>
          ) : (
            'Загрузка...'
          )
        }
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        width={440}
        extra={
          cabDetail && (
            <Button
              size="small"
              icon={<ReloadOutlined />}
              onClick={() => openCabinetDrawer(cabDetail.id, false)}
            />
          )
        }
      >
        {cabDetail && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {/* 2. Кнопки Паспорт и Управление */}
            <div style={{ display: 'flex', gap: 8 }}>
              {canEditCab && (
                <Button
                  style={{ flex: 1 }}
                  icon={<EditOutlined />}
                  onClick={() => {
                    setEditingCab(cabDetail);
                    cabForm.setFieldsValue(cabDetail);
                    setCabModalOpen(true);
                  }}
                >
                  Паспорт
                </Button>
              )}
              <Button
                style={{ flex: 1 }}
                type={showTelecontrol ? 'primary' : 'default'}
                ghost={showTelecontrol}
                icon={<ControlOutlined />}
                onClick={() => setShowTelecontrol((v) => !v)}
              >
                Управление
              </Button>
            </div>

            {showTelecontrol && (
              <Card size="small" title="Оперативное телеуправление">
                <Row gutter={[12, 12]}>
                  <Col span={12}>
                    <div style={{ fontWeight: 600, marginBottom: 4, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <span>Цепь 1</span>
                      {(cabDetail.active_circuit || 1) !== 2 && (
                        <Tag color="blue" style={{ marginInlineEnd: 0 }}>Рабочая</Tag>
                      )}
                      {(cabDetail.active_circuit || 1) !== 2 && cabDetail.switch_one_sid && !cabDetail.is_photorelay && (
                        <Tag
                          color={cabDetail.ctl_mode1 === 0 ? 'volcano' : 'green'}
                          style={{ marginInlineEnd: 0 }}
                        >
                          {cabDetail.ctl_mode1 === 0 ? 'УК' : 'АВТО'}
                        </Tag>
                      )}
                    </div>
                    <div style={{ fontSize: 12, color: '#64748b', marginBottom: 8 }}>
                      Реле: <b>{cabDetail.power1 ? 'ВКЛ' : 'ВЫКЛ'}</b> | Ток: <b>{cabDetail.current1 ? 'ЕСТЬ' : 'НЕТ'}</b>
                    </div>
                    {canSwitch ? (
                      <Space>
                        <Popconfirm
                          title={`Включить Цепь 1 на ШУНО №${cabDetail.shuno_number}?`}
                          onConfirm={() => handleSwitchSingle(1, 'ON')}
                          okText="Да, ВКЛ"
                          cancelText="Отмена"
                        >
                          <Button type="primary" size="small" style={{ background: '#16a34a' }}>
                            ВКЛ
                          </Button>
                        </Popconfirm>
                        <Popconfirm
                          title={`Выключить Цепь 1 на ШУНО №${cabDetail.shuno_number}?`}
                          onConfirm={() => handleSwitchSingle(1, 'OFF')}
                          okText="Да, ВЫКЛ"
                          okButtonProps={{ danger: true }}
                          cancelText="Отмена"
                        >
                          <Button danger size="small">
                            ВЫКЛ
                          </Button>
                        </Popconfirm>
                      </Space>
                    ) : (
                      <Typography.Text type="secondary">Только просмотр</Typography.Text>
                    )}
                  </Col>

                  <Col span={12}>
                    <div style={{ fontWeight: 600, marginBottom: 4, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <span>Цепь 2</span>
                      {(cabDetail.active_circuit === 2 || cabDetail.active_circuit === 3) && (
                        <Tag color="blue" style={{ marginInlineEnd: 0 }}>Рабочая</Tag>
                      )}
                      {(cabDetail.active_circuit === 2 || cabDetail.active_circuit === 3) && cabDetail.switch_two_sid && !cabDetail.is_photorelay && (
                        <Tag
                          color={cabDetail.ctl_mode2 === 0 ? 'volcano' : 'green'}
                          style={{ marginInlineEnd: 0 }}
                        >
                          {cabDetail.ctl_mode2 === 0 ? 'УК' : 'АВТО'}
                        </Tag>
                      )}
                    </div>
                    <div style={{ fontSize: 12, color: '#64748b', marginBottom: 8 }}>
                      Реле: <b>{cabDetail.power2 ? 'ВКЛ' : 'ВЫКЛ'}</b> | Ток: <b>{cabDetail.current2 ? 'ЕСТЬ' : 'НЕТ'}</b>
                    </div>
                    {canSwitch ? (
                      <Space>
                        <Popconfirm
                          title={`Включить Цепь 2 на ШУНО №${cabDetail.shuno_number}?`}
                          onConfirm={() => handleSwitchSingle(2, 'ON')}
                          okText="Да, ВКЛ"
                          cancelText="Отмена"
                        >
                          <Button type="primary" size="small" style={{ background: '#16a34a' }}>
                            ВКЛ
                          </Button>
                        </Popconfirm>
                        <Popconfirm
                          title={`Выключить Цепь 2 на ШУНО №${cabDetail.shuno_number}?`}
                          onConfirm={() => handleSwitchSingle(2, 'OFF')}
                          okText="Да, ВЫКЛ"
                          okButtonProps={{ danger: true }}
                          cancelText="Отмена"
                        >
                          <Button danger size="small">
                            ВЫКЛ
                          </Button>
                        </Popconfirm>
                      </Space>
                    ) : (
                      <Typography.Text type="secondary">Только просмотр</Typography.Text>
                    )}
                  </Col>
                </Row>
              </Card>
            )}

            {/* 3..9. Основные параметры ШУНО */}
            <Descriptions
              bordered
              size="small"
              column={1}
              labelStyle={{ width: 1, padding: '8px 10px' }}
              contentStyle={{ padding: '8px 10px' }}
            >
              <Descriptions.Item label="Режим работы">
                <Space size={6} wrap>
                  <Tag color="blue" style={{ marginInlineEnd: 0 }}>
                    {cabDetail.active_circuit === 3
                      ? 'Цепь 1+2'
                      : `Цепь ${cabDetail.active_circuit === 2 ? 2 : 1}`}
                  </Tag>
                  {cabDetail.is_photorelay ? (
                    <Tag color="cyan" style={{ marginInlineEnd: 0 }}>Фотореле</Tag>
                  ) : cabDetail.is_manual ? (
                    <Tag color="volcano" style={{ marginInlineEnd: 0 }}>УК</Tag>
                  ) : (
                    <Tag color="green" style={{ marginInlineEnd: 0 }}>Авто</Tag>
                  )}
                  {cabDetail.sim_operator && (
                    <Tag
                      color={
                        cabDetail.sim_operator === 'Beeline'
                          ? 'gold'
                          : cabDetail.sim_operator === 'Kcell'
                            ? 'purple'
                            : 'default'
                      }
                      style={{ marginInlineEnd: 0, fontWeight: 600 }}
                    >
                      {cabDetail.sim_operator}
                    </Tag>
                  )}
                </Space>
              </Descriptions.Item>

              <Descriptions.Item label="Адрес">{cabDetail.address || '—'}</Descriptions.Item>

              <Descriptions.Item label={<span style={{ whiteSpace: 'nowrap' }}>Напряжение (В)</span>}>
                <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 4 }}>
                  {[
                    { p: 'Ф1', v: cabDetail.u1 },
                    { p: 'Ф2', v: cabDetail.u2 },
                    { p: 'Ф3', v: cabDetail.u3 },
                  ].map(({ p, v }) => {
                    const isAlarm = Array.isArray(cabDetail.alarm_u_phases) && cabDetail.alarm_u_phases.includes(p);
                    return (
                      <Tag
                        key={p}
                        color={isAlarm ? 'error' : 'blue'}
                        className={isAlarm ? 'blink-alarm-tag' : ''}
                        style={{ marginInlineEnd: 0 }}
                      >
                        {p}: {v}
                      </Tag>
                    );
                  })}
                  <Tag
                    color="blue"
                    title="График напряжения за последние 5 дней"
                    style={{ marginInlineEnd: 0, marginLeft: 'auto', cursor: 'pointer' }}
                    onClick={() => setPhaseChartState({ open: true, kind: 'voltage', phase: 'all' })}
                  >
                    <LineChartOutlined />
                  </Tag>
                </div>
              </Descriptions.Item>

              <Descriptions.Item label="Ток (А)">
                <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 4 }}>
                  {[
                    { p: 'Ф1', v: cabDetail.i1 },
                    { p: 'Ф2', v: cabDetail.i2 },
                    { p: 'Ф3', v: cabDetail.i3 },
                  ].map(({ p, v }) => {
                    const isAlarm = Array.isArray(cabDetail.alarm_i_phases) && cabDetail.alarm_i_phases.includes(p);
                    return (
                      <Tag
                        key={p}
                        color={isAlarm ? 'error' : 'cyan'}
                        className={isAlarm ? 'blink-alarm-tag' : ''}
                        style={{ marginInlineEnd: 0 }}
                      >
                        {p}: {v}
                      </Tag>
                    );
                  })}
                  <Tag
                    color="cyan"
                    title="График тока за последние 5 дней"
                    style={{ marginInlineEnd: 0, marginLeft: 'auto', cursor: 'pointer' }}
                    onClick={() => setPhaseChartState({ open: true, kind: 'current', phase: 'all' })}
                  >
                    <LineChartOutlined />
                  </Tag>
                </div>
              </Descriptions.Item>

              <Descriptions.Item label="Мощность / Показания">
                <b>{cabDetail.pwr_pp}</b> кВт &nbsp;|&nbsp; <b>{cabDetail.meter_read}</b> кВт·ч
              </Descriptions.Item>

              <Descriptions.Item label="Время показаний">
                {cabDetail.meter_stale || !cabDetail.telemetry_at ? (
                  <span className="blink-lost-time">{cabDetail.telemetry_at || 'Нет данных'}</span>
                ) : (
                  cabDetail.telemetry_at
                )}
              </Descriptions.Item>

              <Descriptions.Item label="Светильники">
                Всего: <b>{cabDetail.light_count}</b> шт. ({cabDetail.rated_power} Вт) &nbsp;|&nbsp; Не горит:{' '}
                <b style={{ color: cabDetail.off_lights > 0 ? '#dc2626' : '#16a34a' }}>{cabDetail.off_lights}</b>
              </Descriptions.Item>
            </Descriptions>

            {/* Активные неисправности */}
            <Card
              size="small"
              title={
                <Space size={6}>
                  <AlertOutlined style={{ color: cabDetail.incidents?.length > 0 ? '#dc2626' : '#16a34a' }} />
                  <span>Активные неисправности ({cabDetail.incidents?.length || 0})</span>
                </Space>
              }
              style={
                cabDetail.incidents?.length > 0
                  ? { borderColor: '#fecaca', background: '#fff5f5' }
                  : undefined
              }
            >
              {cabDetail.incidents?.length > 0 ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  {cabDetail.incidents.map((inc: any) => (
                    <div
                      key={inc.id}
                      style={{
                        padding: '6px 8px',
                        borderRadius: 6,
                        background: '#ffffff',
                        border: `1px solid ${inc.severity === 'critical' ? '#fca5a5' : '#fde68a'}`,
                        fontSize: 12,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                        <Tag
                          color={inc.severity === 'critical' ? 'error' : 'warning'}
                          style={{ marginInlineEnd: 0, fontWeight: 600 }}
                        >
                          {inc.title}
                        </Tag>
                        <span style={{ color: '#64748b', fontSize: 11, whiteSpace: 'nowrap' }}>
                          {inc.opened_at?.slice(5, 16)}
                        </span>
                      </div>
                      {inc.details && (
                        <div style={{ marginTop: 4, color: '#334155' }}>{inc.details}</div>
                      )}
                    </div>
                  ))}
                </Space>
              ) : (
                <Typography.Text style={{ fontSize: 12, color: '#16a34a' }}>
                  Активных неисправностей нет
                </Typography.Text>
              )}
            </Card>

            {/* 10. Заметки */}
            {canViewMaint && (
              <Card
                size="small"
                title="Заметки"
                extra={
                  canEditMaint && (
                    <Button
                      size="small"
                      type="primary"
                      icon={<SaveOutlined />}
                      loading={savingNote}
                      disabled={(cabDetail.notes || '') === noteDraft}
                      onClick={handleSaveNotes}
                    >
                      Сохранить
                    </Button>
                  )
                }
              >
                <Input.TextArea
                  rows={2}
                  placeholder="Заметка по ШУНО..."
                  value={noteDraft}
                  disabled={!canEditMaint}
                  onChange={(e) => setNoteDraft(e.target.value)}
                />
              </Card>
            )}

            {/* 11. Создать наряд-заявку */}
            {canManageWo && (
              <Button
                block
                icon={<ToolOutlined />}
                onClick={() => {
                  woForm.resetFields();
                  woForm.setFieldsValue({
                    title: `Ремонт ШУНО №${cabDetail.shuno_number} (${cabDetail.address})`,
                    priority: cabDetail.door_open ? 'urgent' : 'normal',
                  });
                  setWoModalOpen(true);
                }}
              >
                Создать наряд-заявку для выездной бригады
              </Button>
            )}

            {/* 12. История обслуживания (замена узлов и комплектующих) */}
            {canViewMaint && (
            <Card
              size="small"
              title={`История обслуживания (${cabDetail.maintenance_logs?.length || 0})`}
              extra={
                canEditMaint && (
                  <Button
                    size="small"
                    type={showMaintForm ? 'default' : 'primary'}
                    ghost={!showMaintForm}
                    icon={<PlusOutlined />}
                    onClick={() => {
                      if (!showMaintForm) {
                        setEditingMaintId(null);
                        setMaintParts([]);
                        setMaintComment('');
                        setMaintDate(dayjs());
                        setShowMaintForm(true);
                      } else {
                        setEditingMaintId(null);
                        setShowMaintForm(false);
                      }
                    }}
                  >
                    {showMaintForm ? 'Скрыть' : 'Добавить'}
                  </Button>
                )
              }
            >
              {showMaintForm && (
                <div
                  style={{
                    background: '#f8fafc',
                    border: '1px solid #e2e8f0',
                    borderRadius: 8,
                    padding: 10,
                    marginBottom: 10,
                  }}
                >
                  <Space direction="vertical" size={8} style={{ width: '100%' }}>
                    <Select
                      mode="multiple"
                      allowClear
                      style={{ width: '100%' }}
                      placeholder="Выберите заменённые детали..."
                      value={maintParts}
                      onChange={setMaintParts}
                      options={maintPartOptions}
                    />
                    <Row gutter={8}>
                      <Col span={11}>
                        <DatePicker
                          showTime
                          size="small"
                          style={{ width: '100%' }}
                          format="DD.MM.YYYY HH:mm"
                          value={maintDate}
                          onChange={(v) => v && setMaintDate(v)}
                          allowClear={false}
                        />
                      </Col>
                      <Col span={13}>
                        <Input
                          size="small"
                          placeholder="Комментарий / номинал / сер. №"
                          value={maintComment}
                          onChange={(e) => setMaintComment(e.target.value)}
                        />
                      </Col>
                    </Row>
                    <Button
                      type="primary"
                      size="small"
                      block
                      loading={savingMaint}
                      onClick={handleAddMaintenance}
                    >
                      {editingMaintId ? 'Сохранить изменения' : 'Сохранить запись'}
                    </Button>
                  </Space>
                </div>
              )}

              {cabDetail.maintenance_logs?.length > 0 ? (
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  {cabDetail.maintenance_logs.map((ml: any) => (
                    <div
                      key={ml.id}
                      style={{
                        padding: '6px 8px',
                        borderRadius: 6,
                        border: '1px solid #f1f5f9',
                        background: '#ffffff',
                        fontSize: 12,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                        <span style={{ color: '#64748b' }}>
                          <b>{ml.performed_at}</b>
                          {ml.author_name ? ` · ${ml.author_name}` : ''}
                        </span>
                        <Space size={0}>
                          {canEditMaint && (
                            <Button
                              type="text"
                              size="small"
                              icon={<EditOutlined />}
                              onClick={() => handleStartEditMaintenance(ml)}
                            />
                          )}
                          {canDeleteMaint && (
                            <Popconfirm
                              title="Удалить эту запись из истории?"
                              okText="Удалить"
                              okButtonProps={{ danger: true }}
                              cancelText="Отмена"
                              onConfirm={() => handleDeleteMaintenance(ml.id)}
                            >
                              <Button type="text" danger size="small" icon={<DeleteOutlined />} />
                            </Popconfirm>
                          )}
                        </Space>
                      </div>
                      <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                        {(ml.part_labels || []).map((lbl: string, i: number) => (
                          <Tag key={i} color="geekblue" style={{ marginInlineEnd: 0 }}>
                            {lbl}
                          </Tag>
                        ))}
                      </div>
                      {ml.comment && <div style={{ marginTop: 4, color: '#334155' }}>{ml.comment}</div>}
                    </div>
                  ))}
                </Space>
              ) : (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  Записей о замене деталей пока нет
                </Typography.Text>
              )}
            </Card>
            )}
          </Space>
        )}
      </Drawer>

      {/* Cabinet Create/Edit Modal */}
      <Modal
        title={editingCab ? `Редактирование ШУНО №${editingCab.shuno_number}` : 'Добавление нового ШУНО'}
        open={cabModalOpen}
        onCancel={() => setCabModalOpen(false)}
        width={720}
        footer={
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              {editingCab && canDeleteCab && (
                <Popconfirm
                  title={`Удалить ШУНО №${editingCab.shuno_number} из базы?`}
                  description="Это действие удалит карточку ШУНО и его фидеры."
                  okText="Удалить ШУНО"
                  okButtonProps={{ danger: true }}
                  cancelText="Отмена"
                  onConfirm={async () => {
                    try {
                      await apiFetch(`/api/cabinets/${editingCab.id}`, { method: 'DELETE' });
                      message.success(`ШУНО №${editingCab.shuno_number} удалён`);
                      setCabModalOpen(false);
                      setDrawerOpen(false);
                      setSelectedCabId(null);
                      setCabDetail(null);
                      loadCoreData();
                    } catch (e: any) {
                      message.error(e.message);
                    }
                  }}
                >
                  <Button danger icon={<DeleteOutlined />}>
                    Удалить ШУНО
                  </Button>
                </Popconfirm>
              )}
            </div>
            <Space>
              <Button onClick={() => setCabModalOpen(false)}>Отмена</Button>
              <Button type="primary" onClick={() => cabForm.submit()}>
                Сохранить
              </Button>
            </Space>
          </div>
        }
      >
        <Form form={cabForm} layout="vertical" onFinish={handleSaveCabinet}>
          <Row gutter={12} align="bottom">
            <Col xs={12} sm={6}>
              <Form.Item name="shuno_number" label="Номер ШУНО" rules={[{ required: true }]}>
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={12} sm={8}>
              <Form.Item name="object_name" label="Объект (ТП/ЩУ)">
                <Input placeholder="ЩУ-ТП-214" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={10}>
              <Form.Item name="address" label="Адрес">
                <Input placeholder="ул. Назарбаева, 151" />
              </Form.Item>
            </Col>
            <Col xs={12} sm={6}>
              <Form.Item name="lat" label="Широта" rules={[{ required: true }]}>
                <InputNumber style={{ width: '100%' }} step={0.0001} />
              </Form.Item>
            </Col>
            <Col xs={12} sm={6}>
              <Form.Item name="lon" label="Долгота" rules={[{ required: true }]}>
                <InputNumber style={{ width: '100%' }} step={0.0001} />
              </Form.Item>
            </Col>
            <Col xs={12} sm={6}>
              <Form.Item name="light_count" label="Кол-во свет.">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={12} sm={6}>
              <Form.Item name="rated_power" label="Ср. мощн. (Вт)">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={12} sm={5}>
              <Form.Item name="meter_sid" label="SID Счётчика">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={12} sm={5}>
              <Form.Item name="rcu_sid" label="SID RCU-WM">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={12} sm={4}>
              <Form.Item name="switch_one_sid" label="SID Цепь 1">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={12} sm={4}>
              <Form.Item name="switch_two_sid" label="SID Цепь 2">
                <InputNumber style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={6}>
              <Form.Item name="active_circuit" label="Рабочая цепь" initialValue={1}>
                <Select
                  options={[
                    { value: 1, label: 'Цепь 1' },
                    { value: 2, label: 'Цепь 2' },
                    { value: 3, label: 'Обе цепи (1 и 2)' },
                  ]}
                />
              </Form.Item>
            </Col>
            {editingCab && (
              <Col span={24} style={{ marginBottom: 4 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    Эталонные уставки тока (100% мощность до ночного диммирования):
                  </Typography.Text>
                  <Button
                    size="small"
                    type="dashed"
                    icon={<ThunderboltOutlined />}
                    loading={calibratingSingle}
                    onClick={handleCalibrateSingleCabinet}
                  >
                    Заполнить по вечернему замеру (100%)
                  </Button>
                </div>
              </Col>
            )}
            <Col xs={8}>
              <Form.Item name="ph1_amp" label="Уставка Ф1 (А)">
                <InputNumber style={{ width: '100%' }} step={0.5} />
              </Form.Item>
            </Col>
            <Col xs={8}>
              <Form.Item name="ph2_amp" label="Уставка Ф2 (А)">
                <InputNumber style={{ width: '100%' }} step={0.5} />
              </Form.Item>
            </Col>
            <Col xs={8}>
              <Form.Item name="ph3_amp" label="Уставка Ф3 (А)">
                <InputNumber style={{ width: '100%' }} step={0.5} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="schedule_mode" label="Режим расписания">
                <Select
                  options={[
                    { value: 'mcc_default', label: 'Расписание MCC Energy 6 (по умолчанию)' },
                    { value: 'custom', label: 'Индивидуальное расписание Jaryq v2' },
                  ]}
                />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item name="custom_schedule_id" label="Индивидуальное расписание">
                <Select
                  allowClear
                  options={schedules.map((s) => ({ value: s.id, label: s.name }))}
                />
              </Form.Item>
            </Col>
          </Row>
          <Space size={16} wrap>
            <Form.Item name="ph1_active" valuePropName="checked" noStyle>
              <Checkbox>Фаза 1 активна</Checkbox>
            </Form.Item>
            <Form.Item name="ph2_active" valuePropName="checked" noStyle>
              <Checkbox>Фаза 2 активна</Checkbox>
            </Form.Item>
            <Form.Item name="ph3_active" valuePropName="checked" noStyle>
              <Checkbox>Фаза 3 активна</Checkbox>
            </Form.Item>
            <Form.Item name="photorelay_mode" valuePropName="checked" noStyle>
              <Checkbox>Работает через фотореле</Checkbox>
            </Form.Item>
            <Form.Item name="is_enabled" valuePropName="checked" noStyle>
              <Checkbox>Опрос/диагностика включены</Checkbox>
            </Form.Item>
          </Space>
        </Form>
      </Modal>

      {/* Group Switch Modal */}
      <Modal
        title="Групповое оперативное управление ШУНО"
        open={groupSwitchModal}
        onCancel={() => setGroupSwitchModal(false)}
        onOk={() => groupSwitchForm.submit()}
        okText="Подтвердить"
        okButtonProps={{ danger: true }}
        cancelText="Отмена"
      >
        <Form form={groupSwitchForm} layout="vertical" onFinish={handleGroupSwitch}>
          <Form.Item name="scope" label="Охват переключения" rules={[{ required: true }]}>
            <Select
              options={[
                { value: 'group', label: 'Выбранная группа / район' },
                { value: 'all', label: `Все ШУНО города (${cabinets.length} шт.)` },
              ]}
            />
          </Form.Item>
          <Form.Item noStyle shouldUpdate={(prev, cur) => prev.scope !== cur.scope}>
            {({ getFieldValue }) =>
              getFieldValue('scope') === 'group' ? (
                <Form.Item name="group_id" label="Выберите группу ШУНО" rules={[{ required: true }]}>
                  <Select
                    options={groups.map((g) => ({ value: g.id, label: `${g.name} (${g.cabinet_ids.length} ШУНО)` }))}
                  />
                </Form.Item>
              ) : null
            }
          </Form.Item>
          <Form.Item name="circuits" label="Цепи управления" rules={[{ required: true }]}>
            <Checkbox.Group
              options={[
                { label: 'Рабочая цепь (из паспорта каждого ШУНО)', value: 0 },
                { label: 'Принудительно Цепь 1', value: 1 },
                { label: 'Принудительно Цепь 2', value: 2 },
              ]}
            />
          </Form.Item>
          <Form.Item name="action" label="Действие" rules={[{ required: true }]}>
            <Segmented
              block
              options={[
                { label: 'ВКЛЮЧИТЬ (ON)', value: 'ON' },
                { label: 'ОТКЛЮЧИТЬ (OFF)', value: 'OFF' },
              ]}
            />
          </Form.Item>
        </Form>
      </Modal>

      {/* Create Work Order Modal */}
      <Modal
        title="Новый наряд-заявка на ремонт"
        open={woModalOpen}
        onCancel={() => setWoModalOpen(false)}
        onOk={() => woForm.submit()}
        okText="Создать и уведомить бригаду"
        cancelText="Отмена"
      >
        <Form form={woForm} layout="vertical" onFinish={handleCreateWorkOrder}>
          <Form.Item name="title" label="Краткая суть работ" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="description" label="Подробное описание / комментарий диспетчера">
            <Input.TextArea rows={3} />
          </Form.Item>
          <Row gutter={12}>
            <Col span={12}>
              <Form.Item name="priority" label="Приоритет">
                <Select
                  options={[
                    { value: 'low', label: 'Низкий' },
                    { value: 'normal', label: 'Обычный' },
                    { value: 'high', label: 'Высокий' },
                    { value: 'urgent', label: 'Аварийный (срочно)' },
                  ]}
                />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="assigned_to_id" label="Назначить исполнителя / бригаду">
                <Select
                  allowClear
                  placeholder="Выберите сотрудника"
                  options={brigades.map((b) => ({
                    value: b.id,
                    label: `${b.full_name} (${b.role_name})`,
                  }))}
                />
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </Modal>

      <PhaseHistoryModal
        open={phaseChartState.open}
        onClose={() => setPhaseChartState((prev) => ({ ...prev, open: false }))}
        cabinet={cabDetail}
        kind={phaseChartState.kind}
        initialPhase={phaseChartState.phase}
      />
    </div>
  );
};
