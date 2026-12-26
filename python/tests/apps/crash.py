import sys
import threading

how = sys.argv[1]
print("about to crash")
if how == "own_hook":
    sys.excepthook = lambda *_: print("my own hook", file=sys.stderr)
if how == "thread":
    t = threading.Thread(target=lambda: 1 / 0, name="stock-sync")
    t.start()
    t.join()
    print("still running")
elif how == "ctrl_c":
    raise KeyboardInterrupt
else:
    raise LookupError("bad stock")
