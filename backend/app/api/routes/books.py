import os
from fastapi import APIRouter, HTTPException, File, UploadFile
from fastapi.responses import FileResponse
from app.core.logger import get_logger

log = get_logger(__name__)
router = APIRouter()

BOOKS_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), '../../../../test_data')
)


@router.post('/upload')
async def upload_book(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file selected")
    if not file.filename.lower().endswith('.epub'):
        raise HTTPException(status_code=400, detail="Only EPUB files are supported.")
    
    if not os.path.exists(BOOKS_DIR):
        os.makedirs(BOOKS_DIR, exist_ok=True)

    file_path = os.path.join(BOOKS_DIR, file.filename)
    try:
        content = await file.read()
        with open(file_path, 'wb') as f:
            f.write(content)
        log.info('Book uploaded successfully: %s (%d bytes)', file.filename, len(content))
        return {'status': 'success', 'filename': file.filename}
    except Exception as e:
        log.error('Failed to save uploaded book %s: %s', file.filename, e)
        raise HTTPException(status_code=500, detail=f"Failed to save file: {str(e)}")


@router.get('/{book_id}')
def get_book(book_id: str):
    book_path = os.path.join(BOOKS_DIR, book_id)
    if not os.path.exists(book_path):
        log.warning('Book not found: %s (looked in %s)', book_id, BOOKS_DIR)
        raise HTTPException(status_code=404, detail=f'Book not found: {book_id}')
    log.info('Serving book: %s (%d bytes)', book_id, os.path.getsize(book_path))
    return FileResponse(
        book_path,
        media_type='application/epub+zip',
        headers={'Content-Disposition': f'inline; filename={book_id}'},
    )


@router.get('/')
def list_books():
    if not os.path.isdir(BOOKS_DIR):
        log.error('BOOKS_DIR does not exist: %s', BOOKS_DIR)
        raise HTTPException(status_code=500, detail='Books directory not configured.')
    books = [f for f in os.listdir(BOOKS_DIR) if f.endswith('.epub')]
    log.info('Listing %d books from %s', len(books), BOOKS_DIR)
    return {'books': books}
