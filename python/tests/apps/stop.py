import signal
import sys
import time

if "own" in sys.argv:

    def close(*_):
        print("closing")
        sys.exit(7)

    signal.signal(signal.SIGTERM, close)
print("ready", flush=True)
time.sleep(30)
