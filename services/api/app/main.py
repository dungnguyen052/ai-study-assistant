from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes import router
from app.core.config import get_settings

app = FastAPI(title='AI Study Assistant API', version='0.2.0', description='Personal study workspace with source-grounded AI features.')
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_allowed, allow_credentials=True, allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], allow_headers=['Authorization', 'Content-Type'])
app.include_router(router, prefix='/api/v1')


@app.get('/api/v1/health', tags=['system'])
def health():
    settings = get_settings()
    return {
        'status': 'ok',
        'version': '0.2.0',
        'ai_enabled': settings.ai_enabled,
        'ai_status': settings.ai_status,
    }
