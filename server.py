import psutil
import wmi
import json
import time
import subprocess
import os
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler

# LibreHardwareMonitor
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lhmm'))
import clr
clr.AddReference(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lhmm', 'LibreHardwareMonitorLib.dll'))
from LibreHardwareMonitor import Hardware

c = wmi.WMI()

# Estado global para medir velocidad de red
_last_net = None
_last_net_time = None

# Cache de hardware LHM (se reabre cada X segundos porque los sensores se bloquean)
_hw = None
_hw_time = 0
_hw_lock = False

def get_hardware():
    """Abre LibreHardwareMonitor y devuelve el objeto Computer"""
    global _hw, _hw_time, _hw_lock
    now = time.time()
    # Reabrir cada 10s para evitar bloqueos de sensores
    if _hw is None or now - _hw_time > 10 or _hw_lock:
        _hw_lock = True
        try:
            if _hw:
                _hw.Close()
        except:
            pass
        try:
            hw = Hardware.Computer()
            hw.IsCpuEnabled = True
            hw.IsGpuEnabled = True
            hw.IsMotherboardEnabled = True
            hw.Open()
            _hw = hw
            _hw_time = now
        except Exception as e:
            print(f"LHM error: {e}")
            _hw = None
        _hw_lock = False
    return _hw

def get_sensors():
    """Lee sensores de temperatura, ventiladores, GPU"""
    result = {
        'temps': [],
        'fans': [],
        'gpu': None
    }
    hw = get_hardware()
    if hw is None:
        return result
    
    try:
        for hardware in hw.Hardware:
            hardware.Update()
            for s in hardware.Sensors:
                if s.Value is None:
                    continue
                stype = str(s.SensorType)
                name = s.Name
                
                if 'Temperature' in stype:
                    result['temps'].append({
                        'hardware': hardware.Name,
                        'name': name,
                        'value': round(float(s.Value), 1)
                    })
                elif 'Fan' in stype:
                    result['fans'].append({
                        'hardware': hardware.Name,
                        'name': name,
                        'value': round(float(s.Value), 0)
                    })
                elif 'GPU Core' in name and 'Load' in stype:
                    result['gpu'] = {
                        'load': round(float(s.Value), 1),
                        'name': hardware.Name
                    }
                elif 'GPU Core' in name and 'Temperature' in stype:
                    if result['gpu']:
                        result['gpu']['temp'] = round(float(s.Value), 1)
                elif 'GPU Memory' in name and 'Load' in stype:
                    if result['gpu']:
                        result['gpu']['memory_percent'] = round(float(s.Value), 1)
                elif 'GPU Memory Used' in name:
                    if result['gpu']:
                        result['gpu']['memory_used'] = round(float(s.Value), 0)
                elif 'GPU Memory Total' in name:
                    if result['gpu']:
                        result['gpu']['memory_total'] = round(float(s.Value), 0)
                elif 'GPU Fan' in name and 'Fan' in stype:
                    if result['gpu']:
                        result['gpu']['fan_rpm'] = round(float(s.Value), 0)
                elif 'GPU Core' in name and 'Clock' in stype:
                    if result['gpu']:
                        result['gpu']['clock'] = round(float(s.Value), 0)
                elif 'GPU Power' in name or 'GPU Board Power' in name:
                    if result['gpu'] and 'power' not in result['gpu']:
                        result['gpu']['power'] = round(float(s.Value), 1)
    except Exception as e:
        print(f"Sensor read error: {e}")
    
    return result

def get_network_speed():
    """Calcula velocidad de red en bytes/segundo"""
    global _last_net, _last_net_time
    now = time.time()
    net = psutil.net_io_counters()
    
    if _last_net is None:
        _last_net = net
        _last_net_time = now
        return 0, 0
    
    dt = now - _last_net_time
    if dt <= 0:
        return 0, 0
    
    sent_speed = (net.bytes_sent - _last_net.bytes_sent) / dt
    recv_speed = (net.bytes_recv - _last_net.bytes_recv) / dt
    
    _last_net = net
    _last_net_time = now
    
    return sent_speed, recv_speed

def get_top_processes():
    """Devuelve los 10 procesos que más RAM consumen"""
    procs = []
    for proc in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_info']):
        try:
            mem = proc.info['memory_info'].rss if proc.info['memory_info'] else 0
            procs.append({
                'pid': proc.info['pid'],
                'name': proc.info['name'],
                'cpu': proc.info['cpu_percent'] or 0,
                'memory': mem
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    
    procs.sort(key=lambda x: x['memory'], reverse=True)
    return procs[:10]

def get_network_processes():
    """Devuelve qué procesos están usando red"""
    procs = []
    try:
        conns = psutil.net_connections(kind='inet')
        # Mapear PID -> nombre
        pid_names = {}
        for proc in psutil.process_iter(['pid', 'name']):
            try:
                pid_names[proc.info['pid']] = proc.info['name']
            except:
                pass
        
        # Contar conexiones por proceso
        proc_conns = {}
        for conn in conns:
            if conn.pid is None:
                continue
            name = pid_names.get(conn.pid, 'Unknown')
            if name not in proc_conns:
                proc_conns[name] = {'connections': 0, 'pids': set()}
            proc_conns[name]['connections'] += 1
            proc_conns[name]['pids'].add(conn.pid)
        
        # Ordenar por número de conexiones
        for name, data in sorted(proc_conns.items(), key=lambda x: x[1]['connections'], reverse=True)[:10]:
            procs.append({
                'name': name,
                'connections': data['connections'],
                'pids': list(data['pids'])[:3]
            })
    except Exception as e:
        print(f"Network processes error: {e}")
    
    return procs

def get_system_info():
    """Info estática del sistema"""
    try:
        cpu = c.Win32_Processor()[0]
        board = c.Win32_BaseBoard()[0]
        bios = c.Win32_BIOS()[0]
        os_info = c.Win32_OperatingSystem()[0]
        
        return {
            'cpu': cpu.Name.strip(),
            'board': f"{board.Manufacturer} {board.Product}".strip(),
            'bios': f"{bios.Manufacturer} {bios.SMBIOSBIOSVersion}".strip(),
            'os': f"{os_info.Caption} (build {os_info.BuildNumber})"
        }
    except:
        return {'cpu': 'N/A', 'board': 'N/A', 'bios': 'N/A', 'os': 'N/A'}

def get_gpu_info():
    """Info de la GPU vía WMI"""
    try:
        gpus = []
        for gpu in c.Win32_VideoController():
            vram = 'N/A'
            try:
                if gpu.AdapterRAM and gpu.AdapterRAM > 0:
                    vram = f"{int(gpu.AdapterRAM / (1024**3))} GB"
            except:
                pass
            gpus.append({
                'name': gpu.Name,
                'resolution': f"{gpu.CurrentHorizontalResolution}x{gpu.CurrentVerticalResolution}",
                'refresh': gpu.CurrentRefreshRate,
                'vram': vram
            })
        return gpus
    except:
        return []

def get_disk_info():
    """Info de los discos duros"""
    try:
        disks = []
        for disk in c.Win32_DiskDrive():
            size_gb = int(disk.Size) / (1024**3) if disk.Size else 0
            model = disk.Model.strip()
            is_ssd = any(x in model.upper() for x in ['SSD', 'NVMe', 'MZVL', 'PM9', '970', '980', '990'])
            disks.append({
                'model': model,
                'size': f"{size_gb:.0f} GB",
                'type': 'SSD' if is_ssd else 'HDD'
            })
        return disks
    except:
        return []

def get_battery_info():
    """Info de la batería (si existe)"""
    try:
        battery = psutil.sensors_battery()
        if battery is None:
            return None
        
        return {
            'percent': battery.percent,
            'plugged': battery.power_plugged,
            'secs_left': battery.secsleft if battery.secsleft != psutil.POWER_TIME_UNLIMITED else None
        }
    except:
        return None

# Cache de info estática
_sys_info_cache = None
_gpu_info_cache = None
_disk_info_cache = None

def get_stats():
    global _sys_info_cache, _gpu_info_cache, _disk_info_cache
    
    # CPU
    cpu_percent = psutil.cpu_percent(interval=0.5)
    cpu_freq = psutil.cpu_freq()
    cpu_per_core = psutil.cpu_percent(percpu=True)
    
    # RAM
    ram = psutil.virtual_memory()
    
    # Disk
    disk = psutil.disk_usage('C:\\')
    
    # Network
    net_sent, net_recv = get_network_speed()
    
    # Top processes
    top_procs = get_top_processes()
    
    # Network processes
    net_procs = get_network_processes()
    
    # Sensors (temps, fans, GPU stats)
    sensors = get_sensors()
    
    # System info (cached)
    if _sys_info_cache is None:
        _sys_info_cache = get_system_info()
    if _gpu_info_cache is None:
        _gpu_info_cache = get_gpu_info()
    if _disk_info_cache is None:
        _disk_info_cache = get_disk_info()
    
    # Uptime
    boot_time = psutil.boot_time()
    uptime_seconds = time.time() - boot_time
    
    return {
        'cpu': {
            'percent': cpu_percent,
            'per_core': cpu_per_core,
            'freq': cpu_freq.current if cpu_freq else 0,
            'cores': psutil.cpu_count()
        },
        'ram': {
            'percent': ram.percent,
            'used': ram.used,
            'total': ram.total
        },
        'disk': {
            'percent': disk.percent,
            'used': disk.used,
            'total': disk.total
        },
        'network': {
            'sent_speed': net_sent,
            'recv_speed': net_recv
        },
        'processes': top_procs,
        'network_processes': net_procs,
        'sensors': sensors,
        'system': _sys_info_cache,
        'gpu': _gpu_info_cache,
        'disks': _disk_info_cache,
        'battery': get_battery_info(),
        'uptime': uptime_seconds
    }

class APIHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/api/stats':
            stats = get_stats()
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps(stats).encode())
        else:
            super().do_GET()
    
    def log_message(self, format, *args):
        pass

if __name__ == '__main__':
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    server = HTTPServer(('localhost', 8000), APIHandler)
    print('PC Dashboard server running at http://localhost:8000')
    server.serve_forever()