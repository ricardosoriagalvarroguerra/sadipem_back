import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import CORS_ORIGINS, LOG_LEVEL
from routers import router
import warmup

logging.basicConfig(level=LOG_LEVEL, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs in a background thread: the server starts accepting requests right
    # away, and requests for an entry still being built wait for it.
    warmup.start()
    yield


app = FastAPI(title="API Brasil SADIPEM", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    # Only the production frontend by default (CORS_ORIGINS to change it).
    allow_origins=CORS_ORIGINS,
    # Credentials such as cookies or Authorization headers are permitted
    # because the allowed origins list does not contain a wildcard.
    allow_credentials=True,
    # The API is read-only.
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.include_router(router)

@app.get("/")
def root():
    return {"message": "API Brasil SADIPEM"}
