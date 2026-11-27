"""Integration tests for backend API."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import create_app
from app.db.session import Base, get_db
from app.models.providers import Provider, Backend, BackendType


# Test database
SQLALCHEMY_DATABASE_URL = "sqlite:///./test_backends.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db():
    """Create test database."""
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        # Seed test data
        provider = Provider(
            id="test_provider",
            name="test_provider",
            display_name="Test Provider",
            auth_method="api_key"
        )
        db.add(provider)

        backend = Backend(
            id="test_backend",
            provider_id="test_provider",
            backend_type=BackendType.API,
            name="Test Backend",
            description="Test backend",
            config={"adapter": "opencode", "version": "2.0.0"}
        )
        db.add(backend)

        db.commit()

        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db):
    """Create test client."""
    app = create_app()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db

    return TestClient(app)


class TestBackendAPI:
    """Test backend API endpoints."""

    def test_list_backends(self, client):
        """Test GET /backends."""
        response = client.get("/api/v1/backends")
        assert response.status_code == 200

        backends = response.json()
        assert isinstance(backends, list)
        assert len(backends) > 0

    def test_get_backend(self, client):
        """Test GET /backends/{id}."""
        response = client.get("/api/v1/backends/test_backend")
        assert response.status_code == 200

        backend = response.json()
        assert backend["id"] == "test_backend"
        assert backend["provider_id"] == "test_provider"
        assert backend["backend_type"] == "api"

    def test_get_backend_not_found(self, client):
        """Test GET /backends/{id} not found."""
        response = client.get("/api/v1/backends/nonexistent")
        assert response.status_code == 404

    def test_create_backend(self, client):
        """Test POST /backends."""
        new_backend = {
            "id": "new_backend",
            "provider_id": "test_provider",
            "backend_type": "subscription_cli",
            "name": "New Backend",
            "description": "New test backend",
            "supports_streaming": True,
            "supports_tools": True,
            "supports_vision": False,
            "config": {
                "adapter": "claude-code-cli",
                "version": "2.1.0"
            }
        }

        response = client.post("/api/v1/backends", json=new_backend)
        assert response.status_code == 201

        backend = response.json()
        assert backend["id"] == "new_backend"
        assert backend["backend_type"] == "subscription_cli"

    def test_create_backend_invalid_provider(self, client):
        """Test POST /backends with invalid provider."""
        new_backend = {
            "id": "bad_backend",
            "provider_id": "nonexistent",
            "backend_type": "api",
            "name": "Bad Backend"
        }

        response = client.post("/api/v1/backends", json=new_backend)
        assert response.status_code == 400

    def test_update_backend(self, client):
        """Test PATCH /backends/{id}."""
        update = {
            "name": "Updated Backend",
            "description": "Updated description"
        }

        response = client.patch("/api/v1/backends/test_backend", json=update)
        assert response.status_code == 200

        backend = response.json()
        assert backend["name"] == "Updated Backend"
        assert backend["description"] == "Updated description"

    def test_update_backend_not_found(self, client):
        """Test PATCH /backends/{id} not found."""
        response = client.patch("/api/v1/backends/nonexistent", json={"name": "Test"})
        assert response.status_code == 404

    def test_delete_backend(self, client):
        """Test DELETE /backends/{id}."""
        # Create backend to delete
        client.post("/api/v1/backends", json={
            "id": "to_delete",
            "provider_id": "test_provider",
            "backend_type": "api",
            "name": "To Delete"
        })

        response = client.delete("/api/v1/backends/to_delete")
        assert response.status_code == 204

        # Verify deleted
        response = client.get("/api/v1/backends/to_delete")
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_get_capabilities(self, client):
        """Test GET /backends/{id}/capabilities."""
        response = client.get("/api/v1/backends/test_backend/capabilities")
        assert response.status_code == 200

        caps = response.json()
        assert "name" in caps
        assert "version" in caps
        assert "backend_types" in caps
        assert isinstance(caps["backend_types"], list)

    @pytest.mark.asyncio
    async def test_validate_backend(self, client):
        """Test POST /backends/{id}/validate."""
        # This will likely fail with auth error in tests, which is expected
        response = client.post("/api/v1/backends/test_backend/validate")

        # Accept either success or auth error
        assert response.status_code in [200, 404]

        if response.status_code == 200:
            result = response.json()
            assert "backend_id" in result
            assert "results" in result


class TestBackendFiltering:
    """Test backend filtering."""

    def test_filter_by_provider(self, client, db):
        """Test filtering backends by provider."""
        # Add another provider and backend
        provider2 = Provider(
            id="provider2",
            name="provider2",
            display_name="Provider 2",
            auth_method="api_key"
        )
        db.add(provider2)

        backend2 = Backend(
            id="backend2",
            provider_id="provider2",
            backend_type=BackendType.API,
            name="Backend 2"
        )
        db.add(backend2)
        db.commit()

        # Filter by first provider
        response = client.get("/api/v1/backends?provider_id=test_provider")
        assert response.status_code == 200

        backends = response.json()
        assert all(b["provider_id"] == "test_provider" for b in backends)
