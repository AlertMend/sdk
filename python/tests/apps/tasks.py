import os

from celery import Celery

folder = os.environ["BROKER_DIR"]
app = Celery("tasks", broker="filesystem://", backend=f"file://{folder}/results")
app.conf.broker_transport_options = {
    "data_folder_in": f"{folder}/queue",
    "data_folder_out": f"{folder}/queue",
    "control_folder": f"{folder}/control",
}


@app.task
def charge(order_id):
    print("charging", order_id)
    return order_id
