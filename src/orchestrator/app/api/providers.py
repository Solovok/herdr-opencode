"""Provider management API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime

from app.db.session import get_db
from app.models.providers import Provider, Backend, BackendType
from app.core.logging import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/providers", tags=["providers"])


# Request/Response schemas

class ProviderResponse(BaseModel):
    """Provider information."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    display_name: str
    auth_method: str
    base_url: Optional[str]
    docs_url: Optional[str]
    created_at: datetime
    updated_at: Optional[datetime]


class BackendResponse(BaseModel):
    """Backend information."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    provider_id: str
    backend_type: str
    name: str
    description: Optional[str]
    supports_streaming: bool
    supports_tools: bool
    supports_vision: bool
    config: Optional[dict]
    created_at: datetime
    updated_at: Optional[datetime]


class ProviderWithBackendsResponse(BaseModel):
    """Provider with its available backends."""
    provider: ProviderResponse
    backends: List[BackendResponse]


class ProviderCreateRequest(BaseModel):
    """Request to create a new provider."""
    id: str = Field(..., description="Unique provider ID (e.g., 'anthropic', 'openai')")
    name: str = Field(..., description="Internal provider name")
    display_name: str = Field(..., description="Human-readable display name")
    auth_method: str = Field(..., description="Authentication method (e.g., 'api_key', 'oauth')")
    base_url: Optional[str] = Field(None, description="Base API URL")
    docs_url: Optional[str] = Field(None, description="Documentation URL")


class BackendCreateRequest(BaseModel):
    """Request to create a new backend."""
    id: str = Field(..., description="Unique backend ID")
    provider_id: str = Field(..., description="Parent provider ID")
    backend_type: str = Field(..., description="Backend type: 'api' or 'subscription_cli'")
    name: str = Field(..., description="Backend name")
    description: Optional[str] = Field(None, description="Backend description")
    supports_streaming: bool = Field(True, description="Whether streaming is supported")
    supports_tools: bool = Field(True, description="Whether tool use is supported")
    supports_vision: bool = Field(False, description="Whether vision/image inputs are supported")
    config: Optional[dict] = Field(None, description="Additional backend configuration")


# Endpoints

@router.get("", response_model=List[ProviderResponse])
async def list_providers(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """
    List all available providers.

    Returns a list of AI providers configured in the system.
    """
    providers = db.query(Provider).order_by(Provider.created_at.desc()).limit(limit).offset(offset).all()
    return providers


@router.get("/{provider_id}", response_model=ProviderWithBackendsResponse)
async def get_provider(
    provider_id: str,
    db: Session = Depends(get_db)
):
    """
    Get provider by ID with its available backends.

    Returns detailed information about a provider including all its backends.
    """
    provider = db.query(Provider).filter(Provider.id == provider_id).first()
    if not provider:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id} not found")

    backends = db.query(Backend).filter(Backend.provider_id == provider_id).all()

    return ProviderWithBackendsResponse(
        provider=ProviderResponse.from_orm(provider),
        backends=[BackendResponse.from_orm(b) for b in backends]
    )


@router.post("", response_model=ProviderResponse, status_code=201)
async def create_provider(
    request: ProviderCreateRequest,
    db: Session = Depends(get_db)
):
    """
    Create a new provider.

    This is typically done during system initialization or when adding
    support for a new AI provider.
    """
    # Check if provider already exists
    existing = db.query(Provider).filter(Provider.id == request.id).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Provider {request.id} already exists")

    provider = Provider(
        id=request.id,
        name=request.name,
        display_name=request.display_name,
        auth_method=request.auth_method,
        base_url=request.base_url,
        docs_url=request.docs_url,
    )

    db.add(provider)
    db.commit()
    db.refresh(provider)

    logger.info("provider_created", provider_id=provider.id, name=provider.name)

    return provider


@router.get("/{provider_id}/backends", response_model=List[BackendResponse])
async def list_provider_backends(
    provider_id: str,
    backend_type: Optional[str] = Query(None, description="Filter by backend type"),
    db: Session = Depends(get_db)
):
    """
    List all backends for a provider.

    Optionally filter by backend type ('api' or 'subscription_cli').
    """
    # Verify provider exists
    provider = db.query(Provider).filter(Provider.id == provider_id).first()
    if not provider:
        raise HTTPException(status_code=404, detail=f"Provider {provider_id} not found")

    query = db.query(Backend).filter(Backend.provider_id == provider_id)

    if backend_type:
        try:
            bt = BackendType(backend_type)
            query = query.filter(Backend.backend_type == bt)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid backend type: {backend_type}")

    backends = query.all()
    return backends


@router.post("/backends", response_model=BackendResponse, status_code=201)
async def create_backend(
    request: BackendCreateRequest,
    db: Session = Depends(get_db)
):
    """
    Create a new backend for a provider.

    A backend represents a specific way to access a provider's API
    (e.g., direct API access vs. CLI subscription).
    """
    # Verify provider exists
    provider = db.query(Provider).filter(Provider.id == request.provider_id).first()
    if not provider:
        raise HTTPException(status_code=404, detail=f"Provider {request.provider_id} not found")

    # Check if backend already exists
    existing = db.query(Backend).filter(Backend.id == request.id).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Backend {request.id} already exists")

    # Validate backend type
    try:
        backend_type_enum = BackendType(request.backend_type)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid backend type: {request.backend_type}")

    backend = Backend(
        id=request.id,
        provider_id=request.provider_id,
        backend_type=backend_type_enum,
        name=request.name,
        description=request.description,
        supports_streaming=request.supports_streaming,
        supports_tools=request.supports_tools,
        supports_vision=request.supports_vision,
        config=request.config,
    )

    db.add(backend)
    db.commit()
    db.refresh(backend)

    logger.info("backend_created", backend_id=backend.id, provider_id=backend.provider_id)

    return backend


@router.get("/backends/{backend_id}", response_model=BackendResponse)
async def get_backend(
    backend_id: str,
    db: Session = Depends(get_db)
):
    """
    Get backend by ID.

    Returns detailed information about a specific backend.
    """
    backend = db.query(Backend).filter(Backend.id == backend_id).first()
    if not backend:
        raise HTTPException(status_code=404, detail=f"Backend {backend_id} not found")
    return backend
