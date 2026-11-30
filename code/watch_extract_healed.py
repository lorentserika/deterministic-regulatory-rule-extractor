# -*- coding: utf-8 -*-
"""watch_extract_healed.py — ootab extract_healed.py loppu ja kavitab
seejarel finalize_healed_sql.py. Turvas: kui logi-mtime ei muutu >20 min,
peetakse ekstrakt surnuks ja PEATUTAKSE ilma finalize'ta (exit 2).
"""
import os
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(BASE, 'out', 'segments_healed_rules.log')

STALL_S = 20 * 60
last_mtime = os.path.getmtime(LOG) if os.path.exists(LOG) else 0
last_change = time.time()

while True:
    time.sleep(120)
    try:
        with open(LOG, encoding='utf-8') as f:
            tail = f.readlines()[-3:]
    except FileNotFoundError:
        tail = []
    if any('VALMIS' in l for l in tail):
        print('ekstrakt VALMIS — kavitan finalize', flush=True)
        break
    m = os.path.getmtime(LOG) if os.path.exists(LOG) else 0
    if m != last_mtime:
        last_mtime = m
        last_change = time.time()
    if time.time() - last_change > STALL_S:
        print('STALL: logi ei muutunud >20 min — ekstrakt ilmselt surnud; '
              'finalize\'ta EI jooksuta', flush=True)
        sys.exit(2)
    print('ootan...', tail[-1].strip() if tail else '(logi pole)',
          flush=True)

r = subprocess.run([sys.executable, '-X', 'utf8',
                    os.path.join(BASE, 'finalize_healed_sql.py')],
                   capture_output=True, text=True, encoding='utf-8')
print(r.stdout)
print(r.stderr, file=sys.stderr)
sys.exit(r.returncode)
