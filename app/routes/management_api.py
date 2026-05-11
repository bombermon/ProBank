from flask import Blueprint, jsonify

from ..extensions import csrf
from ..models import ChangeRequest, Project, ProjectApproval, ProjectClosure
from ..models import Initiative
from ..utils import (
    serialize_change_request,
    serialize_closure,
    serialize_initiative,
    serialize_project,
)

bp = Blueprint("management_api", __name__, url_prefix="/api/v1")
csrf.exempt(bp)


@bp.route("/initiatives", methods=["GET"])
def initiatives():
    rows = Initiative.query.order_by(Initiative.updated_at.desc()).all()
    return jsonify([serialize_initiative(item) for item in rows])


@bp.route("/initiatives/<int:initiative_id>", methods=["GET"])
def initiative_detail(initiative_id):
    item = Initiative.query.get_or_404(initiative_id)
    payload = serialize_initiative(item)
    payload["projects"] = [serialize_project(project) for project in item.projects]
    return jsonify(payload)


@bp.route("/projects", methods=["GET"])
def projects():
    rows = Project.query.order_by(Project.updated_at.desc()).all()
    return jsonify([serialize_project(item) for item in rows])


@bp.route("/projects/<int:project_id>", methods=["GET"])
def project_detail(project_id):
    project = Project.query.get_or_404(project_id)
    payload = serialize_project(project)
    payload["approvals"] = [
        {
            "approval_type": approval.approval_type,
            "status": approval.status,
            "reviewer_name": approval.reviewer_name,
            "comment": approval.comment,
            "reviewed_at": approval.reviewed_at.isoformat()
            if approval.reviewed_at
            else None,
        }
        for approval in project.approvals
    ]
    payload["versions"] = [
        {
            "version_number": version.version_number,
            "version_type": version.version_type,
            "budget_amount": float(version.budget_amount or 0),
            "start_date": version.start_date.isoformat() if version.start_date else None,
            "end_date": version.end_date.isoformat() if version.end_date else None,
            "created_at": version.created_at.isoformat() if version.created_at else None,
        }
        for version in sorted(project.versions, key=lambda item: item.version_number)
    ]
    return jsonify(payload)


@bp.route("/projects/<int:project_id>/approvals", methods=["GET"])
def project_approvals(project_id):
    rows = ProjectApproval.query.filter_by(project_id=project_id).all()
    return jsonify(
        [
            {
                "id": row.id,
                "project_id": row.project_id,
                "approval_type": row.approval_type,
                "status": row.status,
                "reviewer_name": row.reviewer_name,
                "comment": row.comment,
            }
            for row in rows
        ]
    )


@bp.route("/changes", methods=["GET"])
def changes():
    rows = ChangeRequest.query.order_by(ChangeRequest.updated_at.desc()).all()
    return jsonify([serialize_change_request(item) for item in rows])


@bp.route("/changes/<int:change_id>", methods=["GET"])
def change_detail(change_id):
    item = ChangeRequest.query.get_or_404(change_id)
    payload = serialize_change_request(item)
    payload["description"] = item.description or ""
    payload["new_effect"] = item.new_effect or ""
    payload["new_risk_summary"] = item.new_risk_summary or ""
    payload["new_scope_summary"] = item.new_scope_summary or ""
    return jsonify(payload)


@bp.route("/closures", methods=["GET"])
def closures():
    rows = ProjectClosure.query.order_by(ProjectClosure.updated_at.desc()).all()
    return jsonify([serialize_closure(item) for item in rows])


@bp.route("/closures/<int:closure_id>", methods=["GET"])
def closure_detail(closure_id):
    item = ProjectClosure.query.get_or_404(closure_id)
    payload = serialize_closure(item)
    payload["result_summary"] = item.result_summary or ""
    payload["lessons_learned"] = item.lessons_learned or ""
    return jsonify(payload)
