import asyncio
from contextlib import asynccontextmanager, nullcontext
import logging
import socket

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
import uvicorn

from backend.app.core.config import settings
from backend.app.worker.machine import PairingError, accept_code

HOST = "127.0.0.1"
PORT = 17843
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


@app.middleware("http")
async def local_origin(request: Request, call_next):
    origin = request.headers.get("origin")
    if (request.headers.get("host") != f"{HOST}:{PORT}"
            or not origin or origin not in settings.CORS_ORIGINS
            or request.url.path != "/benchmark"):
        return Response(status_code=403)
    headers = {"Access-Control-Allow-Origin": origin, "Vary": "Origin", "Cache-Control": "no-store"}
    if request.method == "OPTIONS":
        headers.update({"Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "Content-Type",
                        "Access-Control-Allow-Private-Network": "true"})
        return Response(status_code=204, headers=headers)
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        return JSONResponse({"detail": "Yêu cầu không hợp lệ."}, status_code=415, headers=headers)
    response = await call_next(request)
    response.headers.update(headers)
    return response


class BenchmarkRequest(BaseModel):
    code: str = Field(pattern=r"^[0-9a-f]{20}$")


@app.post("/benchmark")
async def start(request: BenchmarkRequest):
    try:
        return {"status": await accept_code(request.code, enqueue=True)}
    except PairingError as err:
        raise HTTPException(409, str(err)) from None


class LocalServer(uvicorn.Server):
    # The worker owns process-level shutdown signals.
    def capture_signals(self):
        return nullcontext()


@asynccontextmanager
async def local_listener():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((HOST, PORT))
            sock.listen()
        except OSError:
            logging.getLogger(__name__).warning("Local benchmark port %d unavailable", PORT)
            yield
            return
        server = LocalServer(uvicorn.Config(app, log_config=None, access_log=False, lifespan="off",
                                            proxy_headers=False, timeout_graceful_shutdown=5))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            yield
        finally:
            server.should_exit = True
            await task
