from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.api.tutor import OracleResolver, create_tutor_router, create_vision_router
from app.core.config import get_settings
from app.services.practice_oracle import resolve_practice_oracle
from app.services.tutor_engine import TutorEngine
from app.services.tutor_runtime import build_tutor_engine
from app.services.vision import ImageExplainer, build_image_explainer


def create_app(*, tutor_engine: TutorEngine | None = None, resolve_tutor_oracle: OracleResolver | None = None,
               image_explainer: ImageExplainer | None = None) -> FastAPI:
    description = ('Student-only personal workspace. AI is intentionally not implemented yet.' if tutor_engine is None
                   else 'Student-only personal workspace with an optional tutor.')
    application = FastAPI(title='AI Study Assistant – Foundation API', version='0.1.0', description=description)
    application.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_allowed, allow_credentials=True,
                               allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
                               allow_headers=['Authorization', 'Content-Type', 'X-Study-Client'])
    application.include_router(router, prefix='/api/v1')
    if tutor_engine is not None:
        application.include_router(create_tutor_router(tutor_engine, resolve_oracle=resolve_tutor_oracle), prefix='/api/v1')
    if image_explainer is not None:
        application.include_router(create_vision_router(image_explainer), prefix='/api/v1')

    @application.get('/api/v1/health', tags=['system'])
    def health():
        return {'status': 'ok', 'version': '0.1.0', 'ai_enabled': tutor_engine is not None,
                'vision_enabled': image_explainer is not None}

    return application


def create_configured_app() -> FastAPI:
    """App chạy thật: Tutor bật khi TUTOR_ENABLED=true, đọc ảnh bật khi VISION_ENABLED=true (cần GEMINI_API_KEY)."""
    settings = get_settings()
    engine = build_tutor_engine(settings)
    return create_app(tutor_engine=engine, resolve_tutor_oracle=resolve_practice_oracle if engine else None,
                      image_explainer=build_image_explainer(settings))


app = create_configured_app()
