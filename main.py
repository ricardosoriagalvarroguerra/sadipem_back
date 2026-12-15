from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers import router
import warmup

# Only allow requests from the production frontend hosted on Railway
origins = ["https://sadipemfront-production.up.railway.app"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs in a background thread: the server starts accepting requests right
    # away, and requests for an entry still being built wait for it.
    warmup.start()
    yield


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    # Credentials such as cookies or Authorization headers are permitted
    # because the allowed origins list does not contain a wildcard.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

@app.get("/")
def root():
    return {"message": "API Brasil SADIPEM"}
