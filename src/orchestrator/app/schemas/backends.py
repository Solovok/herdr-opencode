"""Pydantic schemas for backends."""

from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field, ConfigDict
from app.models.providers import BackendType


class BackendCreate(BaseModel):
    """Schema for creating backend."""
    id: str = Field(..., description="Backend ID")
    provider_id: str = Field(..., description="Provider ID")
    backend_type: BackendType = Field(..., description="Backend type")
    name: str = Field(..., description="Backend name")
    description: Optional[str] = Field(None, description="Backend description")
    supports_streaming: bool = Field(True, description="Supports streaming")
    supports_tools: bool = Field(True, description="Supports tools")
    supports_vision: bool = Field(False, description="Supports vision")
    config: Optional[Dict[str, Any]] = Field(None, description="Backend config")


class BackendUpdate(BaseModel):
    """Schema for updating backend."""
    name: Optional[str] = None
    description: Optional[str] = None
    supports_streaming: Optional[bool] = None
    supports_tools: Optional[bool] = None
    supports_vision: Optional[bool] = None
    config: Optional[Dict[str, Any]] = None


class BackendResponse(BaseModel):
    """Schema for backend response."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    provider_id: str
    backend_type: BackendType
    name: str
    description: Optional[str]
    supports_streaming: bool
    supports_tools: bool
    supports_vision: bool
    config: Optional[Dict[str, Any]]
    created_at: str
    updated_at: Optional[str]


class BackendCapabilitiesResponse(BaseModel):
    """Schema for backend capabilities response."""
    name: str
    version: str
    backend_types: List[str]
    supports_streaming: bool
    supports_export: bool
    supports_import: bool
    supports_questions: bool
    supports_permissions: bool
    supports_usage_metadata: bool
    auth_type: str
    limitations: List[str]
    tested_date: Optional[str] = None
    smoke_test_passed: bool = False


class BackendValidationResponse(BaseModel):
    """Schema for backend validation response."""
    backend_id: str
    results: Dict[str, Any]
