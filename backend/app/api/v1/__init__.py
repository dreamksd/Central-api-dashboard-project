from fastapi import APIRouter

from app.api.v1 import alerts_system, auth, devices, metrics, users

api_router = APIRouter(prefix="/api/v1")
for module in (auth, users, devices, metrics, alerts_system):
    api_router.include_router(module.router)
