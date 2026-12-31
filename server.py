import psutil
import wmi
import json
import time
from http.server import HTTPServer, SimpleHTTPRequestHandler
import os

c = wmi.WMI()

# Estado global para medir velocidad de red
_last_net = None
_last_net_time = None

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
        pass  # Suppress logging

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
    
    # Ordenar por memoria descendente
    procs.sort(key=lambda x: x['memory'], reverse=True)
    return procs[:10]

def get_system_info():
    """Info estática del sistema (se cachea)"""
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
    """Info de la GPU"""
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
            # Samsung MZVL8 = NVMe SSD, etc.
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
        
        # Intentar obtener más info vía WMI
        cycles = None
        health = None
        try:
            for bat in c.Win32_Battery():
                cycles = bat.DesignVoltage
                health = bat.Status
        except:
            pass
        
        return {
            'percent': battery.percent,
            'plugged': battery.power_plugged,
            'secs_left': battery.secsleft if battery.secsleft != psutil.POWER_TIME_UNLIMITED else None
        }
    except:
        return None

def get_stats():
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
    
    # System info (cacheado Would be better, but simple for now)
    sys_info = get_system_info()
    gpu_info = get_gpu_info()
    disk_info = get_disk_info()
    battery = get_battery_info()
    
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
        'system': sys_info,
        'gpu': gpu_info,
        'disks': disk_info,
        'battery': battery,
        'uptime': uptime_seconds
    }

# Cache de info estática
_system_cache = None
_gpu_cache = None
_disk_cache = None

if __name__ == '__main__':
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    server = HTTPServer(('localhost', 8000), APIHandler)
    print('PC Dashboard server running at http://localhost:8000')
    server.serve_forever()