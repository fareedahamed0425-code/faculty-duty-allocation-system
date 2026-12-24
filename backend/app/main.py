from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.core.config import settings
from app.db.session import engine, Base, SessionLocal
from app.models.entities import Role, Faculty, User
from app.core.security import get_password_hash, verify_password
from app.seed.seed_data import seed_database
from app.api.v1 import api_router

def init_db():
    try:
        Base.metadata.create_all(bind=engine)
        db = SessionLocal()
        try:
            if db.query(Role).count() == 0:
                seed_database(db, include_demo_data=False)
            else:
                admin_role = db.query(Role).filter(Role.name == "ADMIN").first()
                if admin_role:
                    main_admin = db.query(User).filter(User.email == settings.SUPER_ADMIN_EMAIL).first()
                    if not main_admin:
                        db.add(User(
                            email=settings.SUPER_ADMIN_EMAIL,
                            hashed_password=get_password_hash(settings.SUPER_ADMIN_PASSWORD),
                            full_name=settings.SUPER_ADMIN_NAME,
                            role_id=admin_role.id,
                            is_active=True,
                        ))
                        db.commit()
                    else:
                        changed = False
                        if not main_admin.is_active:
                            main_admin.is_active = True
                            changed = True
                        if main_admin.role_id != admin_role.id:
                            main_admin.role_id = admin_role.id
                            changed = True
                        if not verify_password(settings.SUPER_ADMIN_PASSWORD, main_admin.hashed_password):
                            main_admin.hashed_password = get_password_hash(settings.SUPER_ADMIN_PASSWORD)
                            changed = True
                        if changed:
                            db.commit()
        finally:
            db.close()
    except Exception as e:
        print(f"Database initialization warning: {e}")

# Safe startup initialization (zero mock data)
init_db()

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan
)

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Exception handler for clean error responses
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    if hasattr(exc, "status_code"):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail}
        )
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal Server Error: {str(exc)}"}
    )

# Include API V1 Router
app.include_router(api_router, prefix=settings.API_V1_STR)

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "institution": settings.INSTITUTION_NAME,
        "max_weekly_substitutions": settings.MAX_WEEKLY_SUBSTITUTIONS,
        "max_daily_regular_classes": settings.MAX_DAILY_REGULAR_CLASSES,
        "model": settings.NVIDIA_MODEL
    }

if __name__ == "__main__":
    import os
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=True)
