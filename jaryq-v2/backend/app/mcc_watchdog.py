import asyncio
import json
import os
import socket
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pyodbc

from app.config import settings
from app.soap_client import soap_client
from app.utils import city_tz

ISS_LOGS_DIR = Path(settings.MCC_ISS_LOGS_DIR)
SM_LOGS_DIR = Path(settings.MCC_SM_LOGS_DIR)

# Защита от повторных авто-перезапусков: минимум 60 минут между авто-рестартами
WATCHDOG_COOLDOWN_MIN = 60
# Порог полного отсутствия новых данных в MeasuresCurrent (мин), при котором считаем опрос зависшим
WATCHDOG_STALE_TELEMETRY_MIN = 25
# Профилактический перезапуск днём (в окне 12:30..14:30 при выключенном освещении):
PREVENTIVE_MAX_UPTIME_HOURS = 120.0  # 5 суток
PREVENTIVE_MAX_ISS_LOG_GB = 3.0      # задолго до 32-битного лимита 4.29 ГБ
OLD_LOG_RETENTION_DAYS = 14


def _is_tcp_port_open(port: int, host: str = "127.0.0.1", timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _inspect_logs() -> Dict[str, Any]:
    latest_iss_name = ""
    latest_iss_gb = 0.0
    old_logs_gb = 0.0
    old_logs_count = 0
    cutoff_ts = time.time() - (OLD_LOG_RETENTION_DAYS * 86400)

    if ISS_LOGS_DIR.exists():
        iss_files = sorted(
            [p for p in ISS_LOGS_DIR.glob("ISS*.log") if p.is_file()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if iss_files:
            top = iss_files[0]
            latest_iss_name = top.name
            latest_iss_gb = round(top.stat().st_size / (1024 ** 3), 2)
        for p in iss_files[1:]:
            st = p.stat()
            if st.st_mtime < cutoff_ts:
                old_logs_gb += st.st_size / (1024 ** 3)
                old_logs_count += 1

    if SM_LOGS_DIR.exists():
        sm_files = sorted(
            [p for p in SM_LOGS_DIR.glob("SMService*.log") if p.is_file()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for p in sm_files[1:]:
            st = p.stat()
            if st.st_mtime < cutoff_ts:
                old_logs_gb += st.st_size / (1024 ** 3)
                old_logs_count += 1

    return {
        "iss_log_name": latest_iss_name,
        "iss_log_size_gb": latest_iss_gb,
        "old_logs_gb": round(old_logs_gb, 2),
        "old_logs_count": old_logs_count,
    }


def _cleanup_old_logs() -> Dict[str, Any]:
    removed_files = 0
    freed_bytes = 0
    cutoff_ts = time.time() - (OLD_LOG_RETENTION_DAYS * 86400)

    for folder, pattern in [(ISS_LOGS_DIR, "ISS*.log"), (SM_LOGS_DIR, "SMService*.log")]:
        if not folder.exists():
            continue
        files = sorted(
            [p for p in folder.glob(pattern) if p.is_file()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        # Никогда не трогаем самый свежий лог, удаляем только закрытые архивы старше 14 дней
        for p in files[1:]:
            try:
                st = p.stat()
                if st.st_mtime < cutoff_ts:
                    p.unlink()
                    removed_files += 1
                    freed_bytes += st.st_size
            except OSError:
                pass

    return {
        "removed_files": removed_files,
        "freed_gb": round(freed_bytes / (1024 ** 3), 2),
    }


def get_mcc_services_status_sync() -> Dict[str, Any]:
    ps_script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$now = Get-Date
$svcs = @('OlympSMService', 'OlympISService', 'OlympWAService') | ForEach-Object {
    $s = Get-Service -Name $_
    [PSCustomObject]@{
        name = $_
        display_name = if ($s) { $s.DisplayName } else { $_ }
        status = if ($s) { $s.Status.ToString() } else { 'NotFound' }
    }
}
$procs = @('SMService', 'ISService', 'iss', 'WAService') | ForEach-Object {
    $p = Get-Process -Name $_ | Select-Object -First 1
    if ($p) {
        $up = if ($p.StartTime) { [math]::Round(($now - $p.StartTime).TotalHours, 1) } else { 0 }
        [PSCustomObject]@{
            name = $_
            pid = $p.Id
            mem_mb = [math]::Round($p.WorkingSet64 / 1MB, 1)
            started_at = if ($p.StartTime) { $p.StartTime.ToString('dd.MM.yyyy HH:mm:ss') } else { '' }
            uptime_hours = $up
        }
    }
}
[PSCustomObject]@{ services = $svcs; processes = $procs } | ConvertTo-Json -Compress -Depth 4
"""
    services: List[Dict[str, Any]] = []
    processes: Dict[str, Dict[str, Any]] = {}
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.stdout.strip():
            parsed = json.loads(proc.stdout.strip())
            raw_svcs = parsed.get("services") or []
            if isinstance(raw_svcs, dict):
                raw_svcs = [raw_svcs]
            services = raw_svcs
            raw_procs = parsed.get("processes") or []
            if isinstance(raw_procs, dict):
                raw_procs = [raw_procs]
            for pr in raw_procs:
                if pr and pr.get("name"):
                    processes[pr["name"]] = pr
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    svc_proc_map = {
        "OlympSMService": "SMService",
        "OlympISService": "ISService",
        "OlympWAService": "WAService",
    }
    enriched_services = []
    for s in services:
        pname = svc_proc_map.get(s["name"], "")
        pinfo = processes.get(pname) or {}
        enriched_services.append(
            {
                "name": s["name"],
                "display_name": s.get("display_name") or s["name"],
                "status": s.get("status") or "Unknown",
                "pid": pinfo.get("pid"),
                "mem_mb": pinfo.get("mem_mb"),
                "started_at": pinfo.get("started_at") or "",
                "uptime_hours": pinfo.get("uptime_hours") or 0.0,
            }
        )

    iss_proc = processes.get("iss")
    logs_info = _inspect_logs()
    port_1280 = _is_tcp_port_open(1280)
    port_1081 = _is_tcp_port_open(1081)

    max_uptime = max(
        [x["uptime_hours"] for x in enriched_services] + ([iss_proc.get("uptime_hours", 0.0)] if iss_proc else [0.0])
    )

    healthy = (
        all(x["status"] == "Running" for x in enriched_services)
        and iss_proc is not None
        and port_1280
        and port_1081
    )

    return {
        "ok": True,
        "healthy": healthy,
        "services": enriched_services,
        "iss_worker": iss_proc,
        "port_1280_open": port_1280,
        "port_1081_open": port_1081,
        "max_uptime_hours": round(max_uptime, 1),
        **logs_info,
    }


def _run_ps(cmd: str, timeout: int = 45):
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _restart_mcc_services_sync(clean_old_logs: bool = True) -> Dict[str, Any]:
    t0 = time.time()

    # 1. Останавливаем службу опроса OlympISService и гарантированно снимаем зависший iss.exe («зомби»)
    _run_ps(
        "Stop-Service -Name 'OlympISService' -Force -ErrorAction SilentlyContinue; "
        "Start-Sleep -Seconds 2; "
        "Get-Process -Name 'iss','ISService' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"
    )

    # 2. Останавливаем SOAP-шлюз OlympWAService
    _run_ps(
        "Stop-Service -Name 'OlympWAService' -Force -ErrorAction SilentlyContinue; "
        "Start-Sleep -Seconds 1; "
        "Get-Process -Name 'WAService' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"
    )

    # 3. Останавливаем ядро OlympSMService (очищает 32-битную очередь isq.dll)
    _run_ps(
        "Stop-Service -Name 'OlympSMService' -Force -ErrorAction SilentlyContinue; "
        "Start-Sleep -Seconds 2; "
        "Get-Process -Name 'SMService' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"
    )

    cleanup_res = _cleanup_old_logs() if clean_old_logs else {"removed_files": 0, "freed_gb": 0.0}

    # 4. Запускаем сначала ядро OlympSMService и ждём открытия TCP-порта 1280 (после проверки индексов БД)
    _run_ps("Start-Service -Name 'OlympSMService'", timeout=60)
    port_1280_ready = False
    for _ in range(40):
        if _is_tcp_port_open(1280, timeout=1.0):
            port_1280_ready = True
            break
        time.sleep(1.5)

    # 5. Только после готовности порта 1280 запускаем OlympISService (чтобы загрузились все 433 контроллера без -1)
    _run_ps("Start-Service -Name 'OlympISService'", timeout=45)
    time.sleep(3)

    # 6. Запускаем SOAP-службу OlympWAService (:1081)
    _run_ps("Start-Service -Name 'OlympWAService'", timeout=45)
    port_1081_ready = False
    for _ in range(15):
        if _is_tcp_port_open(1081, timeout=1.0):
            port_1081_ready = True
            break
        time.sleep(1.0)

    # Сбрасываем кеш SOAP-сессии, чтобы следующая команда авторизовалась заново
    soap_client.invalidate_session()

    elapsed = round(time.time() - t0, 1)
    status = get_mcc_services_status_sync()
    return {
        "restarted": True,
        "elapsed_sec": elapsed,
        "port_1280_ready": port_1280_ready,
        "port_1081_ready": port_1081_ready,
        "cleanup": cleanup_res,
        "status": status,
    }


def _check_mssql_poll_health_sync() -> Dict[str, Any]:
    """Проверяет свежесть потока данных в MeasuresCurrent и число контроллеров EET2.04 в статусе -1 / 1 / 2."""
    local_tz = city_tz()
    with pyodbc.connect(settings.MSSQL_ODBC_CONN, timeout=8) as conn:
        cur = conn.cursor()
        cur.execute("SELECT MAX([logTime]) FROM [ENERGY].[dbo].[MeasuresCurrent]")
        row = cur.fetchone()
        max_log_utc: Optional[datetime] = row[0] if row else None
        latest_local: Optional[datetime] = None
        if max_log_utc:
            latest_local = max_log_utc.replace(tzinfo=timezone.utc).astimezone(local_tz).replace(tzinfo=None)

        cur.execute(
            """
            SELECT ds.[Val] AS OnLink, COUNT(*)
            FROM [ENERGY].[dbo].[DevicesState] ds
            JOIN [ENERGY].[dbo].[Devices] d ON ds.[DeviceID] = d.[ID]
            WHERE ds.[Name] = 'ONLINK' AND d.[TypeSSN] = 'EET2.04'
            GROUP BY ds.[Val]
            """
        )
        counts: Dict[int, int] = {}
        for val, cnt in cur.fetchall():
            if val is not None:
                counts[int(val)] = int(cnt)

    return {
        "latest_telemetry_at": latest_local,
        "eet_minus_one": counts.get(-1, 0),
        "eet_offline": counts.get(0, 0),
        "eet_online": counts.get(1, 0) + counts.get(2, 0),
    }


class MccWatchdogService:
    def __init__(self):
        self._lock = asyncio.Lock()

    @property
    def is_restarting(self) -> bool:
        return self._lock.locked()

    async def get_status(self) -> Dict[str, Any]:
        st = await asyncio.to_thread(get_mcc_services_status_sync)
        st["is_restarting"] = self.is_restarting
        return st

    async def restart_all(self, clean_old_logs: bool = True) -> Dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(_restart_mcc_services_sync, clean_old_logs)

    async def check_and_heal_if_needed(
        self,
        sys_cfg: Dict[str, str],
        now: datetime,
        sched_win: Optional[tuple[datetime, datetime]],
    ) -> Optional[str]:
        """
        Возвращает строку причины, если был выполнен автоматический или профилактический перезапуск,
        иначе None.
        """
        if self.is_restarting:
            return None

        watchdog_on = sys_cfg.get("mcc_watchdog_enabled", "true").lower() == "true"
        preventive_on = sys_cfg.get("mcc_preventive_restart_enabled", "true").lower() == "true"
        if not watchdog_on and not preventive_on:
            return None

        # Проверяем cooldown с момента последнего перезапуска
        last_str = (sys_cfg.get("mcc_last_restart_at") or "").strip()
        if last_str:
            try:
                last_dt = datetime.strptime(last_str, "%Y-%m-%d %H:%M:%S")
                if (now - last_dt).total_seconds() < WATCHDOG_COOLDOWN_MIN * 60:
                    return None
            except ValueError:
                pass

        # 1. Аварийный Watchdog (зависание iss.exe / падение SMService / массовый ONLINK=-1)
        if watchdog_on:
            try:
                poll = await asyncio.to_thread(_check_mssql_poll_health_sync)
                svc_st = await asyncio.to_thread(get_mcc_services_status_sync)
            except Exception:
                return None

            stale_min = (
                (now - poll["latest_telemetry_at"]).total_seconds() / 60.0
                if poll["latest_telemetry_at"]
                else 999.0
            )
            reason: Optional[str] = None
            if not svc_st.get("healthy", True) and stale_min >= 5.0:
                reason = "одна из служб Olymp*/iss.exe остановлена или недоступен порт 1280/1081"
            elif poll["eet_minus_one"] >= 250 and poll["eet_online"] == 0:
                reason = f"потеря связи с подсистемой сбора (EET2.04 в статусе -1: {poll['eet_minus_one']} шт.)"
            elif stale_min >= WATCHDOG_STALE_TELEMETRY_MIN and poll["eet_online"] == 0:
                reason = f"нет новых данных в MeasuresCurrent {int(stale_min)} мин и 0 контроллеров на связи"

            if reason:
                await self.restart_all(clean_old_logs=True)
                return f"Авто-восстановление (Watchdog): {reason}"

        # 2. Профилактический дневной перезапуск (только днём 12:30..14:30, когда освещение гарантированно выключено)
        if preventive_on and 12 <= now.hour <= 14:
            hm = now.hour * 60 + now.minute
            if 12 * 60 + 30 <= hm <= 14 * 60 + 30:
                # Дополнительно проверяем, что до вечернего ВКЛ и после утреннего ОТКЛ минимум 2 часа
                safe_daytime = True
                if sched_win:
                    on_dt, off_dt = sched_win
                    if abs((now - on_dt).total_seconds()) < 7200 or abs((now - off_dt).total_seconds()) < 7200:
                        safe_daytime = False
                if safe_daytime:
                    try:
                        svc_st = await asyncio.to_thread(get_mcc_services_status_sync)
                    except Exception:
                        return None
                    up_h = svc_st.get("max_uptime_hours", 0.0)
                    log_gb = svc_st.get("iss_log_size_gb", 0.0)
                    prev_reason: Optional[str] = None
                    if log_gb >= PREVENTIVE_MAX_ISS_LOG_GB:
                        prev_reason = f"размер лога ISS достиг {log_gb} ГБ (профилактика лимита 4 ГБ)"
                    elif up_h >= PREVENTIVE_MAX_UPTIME_HOURS:
                        prev_reason = f"аптайм служб достиг {up_h} ч (~{round(up_h / 24, 1)} сут.)"

                    if prev_reason:
                        await self.restart_all(clean_old_logs=True)
                        return f"Профилактический дневной перезапуск: {prev_reason}"

        return None


mcc_watchdog = MccWatchdogService()
