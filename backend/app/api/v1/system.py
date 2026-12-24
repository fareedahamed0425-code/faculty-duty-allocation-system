import json
from typing import Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Body
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.deps import require_admin
from app.core.security import get_password_hash
from app.models.entities import (
    Role, User, Department, Subject, ClassSection, Faculty,
    TimetableVersion, TimetableEntry, Absence, SubstitutionRequirement,
    SubstitutionDuty, AcademicHoliday, ExamDuty, SystemRule, AuditLog, Notification
)

router = APIRouter()


class DatabaseResetRequest(BaseModel):
    mode: str = "all"  # "all", "timetables", "duties", "faculty"
    confirm_text: str = ""


@router.get("/database-stats")
def get_database_stats(
    db: Session = Depends(get_db),
    admin_user = Depends(require_admin)
) -> Dict[str, Any]:
    """
    Returns live, real-time record counts across all tables in the database.
    """
    return {
        "faculty_count": db.query(Faculty).count(),
        "users_count": db.query(User).count(),
        "timetable_versions_count": db.query(TimetableVersion).count(),
        "timetable_entries_count": db.query(TimetableEntry).count(),
        "class_sections_count": db.query(ClassSection).count(),
        "subjects_count": db.query(Subject).count(),
        "departments_count": db.query(Department).count(),
        "substitution_duties_count": db.query(SubstitutionDuty).count(),
        "absences_count": db.query(Absence).count(),
        "exam_duties_count": db.query(ExamDuty).count(),
        "audit_logs_count": db.query(AuditLog).count(),
        "notifications_count": db.query(Notification).count()
    }


@router.post("/reset-database")
def reset_database(
    payload: DatabaseResetRequest,
    db: Session = Depends(get_db),
    admin_user = Depends(require_admin)
) -> Dict[str, Any]:
    """
    Real-time database wipe and reset.
    Clears specified tables and re-initializes clean foundation state.
    """
    mode = payload.mode.lower()
    actor_name = admin_user.full_name or "System Administrator"

    stats_before = {
        "faculty": db.query(Faculty).count(),
        "users": db.query(User).count(),
        "timetable_entries": db.query(TimetableEntry).count(),
        "timetable_versions": db.query(TimetableVersion).count(),
        "class_sections": db.query(ClassSection).count(),
        "subjects": db.query(Subject).count(),
        "duties": db.query(SubstitutionDuty).count(),
        "absences": db.query(Absence).count(),
        "exam_duties": db.query(ExamDuty).count(),
    }

    try:
        if mode == "timetables":
            # Wipe timetables only
            db.query(TimetableEntry).delete()
            db.query(TimetableVersion).delete()
            db.commit()
            return {
                "success": True,
                "mode": "timetables",
                "message": f"Successfully wiped all timetable versions and entries in real time.",
                "deleted_counts": {
                    "timetable_entries": stats_before["timetable_entries"],
                    "timetable_versions": stats_before["timetable_versions"]
                }
            }

        elif mode == "duties":
            # Wipe duties, leaves and absences only
            db.query(SubstitutionDuty).delete()
            db.query(SubstitutionRequirement).delete()
            db.query(Absence).delete()
            db.query(ExamDuty).delete()
            db.commit()
            return {
                "success": True,
                "mode": "duties",
                "message": f"Successfully wiped all substitution duties, leaves, and exam duties in real time.",
                "deleted_counts": {
                    "duties": stats_before["duties"],
                    "absences": stats_before["absences"],
                    "exam_duties": stats_before["exam_duties"]
                }
            }

        elif mode == "faculty":
            # Wipe faculty and their linked schedule records
            db.query(SubstitutionDuty).delete()
            db.query(SubstitutionRequirement).delete()
            db.query(Absence).delete()
            db.query(ExamDuty).delete()
            db.query(TimetableEntry).delete()
            db.query(Faculty).delete()
            # Delete non-admin users
            admin_role = db.query(Role).filter(Role.name == "ADMIN").first()
            if admin_role:
                db.query(User).filter(User.role_id != admin_role.id).delete()
            db.commit()
            return {
                "success": True,
                "mode": "faculty",
                "message": f"Successfully wiped all faculty profiles and associated schedule data in real time.",
                "deleted_counts": {
                    "faculty": stats_before["faculty"],
                    "timetable_entries": stats_before["timetable_entries"]
                }
            }

        else:
            # Full Nuclear Reset (Clean Slate Foundation)
            # 1. Delete in reverse dependency order
            db.query(Notification).delete()
            db.query(AuditLog).delete()
            db.query(SubstitutionDuty).delete()
            db.query(SubstitutionRequirement).delete()
            db.query(Absence).delete()
            db.query(ExamDuty).delete()
            db.query(TimetableEntry).delete()
            db.query(TimetableVersion).delete()
            db.query(AcademicHoliday).delete()
            db.query(Faculty).delete()
            db.query(User).delete()
            db.query(ClassSection).delete()
            db.query(Subject).delete()
            db.query(Department).delete()
            db.query(SystemRule).delete()
            db.query(Role).delete()
            db.commit()

            # 2. Re-seed clean foundation (Roles, Admin, Dept, System Rules)
            # A. Base Roles
            roles_meta = [
                {"name": "ADMIN", "description": "System Administrator with full access", "is_default_exempt": True, "is_default_eligible": False, "permissions": ["all"]},
                {"name": "FACULTY", "description": "Standard Teaching Faculty (Substitution Eligible)", "is_default_exempt": False, "is_default_eligible": True, "permissions": ["view_my_schedule", "view_my_duties", "request_leaves"]},
                {"name": "DEAN", "description": "Dean of Academic Affairs (Academic governance & reports, Exempt)", "is_default_exempt": True, "is_default_eligible": False, "permissions": ["view_dashboard", "view_reports", "view_timetables", "view_compliance"]},
                {"name": "PC", "description": "Program Coordinator (Curriculum & Class Monitoring, Exempt)", "is_default_exempt": True, "is_default_eligible": False, "permissions": ["view_dashboard", "view_classes", "view_timetables"]},
                {"name": "INTERNAL_MEMBERS", "description": "Internal Members (Institutional Committee & Department Core, Exempt)", "is_default_exempt": True, "is_default_eligible": False, "permissions": ["view_dashboard", "view_reports"]},
                {"name": "ADDITIONAL_MEMBERS", "description": "Additional Members (Adjunct / Extended Academic Staff, Eligible)", "is_default_exempt": False, "is_default_eligible": True, "permissions": ["view_my_schedule", "view_my_duties", "request_leaves"]}
            ]

            roles_map = {}
            for r_dict in roles_meta:
                role = Role(**r_dict)
                db.add(role)
                db.flush()
                roles_map[role.name] = role

            # B. System Rules
            rules_data = [
                {"rule_key": "rule_1_slot_conflict", "rule_name": "Slot Conflict Disqualification", "rule_value": "true", "data_type": "boolean", "description": "Faculty with scheduled classes or existing duties in target slot are disqualified", "is_active": True},
                {"rule_key": "rule_2_daily_limit", "rule_name": "Daily Regular Load Limit", "rule_value": "2", "data_type": "integer", "description": "Faculty having maximum permissible regular classes on target day cannot take duties", "is_active": True},
                {"rule_key": "rule_3_weekly_cap", "rule_name": "Weekly Substitution Quota Cap", "rule_value": "4", "data_type": "integer", "description": "Maximum weekly substitutions permitted per faculty member", "is_active": True},
                {"rule_key": "rule_4_exemption", "rule_name": "Institutional Exemption Filter", "rule_value": json.dumps(["ADMIN", "DEAN", "PC", "INTERNAL_MEMBERS"]), "data_type": "json", "description": "Exempt leadership and administrative positions from substitutions", "is_active": True},
                {"rule_key": "rule_5_affinity", "rule_name": "Department & Domain Affinity Weight", "rule_value": "50", "data_type": "integer", "description": "Priority score bonus for same department and subject expertise", "is_active": True},
                {"rule_key": "rule_6_daily_spacing", "rule_name": "Daily Workload Spacing Score", "rule_value": "20", "data_type": "integer", "description": "Priority score bonus for faculty with 0 duties on target day", "is_active": True},
                {"rule_key": "rule_7_history_spread", "rule_name": "Historical Duty Equity Distribution", "rule_value": "30", "data_type": "integer", "description": "Higher priority for faculty who have performed fewer total duties", "is_active": True},
                {"rule_key": "rule_8_notice_lead_time", "rule_name": "Short Notice Duty Premium", "rule_value": "15", "data_type": "integer", "description": "Bonus priority weight for emergency duties requested < 24 hours in advance", "is_active": True},
                {"rule_key": "rule_9_leave_penalty", "rule_name": "Post-Leave Allocation Protection", "rule_value": "10", "data_type": "integer", "description": "Avoid assigning back-to-back duties immediately after a faculty returns from leave", "is_active": True},
                {"rule_key": "rule_10_manual_override", "rule_name": "Leadership Administrative Override", "rule_value": "true", "data_type": "boolean", "description": "Allows Dean/HOD to manually assign or reassign any duty with recorded justification", "is_active": True}
            ]

            for r_item in rules_data:
                rule_obj = SystemRule(**r_item)
                db.add(rule_obj)

            # C. Base Course Departments
            base_depts = [
                {"name": "Computer Science & Engineering", "code": "CSE", "description": "School of Technology - Department of CSE"},
                {"name": "Artificial Intelligence & Data Science", "code": "AIDS", "description": "School of Technology - Department of AI & Data Science"},
                {"name": "Artificial Intelligence & Machine Learning", "code": "AIML", "description": "School of Technology - Department of AI & Machine Learning"},
                {"name": "Cyber Security", "code": "CS", "description": "School of Technology - Department of Cyber Security"},
                {"name": "Cloud Computing", "code": "CC", "description": "School of Technology - Department of Cloud Computing & DevOps"},
                {"name": "Artificial Intelligence in Health Care", "code": "AIHC", "description": "School of Technology - Department of AI & Healthcare (AIHC/HC)"},
            ]
            for bd in base_depts:
                db_dept = Department(**bd)
                db.add(db_dept)
            db.flush()
            dept = db.query(Department).filter(Department.code == "CSE").first()

            # D. Primary Admin User
            from app.core.config import settings
            admin_user_obj = User(
                email=settings.SUPER_ADMIN_EMAIL,
                full_name=settings.SUPER_ADMIN_NAME,
                hashed_password=get_password_hash(settings.SUPER_ADMIN_PASSWORD),
                is_active=True,
                role_id=roles_map["ADMIN"].id
            )
            db.add(admin_user_obj)
            db.flush()

            # Audit Log
            audit = AuditLog(
                event_type="DATABASE_FULL_WIPE_RESET",
                actor_name=actor_name,
                target_type="SYSTEM",
                target_id=admin_user_obj.id,
                details={
                    "mode": "full_clean_slate",
                    "records_before": stats_before
                }
            )
            db.add(audit)
            db.commit()

            return {
                "success": True,
                "mode": "all",
                "message": "Entire database has been wiped clean in real time. Clean system foundation (Roles, Department, System Rules, Primary Admin) restored.",
                "deleted_counts": stats_before
            }

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Database wipe failed: {str(e)}")
