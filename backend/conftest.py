"""Guard every pytest run under backend/ before any test file is imported."""
from flask_app.tests.db_guard import require_test_database

require_test_database()
