"""Pytest configuration for integration tests."""

import sys
from pathlib import Path

# Add src/ to Python path so imports work
repo_root = Path(__file__).parent.parent  # tests/ -> root
src_path = repo_root / "src"
orchestrator_path = repo_root / "src" / "orchestrator"

sys.path.insert(0, str(src_path))
sys.path.insert(0, str(orchestrator_path))
