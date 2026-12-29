import os

config = {"workers": int(os.environ.get("WORKERS", "0")), "limit_time_real": 10, "limit_time_real_cron": -1}
