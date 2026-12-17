import React, { useEffect, useState } from 'react';
import { Badge, Button, Drawer, Layout, Menu, Space, Tag, Typography } from 'antd';
import {
  AlertOutlined,
  BarChartOutlined,
  ClusterOutlined,
  EnvironmentOutlined,
  LogoutOutlined,
  MenuOutlined,
  QuestionCircleOutlined,
  SettingOutlined,
  ThunderboltFilled,
  ToolOutlined,
} from '@ant-design/icons';
import {
  apiFetch,
  clearAuthSession,
  connectRealtimeWs,
  getStoredUser,
  getToken,
  hasPerm,
  setAuthSession,
  UserInfo,
} from './api';
import { LoginPage } from './pages/LoginPage';
import { MapDashboardPage } from './pages/MapDashboardPage';
import { GroupsSchedulesPage } from './pages/GroupsSchedulesPage';
import { IncidentsOrdersPage } from './pages/IncidentsOrdersPage';
import { MaintenancePage } from './pages/MaintenancePage';
import { ReportsPage } from './pages/ReportsPage';
import { AdminPage } from './pages/AdminPage';
import { HelpDrawer, HelpSectionItem } from './components/HelpDrawer';

const { Content } = Layout;

const VALID_TABS = new Set(['map', 'groups', 'incidents', 'maintenance', 'reports', 'admin']);

function readInitialTab(): string {
  const h = (window.location.hash || '').replace(/^#\/?/, '').trim();
  return VALID_TABS.has(h) ? h : 'map';
}

export const App: React.FC = () => {
  const [user, setUser] = useState<UserInfo | null>(getStoredUser());
  const [activeTab, setActiveTabState] = useState<string>(readInitialTab);

  const setActiveTab = (nextTab: string) => {
    setActiveTabState(nextTab);
    const nextHash = `#${nextTab}`;
    if (window.location.hash !== nextHash) {
      window.history.replaceState(null, '', nextHash);
    }
  };
  const [navOpen, setNavOpen] = useState<boolean>(false);
  const [helpOpen, setHelpOpen] = useState<boolean>(false);
  const [wsTick, setWsTick] = useState<number>(0);
  const [lastCmdProgress, setLastCmdProgress] = useState<any>(null);
  const [activeIncidents, setActiveIncidents] = useState<number>(0);
  const [focusCabinetReq, setFocusCabinetReq] = useState<{ cabinetId: number; ts: number } | null>(null);

  const openCabinetOnMap = (cabinetId?: number | null) => {
    if (!cabinetId) return;
    setFocusCabinetReq({ cabinetId, ts: Date.now() });
    setActiveTab('map');
  };

  useEffect(() => {
    if (!getToken()) {
      setUser(null);
      return;
    }
    apiFetch<UserInfo>('/api/auth/me')
      .then((u) => {
        setAuthSession(getToken()!, u);
        setUser(u);
        if (u.role_code === 'brigade' && !window.location.hash) {
          setActiveTab('incidents');
        }
      })
      .catch(() => setUser(null));
  }, []);

  useEffect(() => {
    if (!user) return;
    apiFetch('/api/dashboard/summary')
      .then((s) => setActiveIncidents(s.active_incidents_total || 0))
      .catch(() => {});

    const disconnect = connectRealtimeWs((type, data) => {
      if (type === 'sync_tick') {
        setWsTick((x) => x + 1);
        if (typeof data?.active_incidents === 'number') {
          setActiveIncidents(data.active_incidents);
        }
      } else if (type === 'ws_reconnected') {
        setWsTick((x) => x + 1);
        apiFetch('/api/dashboard/summary')
          .then((s) => setActiveIncidents(s.active_incidents_total || 0))
          .catch(() => {});
      } else if (type === 'command_progress') {
        setLastCmdProgress(data);
      }
    });
    return disconnect;
  }, [user]);

  if (!user) {
    return <LoginPage onLogin={(u) => setUser(u)} />;
  }

  const canViewMap = hasPerm(user, 'cabinets_view');
  const canViewGroups =
    hasPerm(user, 'groups_schedules_view') ||
    hasPerm(user, 'control_group') ||
    hasPerm(user, 'schedules_manage');
  const canViewIncOrWo =
    hasPerm(user, 'incidents_view') || hasPerm(user, 'work_orders_view') || hasPerm(user, 'reports_view');
  const canViewMaint = hasPerm(user, 'maintenance_view');
  const canViewReports = hasPerm(user, 'reports_view');
  const canViewAdmin =
    user.role_code === 'admin' ||
    hasPerm(user, 'users_manage') ||
    hasPerm(user, 'settings_manage') ||
    hasPerm(user, 'rules_manage') ||
    hasPerm(user, 'sensors_manage') ||
    hasPerm(user, 'audit_view');

  const menuItems = [
    ...(canViewMap
      ? [
          {
            key: 'map',
            icon: <EnvironmentOutlined />,
            label: 'ГИС-Карта и ШУНО',
          },
        ]
      : []),
    ...(canViewGroups
      ? [
          {
            key: 'groups',
            icon: <ClusterOutlined />,
            label: 'Группы и Расписания',
          },
        ]
      : []),
    ...(canViewIncOrWo
      ? [
          {
            key: 'incidents',
            icon: <AlertOutlined />,
            label: (
              <Space size={6}>
                <span>Аварии и отчёт</span>
                {activeIncidents > 0 && <Badge count={activeIncidents} overflowCount={999} size="small" />}
              </Space>
            ),
          },
        ]
      : []),
    ...(canViewMaint
      ? [
          {
            key: 'maintenance',
            icon: <ToolOutlined />,
            label: 'История обслуживания',
          },
        ]
      : []),
    ...(canViewReports
      ? [
          {
            key: 'reports',
            icon: <BarChartOutlined />,
            label: 'Показания и потребление',
          },
        ]
      : []),
    ...(canViewAdmin
      ? [
          {
            key: 'admin',
            icon: <SettingOutlined />,
            label: 'Администрирование',
          },
        ]
      : []),
  ];

  const tabTitles: Record<string, string> = {
    map: 'ГИС-Карта и ШУНО',
    groups: 'Группы и Расписания',
    incidents: 'Аварии и отчёт',
    maintenance: 'История обслуживания',
    reports: 'Показания и потребление',
    admin: 'Администрирование',
  };

  const availableHelpTabs: HelpSectionItem[] = [
    ...(canViewMap ? [{ key: 'map', label: tabTitles.map }] : []),
    ...(canViewGroups ? [{ key: 'groups', label: tabTitles.groups }] : []),
    ...(canViewIncOrWo ? [{ key: 'incidents', label: tabTitles.incidents }] : []),
    ...(canViewMaint ? [{ key: 'maintenance', label: tabTitles.maintenance }] : []),
    ...(canViewReports ? [{ key: 'reports', label: tabTitles.reports }] : []),
    ...(canViewAdmin ? [{ key: 'admin', label: tabTitles.admin }] : []),
  ];

  return (
    <Layout style={{ minHeight: '100vh' }}>
      {/* Top Integrated Bar for Non-Map Pages */}
      {activeTab !== 'map' && (
        <div
          className="app-header-bar"
          style={{
            position: 'sticky',
            top: 0,
            zIndex: 900,
            height: 52,
            padding: '0 16px',
            background: '#ffffff',
            borderBottom: '1px solid #e2e8f0',
            display: 'flex',
            alignItems: 'center',
            gap: 12,
          }}
        >
          <Button icon={<MenuOutlined />} onClick={() => setNavOpen(true)} />
          <Typography.Text strong style={{ fontSize: 16 }}>
            {tabTitles[activeTab] || 'Jaryq v2'}
          </Typography.Text>
          <Button
            icon={<QuestionCircleOutlined />}
            title="Справка по разделу"
            onClick={() => setHelpOpen(true)}
            style={{ marginLeft: 'auto' }}
          >
            <span className="hide-on-mobile">Справка</span>
          </Button>
        </div>
      )}

      {/* Collapsible Side Navigation Drawer */}
      <Drawer
        placement="left"
        open={navOpen}
        onClose={() => setNavOpen(false)}
        width={280}
        styles={{ body: { padding: 0, display: 'flex', flexDirection: 'column', height: '100%' } }}
        title={
          <Space>
            <ThunderboltFilled style={{ color: '#0284c7', fontSize: 20 }} />
            <div>
              <Typography.Text strong style={{ fontSize: 16 }}>
                Jaryq v2
              </Typography.Text>
              <div style={{ fontSize: 11, color: '#64748b', fontWeight: 400 }}>АСУНО г. Уральск</div>
            </div>
          </Space>
        }
      >
        <Menu
          mode="inline"
          selectedKeys={[activeTab]}
          onClick={(e) => {
            setActiveTab(e.key);
            setNavOpen(false);
          }}
          items={menuItems}
          style={{ borderRight: 'none', flex: 1, paddingTop: 8 }}
        />

        <div
          style={{
            padding: 16,
            borderTop: '1px solid #e2e8f0',
            background: '#f8fafc',
          }}
        >
          <div style={{ marginBottom: 8 }}>
            <Typography.Text strong style={{ display: 'block', fontSize: 13 }}>
              {user.full_name}
            </Typography.Text>
            <Tag color="blue" style={{ marginTop: 4 }}>
              {user.role_name}
            </Tag>
          </div>
          <Button
            block
            icon={<LogoutOutlined />}
            onClick={() => {
              setNavOpen(false);
              clearAuthSession();
              setUser(null);
            }}
          >
            Выйти
          </Button>
        </div>
      </Drawer>

      <Content
        style={{
          background: '#f8fafc',
          minHeight: activeTab === 'map' ? '100dvh' : 'calc(100vh - 52px)',
          height: activeTab === 'map' ? '100dvh' : undefined,
          overflow: activeTab === 'map' ? 'hidden' : undefined,
        }}
      >
        {activeTab === 'map' && (
          <MapDashboardPage
            user={user}
            wsTick={wsTick}
            lastCmdProgress={lastCmdProgress}
            focusCabinetReq={focusCabinetReq}
            onClearFocusCabinet={() => setFocusCabinetReq(null)}
            onOpenNav={() => setNavOpen(true)}
            onOpenHelp={() => setHelpOpen(true)}
            onOpenIncidents={canViewIncOrWo ? () => setActiveTab('incidents') : undefined}
          />
        )}
        {activeTab === 'groups' && <GroupsSchedulesPage user={user} />}
        {activeTab === 'incidents' && (
          <IncidentsOrdersPage
            user={user}
            wsTick={wsTick}
            onOpenCabinetOnMap={canViewMap ? openCabinetOnMap : undefined}
          />
        )}
        {activeTab === 'maintenance' && (
          <MaintenancePage user={user} onOpenCabinetOnMap={canViewMap ? openCabinetOnMap : undefined} />
        )}
        {activeTab === 'reports' && (
          <ReportsPage onOpenCabinetOnMap={canViewMap ? openCabinetOnMap : undefined} />
        )}
        {activeTab === 'admin' && <AdminPage user={user} />}
      </Content>

      <HelpDrawer
        open={helpOpen}
        onClose={() => setHelpOpen(false)}
        activeTab={activeTab}
        availableTabs={availableHelpTabs}
      />
    </Layout>
  );
};
