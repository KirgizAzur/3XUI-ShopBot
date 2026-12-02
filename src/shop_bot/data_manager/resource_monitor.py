import json
import logging
import os
import platform
import shutil
import socket
import time
from typing import Any, Dict, List, Tuple

import paramiko

from shop_bot.data_manager import database

logger = logging.getLogger(__name__)


# -------- Local metrics (the machine/container running the panel) --------
def _read_proc_meminfo() -> Tuple[int | None, int | None]:
    total_kb = None
    avail_kb = None
    try:
        with open('/proc/meminfo', 'r') as f:
            for line in f:
                if line.startswith('MemTotal:'):
                    total_kb = int(line.split()[1])
                elif line.startswith('MemAvailable:'):
                    avail_kb = int(line.split()[1])
                if total_kb is not None and avail_kb is not None:
                    break
    except Exception:
        pass
    return total_kb, avail_kb


def _get_uptime_seconds_fallback() -> float | None:
    try:
        with open('/proc/uptime', 'r') as f:
            return float(f.read().strip().split()[0])
    except Exception:
        return None


def _pct(used: float | int | None, total: float | int | None) -> float | None:
    try:
        if not total:
            return None
        return round((float(used) / float(total)) * 100.0, 2)
    except Exception:
        return None


def get_local_metrics() -> Dict[str, Any]:
    """Снимок ресурсов машины, на которой запущена панель."""
    disk_path = '/'
    if os.name == 'nt':
        disk_path = os.environ.get('SystemDrive', 'C:') + '\\'

    out: Dict[str, Any] = {
        'ok': True,
        'source': 'local',
        'platform': platform.system() or '—',
        'hostname': socket.gethostname() or '—',
        'cpu_percent': None,
        'cpu_count': os.cpu_count() or 1,
        'loadavg': None,
        'mem_total': None,
        'mem_used': None,
        'mem_available': None,
        'mem_percent': None,
        'swap_total': None,
        'swap_used': None,
        'swap_percent': None,
        'disk_total': None,
        'disk_used': None,
        'disk_free': None,
        'disk_percent': None,
        'disk_mountpoint': disk_path,
        'uptime_seconds': None,
        'network_sent': None,
        'network_recv': None,
        'network_packets_sent': None,
        'network_packets_recv': None,
        'error': None,
    }

    try:
        if hasattr(os, 'getloadavg'):
            la = os.getloadavg()
            out['loadavg'] = {'1m': la[0], '5m': la[1], '15m': la[2]}
    except Exception:
        pass

    try:
        du = shutil.disk_usage(disk_path)
        out['disk_total'] = int(du.total)
        out['disk_used'] = int(du.used)
        out['disk_free'] = int(du.free)
        out['disk_percent'] = _pct(du.used, du.total)
    except Exception:
        pass

    try:
        import psutil  # type: ignore

        out['cpu_percent'] = round(float(psutil.cpu_percent(interval=0.1)), 2)
        out['cpu_count'] = int(psutil.cpu_count(logical=True) or out['cpu_count'])

        vm = psutil.virtual_memory()
        total = int(vm.total)
        # total - available ближе к реально занятой памяти и совпадает с
        # расчётом для удалённых Linux-хостов (MemAvailable).
        used = max(0, total - int(vm.available))
        out['mem_total'] = total
        out['mem_used'] = used
        out['mem_available'] = int(vm.available)
        out['mem_percent'] = _pct(used, total)

        try:
            sw = psutil.swap_memory()
            out['swap_total'] = int(sw.total)
            out['swap_used'] = int(sw.used)
            out['swap_percent'] = _pct(sw.used, sw.total)
        except Exception:
            pass

        try:
            net = psutil.net_io_counters()
            out['network_sent'] = int(net.bytes_sent)
            out['network_recv'] = int(net.bytes_recv)
            out['network_packets_sent'] = int(net.packets_sent)
            out['network_packets_recv'] = int(net.packets_recv)
        except Exception:
            pass

        try:
            out['uptime_seconds'] = float(time.time() - psutil.boot_time())
        except Exception:
            out['uptime_seconds'] = _get_uptime_seconds_fallback()
    except Exception:
        total_kb, avail_kb = _read_proc_meminfo()
        if total_kb is not None and avail_kb is not None:
            total = total_kb * 1024
            avail = avail_kb * 1024
            used = total - avail
            out['mem_total'] = total
            out['mem_available'] = avail
            out['mem_used'] = used
            out['mem_percent'] = _pct(used, total)
        out['uptime_seconds'] = _get_uptime_seconds_fallback()
        if out['mem_total'] is None:
            out['ok'] = False
            out['error'] = 'Не удалось получить метрики: psutil недоступен, /proc недоступен'

    return out


# -------- Remote host metrics (via SSH) --------
def _ssh_connect(host_row: dict) -> paramiko.SSHClient:
    ssh_host = (host_row.get('ssh_host') or '').strip()
    ssh_port = int(host_row.get('ssh_port') or 22)
    ssh_user = (host_row.get('ssh_user') or '').strip()
    ssh_password = host_row.get('ssh_password')
    ssh_key_path = (host_row.get('ssh_key_path') or '').strip()
    if ssh_key_path:
        ssh_key_path = os.path.expanduser(ssh_key_path)
    if not ssh_host or not ssh_user:
        raise RuntimeError('не настроены ssh_host/ssh_user')

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    pkey = None
    if ssh_key_path:
        for key_class in (
            paramiko.RSAKey,
            paramiko.Ed25519Key,
            paramiko.ECDSAKey,
        ):
            try:
                pkey = key_class.from_private_key_file(ssh_key_path)
                break
            except Exception:
                pkey = None
    ssh.connect(
        ssh_host,
        port=ssh_port,
        username=ssh_user,
        password=ssh_password,
        pkey=pkey,
        timeout=10,
        banner_timeout=10,
        auth_timeout=10,
    )
    return ssh


def _ssh_exec(ssh: paramiko.SSHClient, cmd: str, timeout: int = 15) -> Tuple[int, str, str]:
    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode('utf-8', errors='ignore')
    err = stderr.read().decode('utf-8', errors='ignore')
    rc = stdout.channel.recv_exit_status() if hasattr(stdout, 'channel') else 0
    return rc, out, err


def _parse_cpu_percent(out: str) -> float | None:
    """Посчитать загрузку CPU по двум срезам /proc/stat."""
    lines = [ln.strip() for ln in (out or '').splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    try:
        first = [float(x) for x in lines[0].split()[:7]]
        second = [float(x) for x in lines[1].split()[:7]]
    except Exception:
        return None
    if len(first) < 7 or len(second) < 7:
        return None
    total1, total2 = sum(first), sum(second)
    idle1 = first[3] + first[4]
    idle2 = second[3] + second[4]
    dt = total2 - total1
    didle = idle2 - idle1
    if dt <= 0:
        return None
    return round(max(0.0, min(100.0, (1.0 - didle / dt) * 100.0)), 2)


def _parse_net_dev(out: str) -> dict:
    sent = recv = sent_packets = recv_packets = 0
    for line in (out or '').splitlines():
        if ':' not in line:
            continue
        iface, rest = line.split(':', 1)
        if iface.strip() == 'lo':
            continue
        fields = rest.split()
        if len(fields) < 16:
            continue
        try:
            recv += int(fields[0])
            recv_packets += int(fields[1])
            sent += int(fields[8])
            sent_packets += int(fields[9])
        except Exception:
            continue
    return {
        'network_sent': sent,
        'network_recv': recv,
        'network_packets_sent': sent_packets,
        'network_packets_recv': recv_packets,
    }


def get_host_metrics_via_ssh(host_row: dict) -> Dict[str, Any]:
    res: Dict[str, Any] = {
        'ok': False,
        'source': 'ssh',
        'host_name': host_row.get('host_name'),
        'platform': None,
        'hostname': None,
        'uname': None,
        'cpu_percent': None,
        'cpu_count': None,
        'loadavg': None,
        'mem_total': None,
        'mem_used': None,
        'mem_available': None,
        'mem_percent': None,
        'swap_total': None,
        'swap_used': None,
        'swap_percent': None,
        'disk_total': None,
        'disk_used': None,
        'disk_free': None,
        'disk_percent': None,
        'disk_mountpoint': '/',
        'uptime_seconds': None,
        'network_sent': None,
        'network_recv': None,
        'network_packets_sent': None,
        'network_packets_recv': None,
        'error': None,
    }
    try:
        ssh = _ssh_connect(host_row)
    except Exception as exc:
        res['error'] = f'SSH: {exc}'
        return res

    try:
        rc, out, _ = _ssh_exec(ssh, 'nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1')
        try:
            res['cpu_count'] = int((out or '1').strip().splitlines()[0])
        except Exception:
            res['cpu_count'] = 1

        rc, out, _ = _ssh_exec(ssh, 'uname -sr 2>/dev/null; hostname 2>/dev/null')
        lines = [ln.strip() for ln in (out or '').splitlines() if ln.strip()]
        if lines:
            res['uname'] = lines[0]
            res['platform'] = lines[0].split()[0] if lines[0].split() else None
        if len(lines) > 1:
            res['hostname'] = lines[1]

        rc, out, _ = _ssh_exec(ssh, 'cat /proc/loadavg 2>/dev/null')
        try:
            parts = (out or '').strip().split()
            res['loadavg'] = {
                '1m': float(parts[0]),
                '5m': float(parts[1]),
                '15m': float(parts[2]),
            }
        except Exception:
            res['loadavg'] = None

        # Два среза /proc/stat с секундной паузой дают реальную загрузку CPU.
        cpu_cmd = (
            "awk '/^cpu /{print $2,$3,$4,$5,$6,$7,$8}' /proc/stat; "
            "sleep 1; "
            "awk '/^cpu /{print $2,$3,$4,$5,$6,$7,$8}' /proc/stat"
        )
        rc, out, _ = _ssh_exec(ssh, cpu_cmd, timeout=10)
        res['cpu_percent'] = _parse_cpu_percent(out)
        if res['cpu_percent'] is None and res['loadavg'] and res['cpu_count']:
            # Fallback: load average на количество ядер.
            try:
                res['cpu_percent'] = round(
                    min(100.0, max(0.0, (res['loadavg']['1m'] / res['cpu_count']) * 100.0)), 2
                )
            except Exception:
                pass

        rc, out, _ = _ssh_exec(ssh, "grep -E 'MemTotal:|MemAvailable:|SwapTotal:|SwapFree:' /proc/meminfo 2>/dev/null")
        total_kb = avail_kb = swap_total_kb = swap_free_kb = None
        for line in (out or '').splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            try:
                value = int(parts[1])
            except Exception:
                continue
            if line.startswith('MemTotal:'):
                total_kb = value
            elif line.startswith('MemAvailable:'):
                avail_kb = value
            elif line.startswith('SwapTotal:'):
                swap_total_kb = value
            elif line.startswith('SwapFree:'):
                swap_free_kb = value
        if total_kb is not None and avail_kb is not None:
            total = total_kb * 1024
            avail = avail_kb * 1024
            used = max(0, total - avail)
            res['mem_total'] = total
            res['mem_available'] = avail
            res['mem_used'] = used
            res['mem_percent'] = _pct(used, total)
        if swap_total_kb:
            sw_total = swap_total_kb * 1024
            sw_free = (swap_free_kb or 0) * 1024
            sw_used = max(0, sw_total - sw_free)
            res['swap_total'] = sw_total
            res['swap_used'] = sw_used
            res['swap_percent'] = _pct(sw_used, sw_total)

        rc, out, _ = _ssh_exec(ssh, "LC_ALL=C df -P -B1 / 2>/dev/null | tail -n 1")
        try:
            parts = (out or '').strip().split()
            if len(parts) >= 4:
                total = int(parts[1])
                used = int(parts[2])
                avail = int(parts[3])
                res['disk_total'] = total
                res['disk_used'] = used
                res['disk_free'] = avail
                res['disk_percent'] = _pct(used, total)
        except Exception:
            pass

        rc, out, _ = _ssh_exec(ssh, 'cat /proc/uptime 2>/dev/null')
        try:
            res['uptime_seconds'] = float((out or '').strip().split()[0])
        except Exception:
            res['uptime_seconds'] = None

        rc, out, _ = _ssh_exec(ssh, 'cat /proc/net/dev 2>/dev/null')
        res.update(_parse_net_dev(out))

        res['ok'] = bool(res['mem_total'] or res['disk_total'] or res['cpu_percent'] is not None)
        if not res['ok'] and not res['error']:
            res['error'] = 'Не удалось получить метрики по SSH'
    except Exception as exc:
        res['ok'] = False
        res['error'] = str(exc)
    finally:
        try:
            ssh.close()
        except Exception:
            pass
    return res


def _stored_host_metrics(host_name: str, host_info: dict) -> Dict[str, Any]:
    latest = database.get_latest_host_metrics(host_name, ok_only=True)
    if not latest:
        latest = database.get_latest_host_metrics(host_name) or {}
    load = {
        '1m': latest.get('load1'),
        '5m': latest.get('load5'),
        '15m': latest.get('load15'),
    }
    has_load = any(v is not None for v in load.values())
    return {
        'ok': bool(latest.get('ok')),
        'source': 'stored',
        'host_name': host_name,
        'host_url': host_info.get('host_url'),
        'ssh_configured': bool(host_info.get('ssh_host') and host_info.get('ssh_user')),
        'cpu_percent': latest.get('cpu_percent'),
        'cpu_count': None,
        'loadavg': load if has_load else None,
        'mem_total': latest.get('mem_total'),
        'mem_used': latest.get('mem_used'),
        'mem_available': None,
        'mem_percent': latest.get('mem_percent'),
        'disk_total': latest.get('disk_total'),
        'disk_used': latest.get('disk_used'),
        'disk_free': None,
        'disk_percent': latest.get('disk_percent'),
        'disk_mountpoint': '/',
        'uptime_seconds': latest.get('uptime_seconds'),
        'error': latest.get('error'),
        'updated_at': latest.get('created_at'),
    }


def store_host_metrics(host_name: str, metrics: dict) -> None:
    """Сохранить снимок метрик хоста для истории и быстрого списка."""
    try:
        database.insert_host_metrics(host_name, metrics or {})
        if metrics and metrics.get('ok'):
            load = metrics.get('loadavg') or {}
            database.insert_resource_metric(
                'host',
                host_name,
                cpu_percent=metrics.get('cpu_percent'),
                mem_percent=metrics.get('mem_percent'),
                disk_percent=metrics.get('disk_percent'),
                load1=load.get('1m'),
                net_bytes_sent=metrics.get('network_sent'),
                net_bytes_recv=metrics.get('network_recv'),
                raw_json=json.dumps(metrics, ensure_ascii=False),
            )
    except Exception as exc:
        logger.warning("Не удалось сохранить метрики хоста '%s': %s", host_name, exc)


def collect_hosts_metrics(live: bool = False) -> Dict[str, Any]:
    """Метрики всех хостов.

    live=False отдаёт последние сохранённые значения (быстро, без SSH),
    live=True опрашивает каждый хост и сохраняет результат.
    """
    items: List[Dict[str, Any]] = []
    try:
        hosts = database.get_all_hosts()
    except Exception as exc:
        return {'ok': False, 'items': [], 'error': f'get_all_hosts failed: {exc}'}

    for host in hosts:
        host_name = host.get('host_name') or ''
        ssh_configured = bool(host.get('ssh_host') and host.get('ssh_user'))
        if live and ssh_configured:
            try:
                metrics = get_host_metrics_via_ssh(host)
            except Exception as exc:
                metrics = {
                    'ok': False,
                    'source': 'ssh',
                    'host_name': host_name,
                    'error': str(exc),
                }
            store_host_metrics(host_name, metrics)
        else:
            metrics = _stored_host_metrics(host_name, host)

        metrics['host_name'] = host_name
        metrics['host_url'] = host.get('host_url')
        metrics['ssh_configured'] = ssh_configured
        if not metrics.get('ok') and not metrics.get('error'):
            metrics['error'] = 'Нет данных — нажмите «Обновить»' if ssh_configured else 'SSH не настроен'
        items.append(metrics)

    return {'ok': True, 'items': items, 'live': live}
