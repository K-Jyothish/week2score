import io
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402
from app.config import TestConfig  # noqa: E402
from app.extensions import db  # noqa: E402


@pytest.fixture()
def app():
    app = create_app(TestConfig)
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


class ApiClient:
    """Test client that behaves like the browser: loads a page to get the CSRF token."""

    def __init__(self, flask_client):
        self.c = flask_client
        html = self.c.get("/upload").get_data(as_text=True)
        self.token = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)

    def _h(self):
        return {"X-CSRF-Token": self.token}

    def get(self, url):
        return self.c.get(url)

    def post(self, url, json=None):
        return self.c.post(url, json=json if json is not None else {}, headers=self._h())

    def put(self, url, json=None):
        return self.c.put(url, json=json if json is not None else {}, headers=self._h())

    def patch(self, url, json=None):
        return self.c.patch(url, json=json or {}, headers=self._h())

    def delete(self, url):
        return self.c.delete(url, headers=self._h())

    def upload(self, files):
        """files: [(name, bytes)]"""
        data = {"files": [(io.BytesIO(b), n) for n, b in files]}
        return self.c.post("/api/uploads", data=data, headers=self._h(), content_type="multipart/form-data")


@pytest.fixture()
def client(app):
    return ApiClient(app.test_client())


@pytest.fixture()
def other_client(app):
    """A second, unrelated visitor."""
    return ApiClient(app.test_client())
