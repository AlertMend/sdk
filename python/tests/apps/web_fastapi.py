from fastapi import FastAPI
from work import order

app = FastAPI()


@app.get("/orders/{order_id}")
def read_order(order_id: int):
    return order(order_id)


@app.get("/async/{order_id}")
async def read_async(order_id: int):
    return order(order_id)
