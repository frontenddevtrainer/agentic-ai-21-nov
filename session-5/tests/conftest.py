import os
import tempfile

import pytest

# A throw-away data directory, rebuilt before every test, and a known signing secret.
os.environ["MCP_DATA_DIR"] = tempfile.mkdtemp(prefix="mcp-demos-test-")
os.environ["MCP_JWT_SECRET"] = "test-secret-test-secret-test-secret-123"


@pytest.fixture(autouse=True)
def fresh_data():
    from common import db

    from demo3_receptionist import data

    db.build_sales()
    data.build_office()
    (db.data_dir() / "audit.db").unlink(missing_ok=True)
    yield
