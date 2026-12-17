# Jaryq v2 — АСУ наружного освещения г. Уральск

Современная единая платформа диспетчеризации, телеуправления и ГИС-мониторинга ШУНО, заменяющая связку `ENERGYDAEMON` + `jaryq`.

## Стек и порты
- **Адрес веб-интерфейса и API**: `http://localhost:8090`
- **Healthcheck**: `GET /api/health`
- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2.0, `psycopg` (`PostgreSQL: jaryq_v2`), `pyodbc` (`MS SQL: ENERGY`), `httpx` (`SOAP IRemoteEnergy :1081`), `aiogram 3` (Telegram-бот), `openpyxl` + `fpdf2`.
- **Frontend**: React 18, TypeScript, Vite, Ant Design (русскоязычная тема), Leaflet + OpenStreetMap (ШУНО и фидерные линии; таблица `street_lights` зарезервирована под поламповый учёт), Recharts.
- **Логирование**: ротируемый журнал `jaryq-v2/logs/jaryq_v2.log` (до 5 файлов по 10 МБ).

## Запуск, автозапуск и пересборка
- **Интерактивный запуск**: `E:\Oralj3\jaryq-v2\start_jaryq_v2.bat`
- **Регистрация автозапуска при старте Windows (Scheduled Task от SYSTEM)**:
  ```powershell
  powershell -ExecutionPolicy Bypass -File E:\Oralj3\jaryq-v2\install_autostart_task.ps1
  ```
- **Пересборка фронтенда** (при изменении UI):
  ```powershell
  cd E:\Oralj3\jaryq-v2\frontend
  npm run build
  ```
- **Запуск тестов бэкенда**:
  ```powershell
  cd E:\Oralj3\jaryq-v2\backend
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v
  ```
- **Конфигурация и секреты**: `E:\Oralj3\jaryq-v2\backend\.env` (шаблон: `backend\.env.example`).

## Режимы работы и автоматика (**Администрирование → Режимы работы и синхронизация**)
- Телеметрия MS SQL `ENERGY` и события дверей/связи из `vwEvents` опрашиваются каждые 45 секунд через единое ODBC-соединение;
- **Уведомления в Telegram-бот** (`telegram_enabled`) и **Email-рассылка** (`email_enabled`) управляются независимыми тумблерами;
- **Подстраховка для режима «УК»** (`manual_fallback_enabled`): переключает ШУНО с `CTLMODE=0` один раз в сутки через +3 минуты после городского расписания MCC Energy 6;
- **Индивидуальные и сумеречные расписания** (`custom_schedules_enabled`): автоматическое выполнение расписаний Jaryq v2 в защищённом 20-минутном окне;
- **Watchdog служб MCC Energy 6** (`mcc_watchdog_enabled` / `mcc_preventive_restart_enabled`): контроль и каскадный перезапуск `OlympSMService`, `OlympISService` (`iss.exe`) и `OlympWAService`.

## Интеграция датчиков видимости
Приёмный эндпоинт `POST /api/integrations/visibility` с заголовком `X-API-Key: <ключ_датчика>` (ключи доступны администраторам в разделе **Администрирование → Датчики видимости**):
```json
{
  "sensor_code": "VIS-01",
  "visibility_km": 14.5,
  "temperature_c": -3.2,
  "humidity_pct": 78.0
}
```
