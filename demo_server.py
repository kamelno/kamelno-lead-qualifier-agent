from contextlib import asynccontextmanager
from app.main import app

@asynccontextmanager
async def demo_lifespan(app):
    yield

app.router.lifespan_context = demo_lifespan
