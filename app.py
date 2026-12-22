"""FITTAU ping-pong studio - application entry point."""
import os

from flask import Flask, redirect, render_template, url_for

import config
import db
import helpers
from routes.auth import bp as auth_bp
from routes.manager import bp as manager_bp
from routes.reports import bp as reports_bp
from routes.trainee import bp as trainee_bp


def create_app():
    app = Flask(__name__)
    app.secret_key = config.SECRET_KEY
    app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)

    app.teardown_appcontext(db.close_db)
    app.before_request(helpers.check_csrf)
    app.jinja_env.globals.update(csrf_token=helpers.csrf_token, current_user=helpers.current_user,
                                 DAY_NAMES=helpers.DAY_NAMES)
    app.jinja_env.filters["d"] = lambda v: v.strftime("%d/%m/%Y") if v else "—"
    app.jinja_env.filters["hm"] = lambda v: v.strftime("%H:%M") if v else "—"
    app.jinja_env.filters["money"] = lambda v: f"₪{v or 0:,.0f}"

    for blueprint in (auth_bp, trainee_bp, manager_bp, reports_bp):
        app.register_blueprint(blueprint)

    @app.route("/")
    def index():
        user = helpers.current_user()
        if not user:
            return redirect(url_for("auth.login"))
        target = "manager.schedule" if user["user_type"] == "manager" else "trainee.home"
        return redirect(url_for(target))

    for code, text in ((400, "הבקשה לא תקינה. רעננו את הדף ונסו שוב."),
                       (403, "אין לך הרשאה לדף הזה."), (404, "הדף לא נמצא.")):
        app.register_error_handler(
            code, lambda _e, code=code, text=text: (render_template("error.html", code=code, text=text), code))
    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG") == "1", port=int(os.getenv("PORT", "5000")))
