import React from 'react';
import ReactDOM from 'react-dom/client';
import { ConfigProvider } from 'antd';
import ruRU from 'antd/locale/ru_RU';
import dayjs from 'dayjs';
import 'dayjs/locale/ru';
import './styles.css';
import { App } from './App';

dayjs.locale('ru');

// Разрешаем масштабирование (pinch-zoom / Ctrl+wheel) только внутри ГИС-карты (.leaflet-container).
// Панель фильтров (Toolbar), нижняя панель KPI и шапка навигации остаются в неизменном масштабе.
const preventPageZoom = (ev: Event) => {
  ev.preventDefault();
};
document.addEventListener('gesturestart', preventPageZoom, { passive: false });
document.addEventListener('gesturechange', preventPageZoom, { passive: false });
document.addEventListener('gestureend', preventPageZoom, { passive: false });

document.addEventListener(
  'touchmove',
  (ev: TouchEvent) => {
    if (ev.touches.length > 1) {
      const target = ev.target as HTMLElement | null;
      if (!target || !target.closest('.leaflet-container')) {
        ev.preventDefault();
      }
    }
  },
  { passive: false }
);

document.addEventListener(
  'wheel',
  (ev: WheelEvent) => {
    if (ev.ctrlKey) {
      const target = ev.target as HTMLElement | null;
      if (!target || !target.closest('.leaflet-container')) {
        ev.preventDefault();
      }
    }
  },
  { passive: false }
);

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={ruRU}
      theme={{
        token: {
          colorPrimary: '#0284c7',
          borderRadius: 8,
        },
      }}
    >
      <App />
    </ConfigProvider>
  </React.StrictMode>
);
