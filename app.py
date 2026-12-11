from pathlib import Path
from flask import Flask, render_template
from config import Config
from database.db import close_db, get_db, init_db
from database.seed import seed_database
from routes.admin_routes import admin_bp
from routes.api_routes import api_bp
from routes.auth_routes import auth_bp
from routes.public_routes import public_bp
from routes.user_routes import user_bp
from services.auth_service import load_logged_in_user


def format_inr(amount) -> str:
    """Format a numeric rupee amount in Indian numbering style (e.g., ₹1,23,45,678.00)."""
    if amount is None:
        return "Not Available"
    try:
        val = float(amount)
    except (TypeError, ValueError):
        return "Not Available"
    sign = "-" if val < 0 else ""
    val = abs(val)
    whole, dec = f"{val:.2f}".split(".")
    if len(whole) > 3:
        last3 = whole[-3:]
        rest = whole[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        formatted = ",".join(reversed(groups)) + "," + last3
    else:
        formatted = whole
    return f"{sign}₹{formatted}.{dec}"


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    Path(app.config["PRIVATE_UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    app.teardown_appcontext(close_db)
    app.before_request(load_logged_in_user)
    app.jinja_env.filters["inr"] = format_inr

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(user_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/404.html"), 404

    with app.app_context():
        init_db()
        db = get_db()
        seed_database(db)

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
