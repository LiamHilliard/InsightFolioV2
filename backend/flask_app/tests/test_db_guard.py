import os
import subprocess
import sys
from pathlib import Path

import pytest

from flask_app.tests.db_guard import refusal_reason

BACKEND = Path(__file__).resolve().parents[2]
# .invalid never resolves, so these cannot reach a server even by mistake.
FAKE_PRODUCTION = "mysql+pymysql://admin:secret@db.prod.example.invalid/insightfolio"


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "not a url",
        FAKE_PRODUCTION,
        "mysql+pymysql://u:p@db.prod.example.invalid/insightfolio_test",
        "mysql+pymysql://u:p@localhost/insightfolio",
        "mysql+pymysql://u:p@localhost/insightfolio_test?host=db.prod.example.invalid",
        "postgresql://u:p@localhost,db.prod.example.invalid/insightfolio_test",
        "sqlite:///app.db",
        "sqlite:////tmp/latest.db",
        "sqlite:////tmp/contest.db",
    ],
)
def test_unsafe_urls_are_refused(url):
    assert refusal_reason(url)


@pytest.mark.parametrize(
    "url",
    [
        "sqlite://",
        "sqlite:////tmp/insightfolio_test.db",
        "mysql+pymysql://u:p@127.0.0.1:3306/insightfolio_test",
    ],
)
def test_test_urls_are_accepted(url):
    assert refusal_reason(url) is None


@pytest.mark.parametrize("target", [[], ["flask_app/tests"], ["test_portfolio_history.py"]])
@pytest.mark.parametrize("test_url", [None, FAKE_PRODUCTION])
def test_pytest_stops_with_production_settings(target, test_url):
    env = {k: v for k, v in os.environ.items() if k != "TEST_DATABASE_URL"}
    env["SQLALCHEMY_DATABASE_URI"] = FAKE_PRODUCTION
    if test_url:
        env["TEST_DATABASE_URL"] = test_url

    run = subprocess.run(
        [sys.executable, "-m", "pytest", *target],
        cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120,
    )

    output = run.stdout + run.stderr
    assert run.returncode != 0
    assert "REFUSING TO RUN TESTS" in output
    assert "passed" not in output
    assert "secret" not in output
