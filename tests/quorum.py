"""Linux only. Start dev.py with fresh data and run before visiting the UI."""
import os
import signal
import httpx
from pathlib import Path

def pause(i,sig):
    os.kill(int(Path('data',f'shard{i}.pid').read_text()),sig)


def price():
    return httpx.get('http://127.0.0.1:8080/api/stats',timeout=10,trust_env=False).json()['price']


try:
    pause(0,signal.SIGSTOP)
    pause(1,signal.SIGSTOP)
    assert price() is None
    pause(1,signal.SIGCONT)
    assert price()==15000
    print('PASS cold gateway needs 2 out of 3 voters')
finally:
    for i in [0,1]:
        pause(i,signal.SIGCONT)
