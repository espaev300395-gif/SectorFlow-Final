"""Local runner with an externally started Redis. For Compose use compose.yaml."""
import subprocess
import signal
import sys
import os
import time
from pathlib import Path

processes = {}
def start(name, *args, **env):
    processes[name] = subprocess.Popen([sys.executable,*args],env={**os.environ,**env})
    Path('data',name+'.pid').write_text(str(processes[name].pid))

if __name__=='__main__':
    signal.signal(signal.SIGINT, signal.default_int_handler)
    Path('data').mkdir(exist_ok=True)
    try:
        for i in range(4):
            start(f'shard{i}','-m','uvicorn','shard:app','--port',str(8100+i),'--no-access-log',NODE=str(i))
        start('worker','worker.py')
        start('gateway','-m','uvicorn','gateway:app','--port','8080','--no-access-log')
        while all(p.poll() is None for p in processes.values()):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in processes.values():
            p.terminate()
        for p in processes.values():
            p.wait()
