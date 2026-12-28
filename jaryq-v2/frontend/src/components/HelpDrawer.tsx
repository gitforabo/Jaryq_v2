import React, { useEffect, useState } from 'react';
import { Alert, Divider, Drawer, Select, Space, Typography } from 'antd';
import { QuestionCircleOutlined } from '@ant-design/icons';

export interface HelpSectionItem {
  key: string;
  label: string;
}

interface Props {
  open: boolean;
  onClose: () => void;
  activeTab: string;
  availableTabs: HelpSectionItem[];
}

const LegendShunoBox: React.FC<{
  bg: string;
  border?: string;
  color?: string;
  text: string;
  blink?: boolean;
  badge?: { text: string; bg: string };
}> = ({ bg, border = '1px solid #ffffff', color = '#ffffff', text, blink, badge }) => (
  <span
    className={blink ? 'shuno-leak-blink' : ''}
    style={{
      position: 'relative',
      display: 'inline-flex',
      alignItems: 'center',
      justifyContent: 'center',
      width: 30,
      height: 19,
      borderRadius: 4,
      background: bg,
      border,
      color,
      fontSize: 10,
      fontWeight: 700,
      flexShrink: 0,
      boxShadow: '0 1px 3px rgba(15,23,42,0.2)',
    }}
  >
    {text}
    {badge && (
      <span
        style={{
          position: 'absolute',
          top: -6,
          right: -7,
          padding: '0 3px',
          height: 12,
          lineHeight: '10px',
          fontSize: 8,
          fontWeight: 800,
          borderRadius: 3,
          background: badge.bg,
          color: '#ffffff',
          border: '1px solid #ffffff',
        }}
      >
        {badge.text}
      </span>
    )}
  </span>
);

const LegendLine: React.FC<{ color: string }> = ({ color }) => (
  <span
    style={{
      display: 'inline-block',
      width: 26,
      height: 4,
      borderRadius: 2,
      background: color,
      flexShrink: 0,
    }}
  />
);

export const HelpDrawer: React.FC<Props> = ({ open, onClose, activeTab, availableTabs }) => {
  const [sectionKey, setSectionKey] = useState<string>(activeTab);

  useEffect(() => {
    if (open) {
      const allowed = availableTabs.some((t) => t.key === activeTab);
      setSectionKey(allowed ? activeTab : availableTabs[0]?.key || 'map');
    }
  }, [open, activeTab, availableTabs]);

  const renderSectionContent = () => {
    switch (sectionKey) {
      case 'map':
        return (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Typography.Paragraph style={{ marginBottom: 0 }}>
              Интерактивная ГИС-карта всех шкафов управления наружным освещением (ШУНО) г. Уральск в реальном времени.
              Обновление данных происходит автоматически каждую минуту (и мгновенно после ручных команд).
            </Typography.Paragraph>

            <div>
              <Typography.Text strong>Значки ШУНО на карте (легенда)</Typography.Text>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <LegendShunoBox bg="#16a34a" text="12" />
                  <span><b>Зелёный</b> — ШУНО на связи и <b>включён (ВКЛ)</b>.</span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <LegendShunoBox bg="#64748b" text="12" />
                  <span><b>Серый</b> — ШУНО на связи и <b>выключен (ВЫКЛ)</b>.</span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <LegendShunoBox bg="#facc15" color="#1e293b" text="12" />
                  <span><b>Жёлтый</b> — <b>Нет связи</b> (нет связи с терминалом ШУНО либо нет данных от счётчика дольше порога «Потеряна связь с ШУНО» в Правилах диагностики).</span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <LegendShunoBox bg="#16a34a" border="2.5px solid #dc2626" text="12" />
                  <span><b>Красная рамка</b> — не горят светильники, отключён автомат или превышение уставки тока.</span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <LegendShunoBox bg="#64748b" border="2px solid #dc2626" text="12" blink />
                  <span><b>Красное мигание</b> — несанкционированная нагрузка (ток) при выключенном ШУНО.</span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <LegendShunoBox bg="#16a34a" text="12" badge={{ text: 'УК', bg: '#ea580c' }} />
                  <span>Метка <b>УК</b> — режим «Управление командой» (ручное управление вне авто-расписания).</span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <LegendShunoBox bg="#16a34a" text="12" badge={{ text: 'Ф', bg: '#0284c7' }} />
                  <span>Метка <b>Ф</b> — работа через автономное <b>Фотореле</b> (статус ВКЛ/ВЫКЛ определяется по фактическому току &gt; 1.2 А, допуск срабатывания ±60 мин от графика МЦУ).</span>
                </div>
              </div>
            </div>

            <Divider style={{ margin: '4px 0' }} />

            <div>
              <Typography.Text strong>Линии питания (Фидеры)</Typography.Text>
              <Typography.Paragraph style={{ fontSize: 13, color: '#475569', marginTop: 4, marginBottom: 8 }}>
                По умолчанию скрыты, включаются кнопкой <b>«Фидеры»</b>. Цвет линии повторяет статус своего ШУНО:
              </Typography.Paragraph>
              <Space wrap size={12}>
                <Space size={6}><LegendLine color="#16a34a" /><span>ВКЛ</span></Space>
                <Space size={6}><LegendLine color="#64748b" /><span>ВЫКЛ</span></Space>
                <Space size={6}><LegendLine color="#eab308" /><span>Нет связи</span></Space>
                <Space size={6}><LegendLine color="#dc2626" /><span>Авария / Автомат</span></Space>
              </Space>
              <Typography.Paragraph style={{ fontSize: 12.5, color: '#64748b', marginTop: 6, marginBottom: 0 }}>
                Левый клик по фидеру открывает карточку ШУНО. Правый клик (для Инженера/Админа) — удаление ветки.
                Чтобы нарисовать новый фидер: <b>Изменить → Нарисовать фидер</b> → сначала кликните по иконке ШУНО на карте, затем проложите точки линии и нажмите <b>Сохранить фидер</b>.
              </Typography.Paragraph>
            </div>

            <Divider style={{ margin: '4px 0' }} />

            <div>
              <Typography.Text strong>Фильтры, карточка ШУНО и графики</Typography.Text>
              <ul style={{ paddingLeft: 18, marginTop: 6, marginBottom: 0, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 5 }}>
                <li>
                  <b>Фильтры карты</b> — быстрый отбор по статусу (ВКЛ / ВЫКЛ / Нет связи / Аварии), поиск по номеру или адресу и фильтр <b>«Сегодня»</b> (ШУНО с авариями за последние 24 ч).
                </li>
                <li>
                  <b>Мигающее красным «Время показаний»</b> — показания счётчика отсутствуют или не обновлялись дольше порога <b>«Потеряна связь с ШУНО»</b> (задаётся в Правилах диагностики аварий).
                </li>
                <li>
                  <b>Мигающие фазы U / I</b> — выход напряжения или тока на конкретной фазе за пороги правил диагностики.
                </li>
                <li>
                  <b>График тока и напряжения (5 дней)</b> — открывается сразу на последнем дне со шкалой справа для удобного просмотра на мобильных устройствах.
                </li>
                <li>
                  <b>Паспорт → Заполнить по вечернему замеру (100%)</b> — автоматически подставляет средние фазные токи из окна 40–180 мин после вечернего ВКЛ (до диммирования); также можно выбрать рабочую цепь (Цепь 1 / Цепь 2 / Цепь 1+2).
                </li>
                <li>
                  <b>Заметки и История обслуживания</b> внизу карточки полностью синхронизированы с разделом «История обслуживания».
                </li>
              </ul>
            </div>
          </Space>
        );

      case 'groups':
        return (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Typography.Paragraph style={{ marginBottom: 0 }}>
              Раздел для объединения ШУНО в логические группы (районы, магистрали), просмотра городского расписания и управления индивидуальными расписаниями.
            </Typography.Paragraph>

            <ul style={{ paddingLeft: 18, margin: 0, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <li>
                <b>Группы и районы ШУНО</b> — создание произвольных групп ШУНО и массовое оперативное переключение <b>ВКЛ все / ВЫКЛ все</b> по рабочей цепи каждого шкафа (доступно Инженеру и Админу).
              </li>
              <li>
                <b>Текущее расписание</b> — годовой график наружного освещения г. Уральск (365 дней) с отображением времени утреннего ОТКЛ, вечернего ВКЛ, длительности горения и выгрузкой в <b>Excel / PDF</b>.
              </li>
              <li>
                <b>Индивидуальные и сумеречные расписания</b> — собственные графики Jaryq v2 (фиксированные или по гражданским сумеркам Уральска со смещением в минутах). Срабатывают в 20-минутном окне для активных ШУНО в обычном режиме (шкафы на <b>Фотореле</b> и отключённые из мониторинга пропускаются). Активируются тумблером в «Администрировании».
              </li>
              <li>
                <b>Подстраховка режима «УК»</b> — при включении в «Администрировании» автоматически переключает ШУНО, оставшиеся в ручном режиме (<code>CTLMODE = 0</code>), через +3 минуты после городского расписания MCC.
              </li>
              <li>
                <b>Журнал команд телеуправления</b> — история всех отправленных команд ВКЛ/ВЫКЛ, статус доставки и подтверждение по реле и току.
              </li>
            </ul>
          </Space>
        );

      case 'incidents':
        return (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Typography.Paragraph style={{ marginBottom: 0 }}>
              Центр оперативной диагностики неисправностей и управления выездными ремонтными бригадами. Клик по ШУНО в любой таблице сразу переносит на <b>ГИС-карту</b> и открывает карточку этого шкафа.
            </Typography.Paragraph>

            <div>
              <Typography.Text strong>Вкладка «Аварии и уведомления»</Typography.Text>
              <ul style={{ paddingLeft: 18, marginTop: 6, marginBottom: 0, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 6 }}>
                <li>
                  Большинство аварий закрываются <b>автоматически</b> при возврате параметров в норму. При переходе ШУНО в статус <b>«Нет связи»</b> (или исключении из мониторинга) устаревшие электрические аварии закрываются автоматически, а тревоги «Потеряна связь с ШУНО» и «Открыта дверь» сохраняются.
                </li>
                <li>
                  <b>«Отключён автомат»</b> и <b>«Не горят светильники»</b> удерживаются днём при выключенном ШУНО, чтобы бригады видели их в рабочее время, и снимаются после проверки под нагрузкой (или вручную кнопкой «Закрыть»).
                </li>
                <li>
                  <b>Алгоритм «Не горят светильники»</b>: работает строго в вечернем окне <b>40–180 мин после включения</b> (до ночного диммирования), сравнивает <b>сумму токов активных фаз</b> с суммой уставок с двусторонней поправкой на напряжение (относительно 220 В), допуском <b>10%</b> и подтверждением по <b>2 замерам счётчика подряд</b>. Если бригада включила ШУНО днём после ремонта и ток в норме — авария закрывается сразу.
                </li>
                <li>
                  Выделенные галочками аварии можно сразу распечатать в <b>PDF-заявку на ремонт</b> или превратить в наряд-заявку для бригады.
                </li>
              </ul>
            </div>

            <Divider style={{ margin: '4px 0' }} />

            <div>
              <Typography.Text strong>Вкладка «Наряды-заявки на ремонт»</Typography.Text>
              <ul style={{ paddingLeft: 18, marginTop: 6, marginBottom: 0, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 6 }}>
                <li>
                  Диспетчер/Инженер создаёт заявку и назначает бригаду; бригада получает уведомление в <b>Telegram-бот</b>, принимает заявку в работу, прикладывает фотоотчёт (JPEG/PNG/WebP до 10 МБ) и закрывает её.
                </li>
              </ul>
            </div>

            <Divider style={{ margin: '4px 0' }} />

            <div>
              <Typography.Text strong>Вкладка «Отчёт по нештатным ситуациям»</Typography.Text>
              <ul style={{ paddingLeft: 18, marginTop: 6, marginBottom: 0, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 6 }}>
                <li>
                  Сводные KPI за период (события, уникальные ШУНО, суммарный простой и среднее время устранения MTTR), динамика по дням, структура по типам аварий, <b>ТОП-15 проблемных ШУНО</b>, настраиваемая пагинация (10 / 25 / 50 / 100 строк) и выгрузка журнала в Excel/PDF.
                </li>
              </ul>
            </div>
          </Space>
        );

      case 'maintenance':
        return (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Typography.Paragraph style={{ marginBottom: 0 }}>
              Учёт выполненных работ по замене оборудования в шкафах ШУНО, аналитика надёжности комплектующих, оперативные заметки и реестр SIM-карт. Клик по ШУНО в таблицах переносит прямо на <b>ГИС-карту</b> с открытием его карточки.
            </Typography.Paragraph>

            <ul style={{ paddingLeft: 18, margin: 0, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <li>
                <b>Журнал обслуживания</b> — фильтрация по периоду, номеру ШУНО, тексту и быстрым тегам деталей; добавление/редактирование записей; выгрузка выборки в <b>Excel</b> и <b>PDF</b>.
              </li>
              <li>
                <b>Справочник деталей</b> (кнопка «Детали» или «+ добавить новую позицию») — помимо 9 базовых узлов (RSU, Пускатель, Фотореле, Счётчик, Автомат и др.) можно добавлять свои позиции; они сразу появляются и в карточке ШУНО на карте.
              </li>
              <li>
                <b>Аналитика по заменам</b> — показатели KPI, графики частоты замен по видам деталей и по месяцам, а также <b>ТОП проблемных ШУНО</b> с повторными поломками.
              </li>
              <li>
                <b>Заметки</b> — сводный реестр всех текстовых заметок по шкафам (полностью синхронизирован с блоком «Заметки» внутри карточки ШУНО на карте).
              </li>
              <li>
                <b>СИМ</b> — реестр SIM-карт всех ШУНО (ICCID, оператор Beeline / Kcell, дата последней активности, ручной ввод номера телефона для Администратора/Инженера и выгрузка в Excel / PDF).
              </li>
            </ul>
          </Space>
        );

      case 'reports':
        return (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Typography.Paragraph style={{ marginBottom: 0 }}>
              Отчётность по потреблению электроэнергии, показаниям счётчиков, контролю аномалий и истории электрических параметров. Клик по ШУНО в таблицах открывает его на <b>ГИС-карте</b>.
            </Typography.Paragraph>

            <ul style={{ paddingLeft: 18, margin: 0, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <li>
                <b>Показания на дату/время</b> — точный срез показаний (кВт·ч) всех счётчиков на выбранный момент времени с заводским номером прибора, адресом и выгрузкой в <b>Excel / PDF</b> (для актов сверки).
              </li>
              <li>
                <b>Потребление электроэнергии (Сводный / По ШУНО)</b> — считает расход кВт·ч как разницу показаний счётчика за выбранный период (по часам, дням или месяцам) с фильтром по группе или конкретному ШУНО.
              </li>
              <li>
                <b>Контроль аномалий (вчера vs 7 дн.)</b> — автоматически сравнивает суточное потребление каждого ШУНО за вчера со средним за предыдущие 7 дней и выделяет резкие <b>падения</b> (потухшие линии/фазы) и <b>скачки</b> расхода (несанкционированное подключение или залипший пускатель). Порог отклонения (%) настраивается, есть выгрузка в <b>Excel / PDF</b>.
              </li>
              <li>
                <b>Графики U / I / P по ШУНО</b> — детальные кривые напряжения (U1–U3), тока (I1–I3) и мощности за период (удобно проверять вечерний выход на 100% мощность и ночное диммирование).
              </li>
            </ul>
          </Space>
        );

      case 'admin':
        return (
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Typography.Paragraph style={{ marginBottom: 0 }}>
              Управление системными режимами, службами верхнего уровня MCC Energy 6, пользователями, матрицей прав и диагностикой. Видимые вкладки зависят от прав вашей роли.
            </Typography.Paragraph>

            <ul style={{ paddingLeft: 18, margin: 0, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <li>
                <b>Режимы работы и синхронизация</b> — внеочередная синхронизация, тумблеры Telegram/Email уведомлений, подстраховки для режима «УК» (+3 мин после MCC), индивидуальных расписаний и блок <b>Службы верхнего уровня MCC Energy 6</b> (живой статус <code>OlympSMService / OlympISService / OlympWAService</code>, каскадный перезапуск, авто-Watchdog при зависании опроса &gt; 25 мин и дневная профилактика в окне 12:30–14:30 при достижении <code>ISS.log ≥ 3.0 ГБ</code> с очисткой логов старше 14 дней).
              </li>
              <li>
                <b>Пользователи и Telegram ID</b> — создание, редактирование и удаление учётных записей (пароль от 8 символов, защита от удаления последнего активного админа), привязка Telegram ID (сотрудник узнаёт свой ID командой <code>/id</code> в боте).
              </li>
              <li>
                <b>Матрица прав ролей</b> — гибкая настройка 22 прав для 5 ролей (Администратор, Инженер АСУНО, Диспетчер, Бригада, Наблюдатель ЖКХ).
              </li>
              <li>
                <b>Правила диагностики аварий</b> — настройка порогов срабатывания (включая порог <b>«Потеряна связь с ШУНО (мин)»</b>, влияющий на статус на карте), каналов оповещения и массовая <b>Автокалибровка уставок токов ШУНО</b> по вечернему окну 100% мощности с предпросмотром.
              </li>
              <li>
                <b>Датчики видимости</b> — реестр метеопостов и ключи <code>X-API-Key</code> (скрыты без права <code>sensors_manage</code>) для приёма данных по REST API.
              </li>
              <li>
                <b>Журнал действий пользователей</b> — аудит входов, команд управления, изменений настроек и номеров SIM-карт с выгрузкой в Excel/PDF.
              </li>
            </ul>
          </Space>
        );

      default:
        return null;
    }
  };

  return (
    <Drawer
      placement="right"
      open={open}
      onClose={onClose}
      width={500}
      styles={{ body: { paddingTop: 12 } }}
      title={
        <Space size={8}>
          <QuestionCircleOutlined style={{ color: '#0284c7', fontSize: 18 }} />
          <span>Справка по системе Jaryq v2</span>
        </Space>
      }
    >
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        {availableTabs.length > 1 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Typography.Text type="secondary" style={{ whiteSpace: 'nowrap', fontSize: 13 }}>
              Раздел:
            </Typography.Text>
            <Select
              style={{ flex: 1 }}
              value={sectionKey}
              onChange={setSectionKey}
              options={availableTabs.map((t) => ({ value: t.key, label: t.label }))}
            />
          </div>
        )}

        {renderSectionContent()}

        <Alert
          type="info"
          showIcon
          style={{ marginTop: 6 }}
          message="Подсказка"
          description="Справка автоматически открывается на текущем разделе. При необходимости выберите другой доступный раздел в списке выше."
        />
      </Space>
    </Drawer>
  );
};
