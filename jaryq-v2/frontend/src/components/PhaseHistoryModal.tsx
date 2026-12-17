import React, { useEffect, useRef, useState } from 'react';
import dayjs from 'dayjs';
import { Empty, Modal, Segmented, Spin, message } from 'antd';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiFetch } from '../api';

export type PhaseChartKind = 'current' | 'voltage';
export type PhaseSelection = '1' | '2' | '3' | 'all';

interface Props {
  open: boolean;
  onClose: () => void;
  cabinet: any | null;
  kind: PhaseChartKind;
  initialPhase: PhaseSelection;
}

const PHASE_LINES = {
  current: [
    { key: 'I1', phase: '1' as const, label: 'Ф1 (А)', color: '#dc2626' },
    { key: 'I2', phase: '2' as const, label: 'Ф2 (А)', color: '#16a34a' },
    { key: 'I3', phase: '3' as const, label: 'Ф3 (А)', color: '#2563eb' },
  ],
  voltage: [
    { key: 'U1', phase: '1' as const, label: 'Ф1 (В)', color: '#ef4444' },
    { key: 'U2', phase: '2' as const, label: 'Ф2 (В)', color: '#eab308' },
    { key: 'U3', phase: '3' as const, label: 'Ф3 (В)', color: '#0284c7' },
  ],
};

export const PhaseHistoryModal: React.FC<Props> = ({
  open,
  onClose,
  cabinet,
  kind,
  initialPhase,
}) => {
  const [phase, setPhase] = useState<PhaseSelection>(initialPhase);
  const [points, setPoints] = useState<any[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const scrollWrapRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setPhase(initialPhase);
  }, [initialPhase, kind, open]);

  // На мобильном экране при открытии/загрузке графика сразу прокручиваем вправо — к последнему дню
  useEffect(() => {
    if (!open || loading || points.length === 0) return;
    const scrollToRight = () => {
      const el = scrollWrapRef.current;
      if (el) {
        el.scrollLeft = el.scrollWidth;
      }
    };
    const raf = window.requestAnimationFrame(scrollToRight);
    const timer = window.setTimeout(scrollToRight, 120);
    return () => {
      window.cancelAnimationFrame(raf);
      window.clearTimeout(timer);
    };
  }, [open, loading, points.length, phase, kind]);

  useEffect(() => {
    if (!open || !cabinet?.id) return;
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      try {
        const dtTo = dayjs().format('YYYY-MM-DD');
        const dtFrom = dayjs().subtract(5, 'day').format('YYYY-MM-DD');
        const q = new URLSearchParams({ dt_from: dtFrom, dt_to: dtTo }).toString();
        const res = await apiFetch(`/api/reports/charts/${cabinet.id}?${q}`);
        if (!cancelled) {
          setPoints(res.points || []);
        }
      } catch (e: any) {
        if (!cancelled) {
          message.error(e.message || 'Не удалось загрузить историю замеров');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    load();
    return () => {
      cancelled = true;
    };
  }, [open, cabinet?.id]);

  const isCurrent = kind === 'current';
  const unit = isCurrent ? 'А' : 'В';
  const linesToRender =
    phase === 'all'
      ? PHASE_LINES[kind]
      : PHASE_LINES[kind].filter((l) => l.phase === phase);

  // Паспортная уставка тока выбранной фазы (пунктир)
  const setpointAmp: number | null =
    isCurrent && phase !== 'all' && cabinet
      ? Number(
          phase === '1'
            ? cabinet.ph1_amp
            : phase === '2'
              ? cabinet.ph2_amp
              : cabinet.ph3_amp
        ) || null
      : null;

  const titlePrefix = isCurrent ? 'График тока' : 'График напряжения';
  const title = cabinet
    ? `${titlePrefix} — ШУНО №${cabinet.shuno_number}${cabinet.object_name ? ` (${cabinet.object_name})` : ''} · последние 5 дней`
    : titlePrefix;

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={880}
      style={{ maxWidth: 'calc(100vw - 16px)' }}
      destroyOnClose
      title={title}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 8,
          marginBottom: 14,
        }}
      >
        <Segmented
          value={phase}
          onChange={(v) => setPhase(v as PhaseSelection)}
          options={[
            { label: 'Ф1', value: '1' },
            { label: 'Ф2', value: '2' },
            { label: 'Ф3', value: '3' },
            { label: 'Все 3 фазы', value: 'all' },
          ]}
        />
        {setpointAmp !== null && setpointAmp > 0 && (
          <span style={{ fontSize: 12, color: '#64748b' }}>
            Уставка Ф{phase}: <b>{setpointAmp} А</b> (пунктир)
          </span>
        )}
      </div>

      <Spin spinning={loading}>
        {points.length > 0 ? (
          <div
            ref={scrollWrapRef}
            style={{ width: '100%', overflowX: 'auto', WebkitOverflowScrolling: 'touch' }}
          >
            <div style={{ minWidth: 760, height: 340 }}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={points} margin={{ top: 10, right: 6, left: 16, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis
                    dataKey="time"
                    tick={{ fontSize: 11 }}
                    minTickGap={36}
                    tickFormatter={(v: string) =>
                      typeof v === 'string' && v.length >= 16
                        ? `${v.slice(8, 10)}.${v.slice(5, 7)} ${v.slice(11, 16)}`
                        : v
                    }
                  />
                  <YAxis orientation="right" domain={isCurrent ? [0, 'auto'] : ['auto', 'auto']} />
                  <Tooltip
                    formatter={(value: any, name: any) => [`${value} ${unit}`, name]}
                    labelFormatter={(lbl) => `Замер: ${lbl}`}
                  />
                  <Legend />
                  {isCurrent && setpointAmp !== null && setpointAmp > 0 && (
                    <ReferenceLine
                      y={setpointAmp}
                      stroke="#f59e0b"
                      strokeDasharray="6 4"
                      strokeWidth={1.5}
                      label={{
                        value: `Уставка ${setpointAmp} А`,
                        position: 'insideTopRight',
                        fill: '#b45309',
                        fontSize: 11,
                      }}
                    />
                  )}
                  {!isCurrent && (
                    <ReferenceLine
                      y={230}
                      stroke="#64748b"
                      strokeDasharray="6 4"
                      strokeWidth={1.2}
                      label={{
                        value: '230 В',
                        position: 'insideTopRight',
                        fill: '#64748b',
                        fontSize: 11,
                      }}
                    />
                  )}
                  {linesToRender.map((ln) => (
                    <Line
                      key={ln.key}
                      type="linear"
                      dataKey={ln.key}
                      name={ln.label}
                      stroke={ln.color}
                      strokeWidth={2}
                      dot={false}
                      isAnimationActive={false}
                    />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        ) : (
          <div style={{ height: 240, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <Empty
              description={loading ? 'Загрузка данных...' : 'Нет архивных замеров за последние 5 дней'}
              image={Empty.PRESENTED_IMAGE_SIMPLE}
            />
          </div>
        )}
      </Spin>
    </Modal>
  );
};
