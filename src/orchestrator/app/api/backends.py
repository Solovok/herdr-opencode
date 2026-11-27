"""API endpoints for backends."""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.backends import (
    BackendCreate,
    BackendUpdate,
    BackendResponse,
    BackendCapabilitiesResponse,
    BackendValidationResponse,
)
from app.services.backend_service import backend_service

router = APIRouter(prefix="/backends", tags=["backends"])


@router.get("", response_model=List[BackendResponse])
async def list_backends(
    provider_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """List all backends.

    Args:
        provider_id: Optional filter by provider
        db: Database session

    Returns:
        List of backends
    """
    backends = backend_service.list_backends(db, provider_id=provider_id)
    return [
        BackendResponse(
            id=b.id,
            provider_id=b.provider_id,
            backend_type=b.backend_type,
            name=b.name,
            description=b.description,
            supports_streaming=b.supports_streaming,
            supports_tools=b.supports_tools,
            supports_vision=b.supports_vision,
            config=b.config,
            created_at=b.created_at.isoformat() if b.created_at else None,
            updated_at=b.updated_at.isoformat() if b.updated_at else None,
        )
        for b in backends
    ]


@router.get("/{backend_id}", response_model=BackendResponse)
async def get_backend(
    backend_id: str,
    db: Session = Depends(get_db)
):
    """Get backend by ID.

    Args:
        backend_id: Backend ID
        db: Database session

    Returns:
        Backend details
    """
    backend = backend_service.get_backend(backend_id, db)
    if not backend:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backend {backend_id} not found"
        )

    return BackendResponse(
        id=backend.id,
        provider_id=backend.provider_id,
        backend_type=backend.backend_type,
        name=backend.name,
        description=backend.description,
        supports_streaming=backend.supports_streaming,
        supports_tools=backend.supports_tools,
        supports_vision=backend.supports_vision,
        config=backend.config,
        created_at=backend.created_at.isoformat() if backend.created_at else None,
        updated_at=backend.updated_at.isoformat() if backend.updated_at else None,
    )


@router.post("", response_model=BackendResponse, status_code=status.HTTP_201_CREATED)
async def create_backend(
    backend: BackendCreate,
    db: Session = Depends(get_db)
):
    """Create new backend.

    Args:
        backend: Backend data
        db: Database session

    Returns:
        Created backend
    """
    try:
        created = backend_service.create_backend(backend, db)
        return BackendResponse(
            id=created.id,
            provider_id=created.provider_id,
            backend_type=created.backend_type,
            name=created.name,
            description=created.description,
            supports_streaming=created.supports_streaming,
            supports_tools=created.supports_tools,
            supports_vision=created.supports_vision,
            config=created.config,
            created_at=created.created_at.isoformat() if created.created_at else None,
            updated_at=created.updated_at.isoformat() if created.updated_at else None,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.patch("/{backend_id}", response_model=BackendResponse)
async def update_backend(
    backend_id: str,
    update: BackendUpdate,
    db: Session = Depends(get_db)
):
    """Update backend.

    Args:
        backend_id: Backend ID
        update: Update data
        db: Database session

    Returns:
        Updated backend
    """
    backend = backend_service.update_backend(backend_id, update, db)
    if not backend:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backend {backend_id} not found"
        )

    return BackendResponse(
        id=backend.id,
        provider_id=backend.provider_id,
        backend_type=backend.backend_type,
        name=backend.name,
        description=backend.description,
        supports_streaming=backend.supports_streaming,
        supports_tools=backend.supports_tools,
        supports_vision=backend.supports_vision,
        config=backend.config,
        created_at=backend.created_at.isoformat() if backend.created_at else None,
        updated_at=backend.updated_at.isoformat() if backend.updated_at else None,
    )


@router.delete("/{backend_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_backend(
    backend_id: str,
    db: Session = Depends(get_db)
):
    """Delete backend.

    Args:
        backend_id: Backend ID
        db: Database session
    """
    deleted = backend_service.delete_backend(backend_id, db)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backend {backend_id} not found"
        )


@router.get("/{backend_id}/capabilities", response_model=BackendCapabilitiesResponse)
async def get_capabilities(
    backend_id: str,
    db: Session = Depends(get_db)
):
    """Get backend capabilities.

    Args:
        backend_id: Backend ID
        db: Database session

    Returns:
        Capabilities metadata
    """
    try:
        caps = await backend_service.get_capabilities(backend_id, db)
        return BackendCapabilitiesResponse(
            name=caps.name,
            version=caps.version,
            backend_types=[bt.value for bt in caps.backend_types],
            supports_streaming=caps.supports_streaming,
            supports_export=caps.supports_export,
            supports_import=caps.supports_import,
            supports_questions=caps.supports_questions,
            supports_permissions=caps.supports_permissions,
            supports_usage_metadata=caps.supports_usage_metadata,
            auth_type=caps.auth_type,
            limitations=caps.limitations,
            tested_date=caps.tested_date,
            smoke_test_passed=caps.smoke_test_passed,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e)
        )


@router.post("/{backend_id}/validate", response_model=BackendValidationResponse)
async def validate_backend(
    backend_id: str,
    db: Session = Depends(get_db)
):
    """Validate backend authentication.

    Args:
        backend_id: Backend ID
        db: Database session

    Returns:
        Validation results
    """
    try:
        results = await backend_service.validate_backend(backend_id, db)
        return BackendValidationResponse(
            backend_id=backend_id,
            results=results
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e)
        )
