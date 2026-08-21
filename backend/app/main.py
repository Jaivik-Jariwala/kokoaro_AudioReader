from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.core.logger import get_logger
from app.api.routes.websockets import router as websockets_router
from app.api.routes.config import router as config_router
from app.api.routes.books import router as books_router
from app.api.routes.logs import router as logs_router
from app.core.detailed_logger import log_system_stats


log = get_logger(__name__)

app = FastAPI(title=settings.PROJECT_NAME)

app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

app.include_router(websockets_router, prefix='/ws',         tags=['WebSockets'])
app.include_router(config_router,     prefix='/api/config', tags=['Config'])
app.include_router(books_router,      prefix='/api/books',  tags=['Books'])
app.include_router(logs_router,       prefix='/api/logs',   tags=['Logs'])


@app.on_event('startup')
async def on_startup():
    log.info('AI Reader Backend starting up | kaggle_url=%s',
             settings.KAGGLE_NGROK_URL or 'NONE')
    log_system_stats("STARTUP")


@app.on_event('shutdown')
async def on_shutdown():
    log.info('AI Reader Backend shutting down')


@app.get('/')
def read_root():
    return {'message': f'{settings.PROJECT_NAME} is running'}
