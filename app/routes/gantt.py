from flask import Blueprint, render_template

from ..models import Project

bp = Blueprint("gantt", __name__)


@bp.route("/gantt")
def index():
    projects = Project.query.order_by(Project.name).all()
    return render_template("gantt/index.html", projects=projects)
