"""
Evidence Sidecar - Main FastAPI Application
Provides tamper evidence, quote cards, and prompt injection protection for AnythingLLM.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse

from config import settings
from database import get_db
from ingest import router as ingest_router
from chat import router as chat_router

# Initialize FastAPI app
app = FastAPI(
    title="Evidence Sidecar",
    description="Audit-grade innovation layer for AnythingLLM",
    version="0.1.0",
    docs_url="/evidence/docs",
    redoc_url="/evidence/redoc",
)

# CORS middleware for development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(ingest_router)
app.include_router(chat_router)


# Mount static files for dashboard
app.mount("/evidence/dashboard/static", StaticFiles(directory="/app/static"), name="static")


@app.get("/evidence/dashboard")
async def dashboard_redirect():
    """Redirect to the dashboard HTML file."""
    return RedirectResponse(url="/evidence/dashboard/static/dashboard.html")


@app.on_event("startup")
async def startup():
    """Initialize database on startup."""
    get_db()


@app.get("/evidence/health")
async def health():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "service": "evidence-sidecar",
        "version": "0.1.0",
        "anythingllm_base": settings.anythingllm_base
    }


@app.get("/evidence/config")
async def get_config():
    """Get current configuration (non-sensitive)."""
    return {
        "anythingllm_base": settings.anythingllm_base,
        "max_quote_length": settings.max_quote_length,
        "injection_block_threshold": settings.injection_block_threshold,
        "injection_warn_threshold": settings.injection_warn_threshold,
    }


@app.get("/evidence/stats")
async def get_stats():
    """Get statistics about indexed documents and runs."""
    db = get_db()
    
    docs = db.list_documents(limit=1000)
    runs = db.list_runs(limit=1000)
    
    # Count by verification status
    verified_runs = sum(1 for r in runs if r.verified)
    
    # Count by risk level
    risk_counts = {"LOW": 0, "MED": 0, "HIGH": 0, "CRITICAL": 0}
    for run in runs:
        if run.scan_score in risk_counts:
            risk_counts[run.scan_score] += 1
    
    return {
        "documents": {
            "total": len(docs),
            "total_chunks": sum(d.chunk_count for d in docs)
        },
        "runs": {
            "total": len(runs),
            "verified": verified_runs,
            "unverified": len(runs) - verified_runs
        },
        "injection_risk_distribution": risk_counts
    }
