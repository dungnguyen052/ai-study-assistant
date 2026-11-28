from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.api.tutor import OracleResolver, create_tutor_router
from app.core.config import get_settings
from app.services.tutor_engine import TutorEngine


def create_app(*, tutor_engine: TutorEngine | None = None, resolve_tutor_oracle: OracleResolver | None = None) -> FastAPI:
    description = ('Student-only personal workspace. AI is intentionally not implemented yet.' if tutor_engine is None
                   else 'Student-only personal workspace with an optional tutor.')
    application = FastAPI(title='AI Study Assistant – Foundation API', version='0.1.0', description=description)
    application.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_allowed, allow_credentials=True,
                               allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
                               allow_headers=['Authorization', 'Content-Type', 'X-Study-Client'])
    application.include_router(router, prefix='/api/v1')
    if tutor_engine is not None:
        application.include_router(create_tutor_router(tutor_engine, resolve_oracle=resolve_tutor_oracle), prefix='/api/v1')

    @application.get('/api/v1/health', tags=['system'])
    def health():
        return {'status': 'ok', 'version': '0.1.0', 'ai_enabled': tutor_engine is not None}

    return application


app = create_app()
