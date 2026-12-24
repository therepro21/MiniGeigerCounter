import json
import sys
import time
import urllib.request
from pathlib import Path


def audit(report, rc):
    packages = report['dependencies']
    if not packages or rc not in (0, 1):
        raise RuntimeError('Paketprüfung unvollständig')
    issues = []
    for package in packages:
        for issue in package['vulns']:
            print(package['name'], issue['id'], issue['fix_versions'], file=sys.stderr)
            issues.append(issue)
    if (rc and not issues) or any(v['fix_versions'] for v in issues):
        raise RuntimeError('Paketprüfung fehlgeschlagen oder Sicherheitsupdate erforderlich')


def check(stage, cfg):
    gpio = cfg.get('counter_type','').endswith('_gpio')
    dev = cfg.get('audio_device')
    if stage == 'pre':
        import reportlab
        import sounddevice as sd
        if gpio:
            import gpiozero, lgpio
        elif dev is not None:
            # PortAudio can hide a busy capture device until the old service stops.
            try:
                sd.query_devices(int(dev),'input')
            except (ValueError, sd.PortAudioError) as error:
                print('Audioeingang wird nach Dienstwechsel geprüft',error)
        return
    version = Path(__file__).with_name('VERSION').read_text().strip()
    base = 'http://127.0.0.1:' + str(cfg.get('web_port',8734))
    def get(path):
        with urllib.request.urlopen(base+path, timeout=3) as response:
            return json.load(response)
    for attempt in range(20):
        try:
            if get('/openapi.json')['info']['version'] != version:
                raise ValueError('Falsche Version')
            state = get('/api/state')
            if gpio and not state['device_name'].startswith('GPIO BCM '):
                raise ValueError(state['device_name'])
            if not gpio and dev is not None and not state['sample_rate']:
                raise ValueError(state['device_name'])
            get('/api/history?hours=1')
            return
        except (OSError, ValueError, KeyError) as error:
            if attempt == 19:
                raise
            print(error)
            time.sleep(1)


if __name__ == '__main__':
    if sys.argv[1] == 'audit':
        audit(json.loads(Path(sys.argv[2]).read_text()), int(sys.argv[3]))
    else:
        check(sys.argv[1], json.loads(Path('/var/lib/minigeiger/config.json').read_text()))
