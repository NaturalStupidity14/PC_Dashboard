import psutil
import wmi
import json
from http.server import HTTPServer, SimpleHTTPRequestHandler
import os

c = wmi.WMI()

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

def get_stats():
    # CPU
    cpu_percent = psutil.cpu_percent(interval=1)
    cpu_freq = psutil.cpu_freq()
    
    # RAM
    ram = psutil.virtual_memory()
    
    # Disk
    disk = psutil.disk_usage('C:\\')
    
    # Temperatures (via WMI)
    temps = []
    try:
        for temperature in c.WmiMonitorTemperature():
            temps.append({
                'name': temperature.InstanceName,
                'current': temperature.CurrentTemperature
            })
    except:
        pass
    
    # Uptime
    boot_time = psutil.boot_time()
    uptime_seconds = (psutil.Process().create_time() - boot_time)
    
    return {
        'cpu': {
            'percent': cpu_percent,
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
        'temps': temps,
        'uptime': uptime_seconds
    }

if __name__ == '__main__':
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    server = HTTPServer(('localhost', 8000), APIHandler)
    print('PC Dashboard server running at http://localhost:8000')
    server.serve_forever()