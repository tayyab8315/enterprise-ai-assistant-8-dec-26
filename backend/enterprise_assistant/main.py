from fastapi import FastAPI

from .settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="Enterprise AI Assistant", version="0.1.0",
                  docs_url=None if settings.app_env == "production" else "/docs",
                  redoc_url=None)
    # No chat or business endpoints until authentication and authorization exist.
    @app.get("/health/live")
    def live():
        return {"status": "alive"}

    return app


app = create_app()
