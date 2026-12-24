"""Stop the test suite unless it is pointed at a throwaway test database.

The tests create and drop every table, so this fails closed: no
``TEST_DATABASE_URL``, or one that does not look like a test database, ends the
run before anything connects.
"""
import os
import re

import pytest
from sqlalchemy.engine import make_url

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# "test" as its own word, so "latest.db" and "contest.db" are refused.
TEST_WORD = re.compile(r"(^|[_.-])test([_.-]|$)")


def refusal_reason(url):
    """Return why ``url`` is not safe to wipe, or None if it is. Never connects."""
    if not url:
        return "TEST_DATABASE_URL is not set."
    try:
        parsed = make_url(url)
    except Exception:
        return "TEST_DATABASE_URL is not a database URL."
    # Query options can point the driver at another host or database.
    if parsed.query:
        return "TEST_DATABASE_URL must not have ?options."
    name = parsed.database or ""
    if parsed.get_backend_name() == "sqlite":
        if name in ("", ":memory:") or TEST_WORD.search(os.path.basename(name).lower()):
            return None
        return "The SQLite file name needs 'test' as a separate word, like app_test.db."
    if parsed.host not in LOCAL_HOSTS:
        return "The database server must be on this machine (localhost)."
    if not name.endswith("_test"):
        return "The database name must end in '_test'."
    return None


def require_test_database():
    """Point the app at the test database, or end the whole pytest run."""
    url = os.environ.get("TEST_DATABASE_URL")
    reason = refusal_reason(url)
    if reason:
        # The URL is not printed: it can hold a password.
        pytest.exit(
            f"REFUSING TO RUN TESTS: {reason} The tests drop every table. "
            "Example: TEST_DATABASE_URL=sqlite:////tmp/insightfolio_test.db",
            returncode=2,
        )
    # Set before create_app(): load_dotenv() keeps values that already exist,
    # so nothing in .env can override these.
    os.environ["SQLALCHEMY_DATABASE_URI"] = url
    os.environ["DATABASE_URL"] = url
    os.environ["MONGODB_URL"] = ""
    return url
