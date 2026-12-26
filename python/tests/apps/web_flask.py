from flask import Flask
from work import order

app = Flask(__name__)


@app.get("/orders/<int:order_id>")
def read_order(order_id):
    return order(order_id)
