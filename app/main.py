from fastapi import FastAPI
from database import supabase
from routers import ask, students, firmware, practice

app = FastAPI(
    title="Buddy API",
    description="Backend API for Buddy — AI Learning Companion for CBC Classrooms",
    version="1.0.0"
)

app.include_router(ask.router, prefix="/api/v1", tags=["ask"])
app.include_router(students.router, prefix="/api/v1", tags=["students"])
app.include_router(practice.router, prefix="/api/v1", tags=["practice"])
# Buddy firmware (UNIHIKER K10 voice devices): /buddy/ota/ and /buddy/ws
app.include_router(firmware.router)

@app.get("/")
def root():
    return {
        "status": "online",
        "service": "Buddy API",
        "version": "1.0.0"
    }

@app.get("/health")
def health_check():
    try:
        response = supabase.table("organisations").select("id").limit(1).execute()
        db_status = "connected"
    except Exception as e:
        # Details go to the logs, not to whoever is calling this endpoint.
        print(f"WARNING: health check could not reach the database: {e}")
        db_status = "error"

    return {
        "api": "healthy",
        "database": db_status
    }