from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from work import order


async def read_order(request):
    return JSONResponse(order(request.path_params["order_id"]))


app = Starlette(routes=[Route("/orders/{order_id:int}", read_order)])
