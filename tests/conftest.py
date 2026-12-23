import os
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# The server modules read configuration at import time: use an isolated database.
_TMP = tempfile.mkdtemp(prefix="kvs-tests-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_TMP, "test.db").replace("\\", "/")
os.environ["SUPERADMIN_PASSWORD"] = "Sup3rAdmin!pw"
os.environ["JWT_SECRET_KEY"] = "test-secret-key"


@pytest.fixture(scope="session")
def app_module():
    import main
    from database import SessionLocal
    from institutions import seed_regions
    main.init_db()
    db = SessionLocal()
    try:
        seed_regions(db)
    finally:
        db.close()
    return main


@pytest.fixture()
def client(app_module):
    from fastapi.testclient import TestClient
    import auth
    auth.login_email_limiter._events.clear()
    auth.login_ip_limiter._events.clear()
    for limiter in (auth.register_limiter, auth.reset_email_limiter, auth.reset_ip_limiter, auth.password_limiter):
        limiter._events.clear()
    app_module._superuser_limiter._events.clear()
    with TestClient(app_module.app, base_url="http://testserver") as c:
        yield c
