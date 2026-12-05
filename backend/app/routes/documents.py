from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status

from app.config import Settings, get_settings
from app.deps import CurrentUser, current_user, get_llm, get_pool, supervisor
from app.rag.ingest import ingest_document

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.get("")
async def list_documents(pool=Depends(get_pool), _: CurrentUser = Depends(current_user)) -> list:
    async with pool.connection() as conn:
        return await (
            await conn.execute(
                "SELECT id, slug, title, filename, n_chunks, created_at FROM documents "
                "ORDER BY title"
            )
        ).fetchall()


@router.get("/{document_id}/chunks")
async def document_chunks(
    document_id: int, pool=Depends(get_pool), _: CurrentUser = Depends(current_user)
) -> list:
    async with pool.connection() as conn:
        return await (
            await conn.execute(
                "SELECT id, ord, heading, content FROM chunks WHERE document_id = %s ORDER BY ord",
                (document_id,),
            )
        ).fetchall()


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile,
    pool=Depends(get_pool),
    llm=Depends(get_llm),
    settings: Settings = Depends(get_settings),
    user: CurrentUser = Depends(supervisor),
) -> dict:
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"Fichier > {settings.max_upload_mb} Mo"
        )
    try:
        result = await ingest_document(
            pool,
            llm,
            file.filename or "document.txt",
            data,
            uploaded_by=user.id,
            max_chars=settings.chunk_max_chars,
            overlap=settings.chunk_overlap_chars,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return result.__dict__


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: int, pool=Depends(get_pool), _: CurrentUser = Depends(supervisor)
) -> None:
    async with pool.connection() as conn:
        cur = await conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))
    if cur.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document introuvable")
