from flask import Blueprint

from ..auth import role_required
from ..database import get_db
from ..responses import respond

bp = Blueprint("analytics", __name__)


@bp.get("/api/admin/metrics")
@role_required("administrator", "system_administrator")
def metrics():
    return respond("OK", get_db().rpc("get_admin_platform_metrics", {}))


def register(app):
    app.register_blueprint(bp)
