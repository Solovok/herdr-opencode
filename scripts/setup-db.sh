#!/bin/bash
# Setup PostgreSQL database for orchestrator

set -euo pipefail

DB_NAME="herdr_orchestrator"
DB_USER="herdr"
DB_PASSWORD="herdr_password"

echo "Setting up PostgreSQL database: $DB_NAME"

# Check if PostgreSQL is running
if ! pg_isready -q; then
    echo "Error: PostgreSQL is not running"
    exit 1
fi

# Create user if not exists
sudo -u postgres psql -tc "SELECT 1 FROM pg_user WHERE usename = '$DB_USER'" | grep -q 1 || \
    sudo -u postgres psql -c "CREATE USER $DB_USER WITH PASSWORD '$DB_PASSWORD';"

# Create database if not exists
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname = '$DB_NAME'" | grep -q 1 || \
    sudo -u postgres psql -c "CREATE DATABASE $DB_NAME OWNER $DB_USER;"

echo "Database setup complete"
echo ""
echo "Connection string:"
echo "postgresql://$DB_USER:$DB_PASSWORD@localhost:5432/$DB_NAME"
echo ""
echo "Next steps:"
echo "1. cd src/orchestrator && cp .env.example .env"
echo "2. Edit .env and set:"
echo "   DATABASE_URL=postgresql://$DB_USER:$DB_PASSWORD@localhost:5432/$DB_NAME"
echo "   SECRET_KEY=\$(openssl rand -hex 32)"
echo "3. Run: ../../scripts/start-orchestrator.sh"
echo ""
echo "Generate SECRET_KEY:"
echo "openssl rand -hex 32"
