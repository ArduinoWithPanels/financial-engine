from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1 import router as simulation_router
from app.api.optimize import router as optimize_router
from app.api.export import router as export_router

app = FastAPI(
    title="Retirement Modeling Engine API",
    description="Extensible cash-flow, progressive tax/RMD, Monte Carlo, and optimization engine.",
    version="0.3.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(simulation_router)
app.include_router(optimize_router)
app.include_router(export_router)