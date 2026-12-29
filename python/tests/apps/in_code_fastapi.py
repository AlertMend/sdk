# ruff: noqa: I001  alertmend has to be imported before everything else
import alertmend
from fastapi import FastAPI
from work import order

app = FastAPI()


@app.get("/orders/{order_id}")
def read_order(order_id: int):
    alertmend.set_attributes({"order_id": order_id, "nothing": None})
    try:
        raise TypeError("card declined")
    except TypeError as e:
        alertmend.capture_error(e, {"provider": "acme"})
    return order(order_id)
