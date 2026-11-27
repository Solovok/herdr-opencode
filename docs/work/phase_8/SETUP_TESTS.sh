#!/bin/bash
# Setup script for Phase 8 tests

echo "Setting up test database for Phase 8..."

# Create test database as postgres superuser
sudo -u postgres psql << EOF
CREATE DATABASE herdr_test;
GRANT ALL PRIVILEGES ON DATABASE herdr_test TO herdr;
EOF

if [ $? -eq 0 ]; then
    echo "✅ Test database 'herdr_test' created successfully"
    echo ""
    echo "Now you can run tests:"
    echo "  cd src/orchestrator"
    echo "  source venv/bin/activate"
    echo "  pytest tests/test_usage_service.py -v"
else
    echo "❌ Failed to create test database"
    echo ""
    echo "Try manually:"
    echo "  sudo -u postgres psql"
    echo "  CREATE DATABASE herdr_test;"
    echo "  GRANT ALL PRIVILEGES ON DATABASE herdr_test TO herdr;"
    echo "  \\q"
fi
