"""Backend service for managing runtime adapters."""

from typing import Dict, List, Optional
from sqlalchemy.orm import Session

import sys
from pathlib import Path

# Add src directory to path for adapters import
src_dir = Path(__file__).parent.parent.parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from app.models.providers import Backend, BackendType as DBBackendType, Provider
from app.schemas.backends import BackendCreate, BackendUpdate, BackendResponse
from adapters.base import RuntimeAdapter, BackendType, AdapterCapabilities
from adapters.opencode_adapter import OpenCodeAdapter
from adapters.claude_code_adapter import ClaudeCodeAdapter


class BackendService:
    """Service for backend management."""

    # Registry of available adapters
    ADAPTERS = {
        "opencode": OpenCodeAdapter,
        "claude-code-cli": ClaudeCodeAdapter,
    }

    def __init__(self):
        """Initialize service."""
        # Active adapter instances
        self._adapter_instances: Dict[str, RuntimeAdapter] = {}

    def get_adapter(self, backend_id: str, db: Session) -> RuntimeAdapter:
        """Get adapter instance for backend.

        Args:
            backend_id: Backend ID
            db: Database session

        Returns:
            RuntimeAdapter instance

        Raises:
            ValueError: If backend not found or adapter not available
        """
        # Check cache
        if backend_id in self._adapter_instances:
            return self._adapter_instances[backend_id]

        # Load backend from DB
        backend = db.query(Backend).filter(Backend.id == backend_id).first()
        if not backend:
            raise ValueError(f"Backend {backend_id} not found")

        # Get adapter class
        adapter_name = backend.config.get("adapter") if backend.config else None
        if not adapter_name or adapter_name not in self.ADAPTERS:
            raise ValueError(f"No adapter available for backend {backend_id}")

        # Create adapter instance
        adapter_class = self.ADAPTERS[adapter_name]
        version = backend.config.get("version", "unknown")
        tested_date = backend.config.get("tested_date")

        adapter = adapter_class(version=version, tested_date=tested_date)

        # Cache
        self._adapter_instances[backend_id] = adapter

        return adapter

    def list_backends(self, db: Session, provider_id: Optional[str] = None) -> List[Backend]:
        """List all backends.

        Args:
            db: Database session
            provider_id: Optional provider filter

        Returns:
            List of backends
        """
        query = db.query(Backend)
        if provider_id:
            query = query.filter(Backend.provider_id == provider_id)
        return query.all()

    def get_backend(self, backend_id: str, db: Session) -> Optional[Backend]:
        """Get backend by ID.

        Args:
            backend_id: Backend ID
            db: Database session

        Returns:
            Backend or None
        """
        return db.query(Backend).filter(Backend.id == backend_id).first()

    def create_backend(self, backend: BackendCreate, db: Session) -> Backend:
        """Create new backend.

        Args:
            backend: Backend data
            db: Database session

        Returns:
            Created backend
        """
        # Validate provider exists
        provider = db.query(Provider).filter(Provider.id == backend.provider_id).first()
        if not provider:
            raise ValueError(f"Provider {backend.provider_id} not found")

        # Validate adapter available
        adapter_name = backend.config.get("adapter") if backend.config else None
        if adapter_name and adapter_name not in self.ADAPTERS:
            raise ValueError(f"Adapter {adapter_name} not available")

        # Create backend
        db_backend = Backend(
            id=backend.id,
            provider_id=backend.provider_id,
            backend_type=backend.backend_type,
            name=backend.name,
            description=backend.description,
            supports_streaming=backend.supports_streaming,
            supports_tools=backend.supports_tools,
            supports_vision=backend.supports_vision,
            config=backend.config,
        )

        db.add(db_backend)
        db.commit()
        db.refresh(db_backend)

        return db_backend

    def update_backend(
        self,
        backend_id: str,
        update: BackendUpdate,
        db: Session
    ) -> Optional[Backend]:
        """Update backend.

        Args:
            backend_id: Backend ID
            update: Update data
            db: Database session

        Returns:
            Updated backend or None
        """
        backend = db.query(Backend).filter(Backend.id == backend_id).first()
        if not backend:
            return None

        # Apply updates
        if update.name is not None:
            backend.name = update.name
        if update.description is not None:
            backend.description = update.description
        if update.supports_streaming is not None:
            backend.supports_streaming = update.supports_streaming
        if update.supports_tools is not None:
            backend.supports_tools = update.supports_tools
        if update.supports_vision is not None:
            backend.supports_vision = update.supports_vision
        if update.config is not None:
            backend.config = update.config

        db.commit()
        db.refresh(backend)

        # Invalidate cache
        if backend_id in self._adapter_instances:
            del self._adapter_instances[backend_id]

        return backend

    def delete_backend(self, backend_id: str, db: Session) -> bool:
        """Delete backend.

        Args:
            backend_id: Backend ID
            db: Database session

        Returns:
            True if deleted
        """
        backend = db.query(Backend).filter(Backend.id == backend_id).first()
        if not backend:
            return False

        db.delete(backend)
        db.commit()

        # Invalidate cache
        if backend_id in self._adapter_instances:
            del self._adapter_instances[backend_id]

        return True

    async def get_capabilities(
        self,
        backend_id: str,
        db: Session
    ) -> AdapterCapabilities:
        """Get backend capabilities.

        Args:
            backend_id: Backend ID
            db: Database session

        Returns:
            Capabilities metadata
        """
        adapter = self.get_adapter(backend_id, db)
        return await adapter.capabilities()

    async def validate_backend(
        self,
        backend_id: str,
        db: Session
    ) -> Dict[str, bool]:
        """Validate backend authentication.

        Args:
            backend_id: Backend ID
            db: Database session

        Returns:
            Dictionary with validation results per backend type
        """
        backend = self.get_backend(backend_id, db)
        if not backend:
            raise ValueError(f"Backend {backend_id} not found")

        adapter = self.get_adapter(backend_id, db)

        # Try to validate for backend type
        results = {}

        backend_type = BackendType(backend.backend_type.value)

        try:
            is_valid = await adapter.validate_auth(backend_type)
            results[backend_type.value] = is_valid
        except Exception as e:
            results[backend_type.value] = False
            results["error"] = str(e)

        return results


# Global service instance
backend_service = BackendService()
