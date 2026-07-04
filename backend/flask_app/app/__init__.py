from datetime import timedelta

from flask import Flask
from .extensions import db, bcrypt, jwt
from flask_cors import CORS
from dotenv import load_dotenv
import os
from pathlib import Path


def create_app(register_routes: bool = True) -> Flask:
    load_dotenv(dotenv_path=Path(__file__).resolve().parents[1] / ".env")

    app = Flask(__name__)

    default_db_path = str(Path(__file__).resolve().parents[1] / "app.db")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "SQLALCHEMY_DATABASE_URI", f"sqlite:///{default_db_path}"
    )
    app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", "dev-secret-change-in-production")
    app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(minutes=15)
    app.config["JWT_REFRESH_TOKEN_EXPIRES"] = timedelta(days=30)

    CORS(app)
    db.init_app(app)
    bcrypt.init_app(app)
    jwt.init_app(app)

    with app.app_context():
        from . import models  # noqa: F401
        db.create_all()

    if register_routes:
        from .routes import routes_bp
        app.register_blueprint(routes_bp)

    from .routes import cron_bp
    app.register_blueprint(cron_bp)

    return app
