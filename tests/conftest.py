import pytest

from backend.main import app
from backend.whatsapp.webhook import get_message_router
from tests.helpers import Stack


@pytest.fixture(autouse=True)
def isolated_router():
    """Every test gets its own FakeAdapter and in-memory database, so no test
    can ever touch the real WhatsApp adapter or the real database."""
    stack = Stack()
    app.dependency_overrides[get_message_router] = lambda: stack.router
    yield stack
    app.dependency_overrides.clear()
