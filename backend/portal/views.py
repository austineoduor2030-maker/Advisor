"""REST endpoints. Every write re-runs the rules server-side; the UI checks are only a convenience."""
from collections import Counter
from datetime import timedelta

from django.contrib.auth import authenticate
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status as http
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from . import advisor, planner, rules, services
from .models import (
    AdviserLog, Appointment, AuditLog, CaseRequest, Mark, Registration, Student, Ticket, Unit, User, audit,
)
from .permissions import CanEnterMarks, IsDecider, IsHod, IsHodOrStaff, IsStaff, IsStudent


def bad(message, status=http.HTTP_400_BAD_REQUEST, **extra):
    return Response({"detail": message, **extra}, status=status)


def number(value, label):
    """'' / None -> None (missing). Otherwise a float, or ValueError with a readable message."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number.")


def my_student(request):
    return request.user.student


# ==========================================================================
# Auth
# ==========================================================================
@api_view(["POST"])
@authentication_classes([])  # a stale token in the browser must not block signing in
@permission_classes([AllowAny])
def login(request):
    ident = (request.data.get("username") or "").strip()
    password = request.data.get("password") or ""
    if not ident or not password:
        return bad("Enter your username (or registration number) and password.")
    # Students may sign in with their registration number.
    by_reg = Student.objects.filter(reg_no__iexact=ident).select_related("user").first()
    username = by_reg.user.username if by_reg else ident
    user = authenticate(request, username=username, password=password)
    if user is None or not user.is_active:
        return bad("Wrong username or password.", http.HTTP_401_UNAUTHORIZED)
    Token.objects.filter(user=user).delete()  # one live session per user
    token = Token.objects.create(user=user)
    audit(user, "login", f"{user.username} signed in")
    return Response({"token": token.key, "user": services.user_payload(user)})


@api_view(["POST"])
def logout(request):
    Token.objects.filter(user=request.user).delete()
    return Response(status=http.HTTP_204_NO_CONTENT)


@api_view(["GET"])
def me(request):
    return Response(services.user_payload(request.user))


# ==========================================================================
# Student
# ==========================================================================
@api_view(["GET"])
@permission_classes([IsStudent])
def student_dashboard(request):
    s = my_student(request)
    state = services.student_state(s)
    grad = services.graduation_for(s, state)
    year = services.current_year()
    regs = s.registrations.filter(academic_year=year).select_related("unit")

    attention = services.alerts_for(s, state, grad)

    return Response({
        "name": services.full_name(request.user),
        "reg_no": s.reg_no,
        "program": s.program.name,
        "year": s.year,
        "semester": s.semester,
        "academic_year": year,
        "credits": state["credits"],
        "required_credits": s.program.required_credits,
        "progress_percent": grad["progress_percent"],
        "gpa": state["gpa"],
        "fees_balance": float(s.fees_balance),
        "registered_credits": sum(r.unit.credits for r in regs),
        "attention": attention,
    })


@api_view(["GET"])
@permission_classes([IsStudent])
def student_units(request):
    """Units this student could register for, each with the rules' verdict."""
    s = my_student(request)
    state = services.student_state(s)
    year = services.current_year()
    registered = {r.unit_id: r.id for r in s.registrations.filter(academic_year=year)}
    candidates = s.program.units.filter(year=s.year, semester=s.semester) | s.program.units.filter(
        year__lt=s.year
    ).exclude(code__in=state["passed"])
    out = []
    for u in candidates.distinct().order_by("year", "semester", "code"):
        issues = services.registration_issues(s, u, state)
        waiver = s.requests.filter(kind=CaseRequest.Kind.PREREQ_WAIVER, unit=u).first()
        out.append({
            "id": u.id, "code": u.code, "title": u.title, "credits": u.credits,
            "year": u.year, "semester": u.semester, "is_core": u.is_core, "timeslot": u.timeslot,
            "prerequisites": list(u.prerequisites.values_list("code", flat=True)),
            "registration_id": registered.get(u.id),
            "passed": u.code in state["passed"],
            "eligible": not any(i.blocking for i in issues),
            "issues": [i.as_dict() for i in issues],
            "waiver": {"id": waiver.id, "status": waiver.status} if waiver else None,
        })
    return Response({
        "units": out,
        "profile_issues": [i.as_dict() for i in rules.check_profile(s.next_of_kin_phone)],
        "max_credits": rules.MAX_CREDITS_PER_SEMESTER,
    })


@api_view(["POST"])
@permission_classes([IsStudent])
def student_register(request):
    s = my_student(request)
    unit = Unit.objects.filter(pk=request.data.get("unit_id"), program=s.program).first()
    if not unit:
        return bad("That unit is not in your programme.", http.HTTP_404_NOT_FOUND)
    issues = services.registration_issues(s, unit, include_profile=True)
    blocking = [i for i in issues if i.blocking]
    if blocking:
        audit(request.user, "registration_blocked", f"{s.reg_no} {unit.code}: " + ",".join(i.code for i in blocking))
        return Response(
            {"detail": "Registration blocked until these are fixed.", "issues": [i.as_dict() for i in blocking]},
            status=http.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    reg = Registration.objects.create(student=s, unit=unit, academic_year=services.current_year())
    audit(request.user, "registered", f"{s.reg_no} registered {unit.code}")
    return Response({"id": reg.id, "unit_id": unit.id}, status=http.HTTP_201_CREATED)


@api_view(["DELETE"])
@permission_classes([IsStudent])
def student_unregister(request, pk):
    reg = Registration.objects.filter(pk=pk, student=my_student(request)).select_related("unit").first()
    if not reg:
        return bad("Registration not found.", http.HTTP_404_NOT_FOUND)
    if Mark.objects.filter(student=reg.student, unit=reg.unit, academic_year=reg.academic_year).exists():
        return bad("This unit already has marks and can no longer be dropped.", http.HTTP_409_CONFLICT)
    audit(request.user, "unregistered", f"{reg.student.reg_no} dropped {reg.unit.code}")
    reg.delete()
    return Response(status=http.HTTP_204_NO_CONTENT)


@api_view(["GET"])
@permission_classes([IsStudent])
def student_results(request):
    s = my_student(request)
    rows = []
    for m in s.marks.select_related("unit").order_by("academic_year", "unit__code"):
        row = services.mark_payload(s, m.unit, m)
        row["academic_year"] = m.academic_year
        row["credits"] = m.unit.credits
        # Students see the status and reason, never other people's data.
        del row["student"]
        rows.append(row)
    state = services.student_state(s)
    return Response({"results": rows, "gpa": state["gpa"], "credits": state["credits"]})


@api_view(["GET"])
@permission_classes([IsStudent])
def student_graduation(request):
    return Response(services.graduation_for(my_student(request)))


@api_view(["GET"])
@permission_classes([IsStudent])
def student_fees(request):
    bal = float(my_student(request).fees_balance)
    return Response({
        "balance": bal,
        "cleared": bal <= 0,
        "holds": [] if bal <= 0 else [{"code": "FEES_OUTSTANDING", "message": "Registration and graduation are blocked until the balance is cleared."}],
    })


@api_view(["GET", "PATCH"])
@permission_classes([IsStudent])
def student_profile(request):
    s = my_student(request)
    if request.method == "PATCH":
        phone = (request.data.get("next_of_kin_phone") or "").strip()
        issues = rules.check_profile(phone)
        if issues:
            return bad(issues[0].message, issues=[i.as_dict() for i in issues])
        s.next_of_kin_phone = phone
        s.save(update_fields=["next_of_kin_phone"])
        audit(request.user, "profile_updated", f"{s.reg_no} updated next of kin")
    return Response({
        **services.user_payload(request.user),
        "email": request.user.email,
        "next_of_kin_phone": s.next_of_kin_phone,
        "profile_issues": [i.as_dict() for i in rules.check_profile(s.next_of_kin_phone)],
    })


@api_view(["GET", "POST"])
@permission_classes([IsStudent])
def student_requests(request):
    s = my_student(request)
    if request.method == "POST":
        unit = Unit.objects.filter(pk=request.data.get("unit_id"), program=s.program).first()
        reason = (request.data.get("reason") or "").strip()
        if not unit:
            return bad("Choose a unit from your programme.")
        if len(reason) < 10:
            return bad("Explain your request in at least 10 characters.")
        issues = services.registration_issues(s, unit)
        if not any(i.code == "PREREQ_MISSING" for i in issues):
            return bad("This unit has no missing prerequisite, so no waiver is needed.")
        if s.requests.filter(kind=CaseRequest.Kind.PREREQ_WAIVER, unit=unit, status=CaseRequest.Status.REQUESTED).exists():
            return bad("You already have an open request for this unit.", http.HTTP_409_CONFLICT)
        req = CaseRequest.objects.create(
            university=request.user.university, kind=CaseRequest.Kind.PREREQ_WAIVER, student=s, unit=unit,
            reason=reason, requested_by=request.user,
        )
        audit(request.user, "waiver_requested", f"{s.reg_no} asked for a prerequisite waiver on {unit.code}")
        return Response(case_payload(req), status=http.HTTP_201_CREATED)
    return Response([case_payload(r) for r in s.requests.select_related("unit", "student__user", "decided_by")])


@api_view(["POST"])
@permission_classes([IsStudent])
def student_ask(request):
    question = (request.data.get("question") or "").strip()
    if not question:
        return bad("Type a question first.")
    if len(question) > 500:
        return bad("Keep your question under 500 characters.")
    s = my_student(request)
    result = advisor.answer(s, question)
    log = AdviserLog.objects.create(
        university=request.user.university, student=s, question=question, answer=result["answer"],
        intent=result["intent"], citations=",".join(result["citations"])[:200], escalated=result["escalate"],
    )
    audit(request.user, "advisor_asked", f"{s.reg_no}: {question[:200]}" + (" [escalated]" if result["escalate"] else ""))
    return Response({**result, "log_id": log.id})


# ==========================================================================
# Cases (exceptions & waivers)
# ==========================================================================
def case_payload(c):
    return {
        "id": c.id,
        "kind": c.kind,
        "kind_label": c.get_kind_display(),
        "status": c.status,
        "reason": c.reason,
        "student": {"id": c.student_id, "reg_no": c.student.reg_no, "name": services.full_name(c.student.user)},
        "unit": {"id": c.unit_id, "code": c.unit.code, "title": c.unit.title},
        "mark_id": c.mark_id,
        "requested_by": services.full_name(c.requested_by),
        "decided_by": services.full_name(c.decided_by) if c.decided_by else None,
        "decision_note": c.decision_note,
        "created_at": c.created_at,
        "decided_at": c.decided_at,
    }


@api_view(["GET"])
@permission_classes([IsDecider])
def cases(request):
    qs = CaseRequest.objects.filter(university=request.user.university).select_related(
        "unit", "student__user", "requested_by", "decided_by"
    )
    wanted = request.query_params.get("status")
    if wanted:
        qs = qs.filter(status=wanted)
    if request.user.role == "hod" and request.user.department:
        qs = qs.filter(student__program__department=request.user.department)
    return Response([case_payload(c) for c in qs[:200]])


@api_view(["POST"])
@permission_classes([IsDecider])
def case_decide(request, pk):
    c = CaseRequest.objects.filter(pk=pk, university=request.user.university).select_related(
        "unit", "student__user", "requested_by", "decided_by", "mark"
    ).first()
    if not c:
        return bad("Request not found.", http.HTTP_404_NOT_FOUND)
    decision = request.data.get("decision")
    note = (request.data.get("note") or "").strip()
    if decision not in ("approved", "rejected"):
        return bad("Decision must be 'approved' or 'rejected'.")
    if c.status != CaseRequest.Status.REQUESTED:
        return bad("This request has already been decided.", http.HTTP_409_CONFLICT)
    if c.requested_by_id == request.user.id:
        return bad("You cannot decide a request you raised yourself.", http.HTTP_403_FORBIDDEN)
    if decision == "rejected" and not note:
        return bad("Give a short reason when rejecting, so the person knows what to fix.")
    c.status = decision
    c.decided_by = request.user
    c.decision_note = note[:300]
    c.decided_at = timezone.now()
    c.save()
    if c.mark_id:
        c.mark.save()  # recompute: an approved reason turns blocked into pending
    audit(request.user, f"case_{decision}", f"{c.get_kind_display()} #{c.id} for {c.student.reg_no} {c.unit.code}")
    return Response(case_payload(c))


@api_view(["GET"])
@permission_classes([IsHodOrStaff])
def audit_log(request):
    qs = AuditLog.objects.filter(university=request.user.university).select_related("actor")[:150]
    return Response([
        {"id": a.id, "actor": services.full_name(a.actor) if a.actor else "system", "action": a.action,
         "detail": a.detail, "created_at": a.created_at}
        for a in qs
    ])


# ==========================================================================
# Marks (lecturer + staff)
# ==========================================================================
@api_view(["GET"])
@permission_classes([CanEnterMarks])
def mark_units(request):
    out = []
    for u in services.units_visible_to(request.user).select_related("program"):
        rows = services.roster(u)
        out.append({
            "id": u.id, "code": u.code, "title": u.title, "program": u.program.name,
            "students": len(rows),
            "blocked": sum(1 for r in rows if r["status"] == rules.BLOCKED),
            "pending": sum(1 for r in rows if r["status"] == rules.PENDING),
        })
    return Response(out)


@api_view(["GET"])
@permission_classes([CanEnterMarks])
def unit_roster(request, pk):
    unit = services.units_visible_to(request.user).filter(pk=pk).first()
    if not unit:
        return bad("Unit not found, or you do not teach it.", http.HTTP_404_NOT_FOUND)
    rows = services.roster(unit)
    return Response({
        "unit": {"id": unit.id, "code": unit.code, "title": unit.title},
        "limits": {"cat_max": rules.CAT_MAX, "exam_max": rules.EXAM_MAX},
        "rows": rows,
        "can_submit": all(r["status"] != rules.BLOCKED for r in rows),
        "blocked": [r["student"]["reg_no"] for r in rows if r["status"] == rules.BLOCKED],
    })


@api_view(["PUT"])
@permission_classes([CanEnterMarks])
def save_mark(request):
    unit = services.units_visible_to(request.user).filter(pk=request.data.get("unit_id")).first()
    if not unit:
        return bad("Unit not found, or you do not teach it.", http.HTTP_404_NOT_FOUND)
    student = Student.objects.filter(pk=request.data.get("student_id"), program__university=request.user.university).first()
    if not student:
        return bad("Student not found.", http.HTTP_404_NOT_FOUND)
    year = services.current_year()
    if not Registration.objects.filter(student=student, unit=unit, academic_year=year).exists():
        return bad(f"{student.reg_no} is not registered for {unit.code} this year, so marks cannot be entered.")
    try:
        cat = number(request.data.get("cat"), "CAT")
        exam = number(request.data.get("exam"), "Exam")
    except ValueError as exc:
        return bad(str(exc))
    errors = rules.validate_mark_values(cat, exam)
    if errors:
        return bad(" ".join(errors), errors=errors)
    mark, _ = Mark.objects.get_or_create(student=student, unit=unit, academic_year=year)
    mark.cat, mark.exam = cat, exam
    if "on_score_sheet" in request.data:
        mark.on_score_sheet = bool(request.data.get("on_score_sheet"))
    mark.entered_by = request.user
    mark.save()
    audit(request.user, "mark_saved", f"{student.reg_no} {unit.code} cat={cat} exam={exam} -> {mark.status}")
    return Response(services.mark_payload(student, unit, mark))


@api_view(["POST"])
@permission_classes([CanEnterMarks])
def raise_exception(request):
    """Ask the HOD/staff to accept a missing mark for a valid reason."""
    unit = services.units_visible_to(request.user).filter(pk=request.data.get("unit_id")).first()
    student = Student.objects.filter(pk=request.data.get("student_id"), program__university=request.user.university).first()
    reason = (request.data.get("reason") or "").strip()
    if not unit or not student:
        return bad("Unit or student not found.", http.HTTP_404_NOT_FOUND)
    if len(reason) < 10:
        return bad("State the reason (deferral, medical, special consideration) in at least 10 characters.")
    year = services.current_year()
    if not Registration.objects.filter(student=student, unit=unit, academic_year=year).exists():
        return bad("The student is not registered for this unit.")
    mark, _ = Mark.objects.get_or_create(student=student, unit=unit, academic_year=year)
    if mark.status == rules.COMPLETE:
        return bad("This mark is already complete; no exception is needed.")
    if mark.on_score_sheet:
        audit(request.user, "exception_refused", f"{student.reg_no} {unit.code}: value exists on score sheet")
        return bad(
            "The mark is on the score sheet. Capture it instead; a reason cannot excuse data that exists.",
            http.HTTP_422_UNPROCESSABLE_ENTITY, code="ON_SCORE_SHEET",
        )
    if mark.requests.filter(kind=CaseRequest.Kind.MISSING_MARK, status=CaseRequest.Status.REQUESTED).exists():
        return bad("There is already an open request for this mark.", http.HTTP_409_CONFLICT)
    req = CaseRequest.objects.create(
        university=request.user.university, kind=CaseRequest.Kind.MISSING_MARK, mark=mark, student=student,
        unit=unit, reason=reason, requested_by=request.user,
    )
    audit(request.user, "exception_requested", f"{student.reg_no} {unit.code}: {reason[:120]}")
    return Response(case_payload(req), status=http.HTTP_201_CREATED)


# ==========================================================================
# HOD
# ==========================================================================
@api_view(["GET"])
@permission_classes([IsHod])
def hod_dashboard(request):
    students = list(services.students_in_scope(request.user))
    at_risk, blocked_total, pending_total = [], 0, 0
    for s in students:
        state = services.student_state(s)
        reasons = []
        if state["gpa"] is not None and state["gpa"] < 2.0:
            reasons.append(f"GPA {state['gpa']}")
        if state["failed"]:
            reasons.append("Failed " + ", ".join(sorted(state["failed"])))
        if float(s.fees_balance) > 0:
            reasons.append(f"Fees KES {float(s.fees_balance):,.0f}")
        blocked_total += sum(1 for v in state["statuses"].values() if v == rules.BLOCKED)
        pending_total += sum(1 for v in state["statuses"].values() if v == rules.PENDING)
        if reasons:
            at_risk.append({"id": s.id, "reg_no": s.reg_no, "name": services.full_name(s.user), "year": s.year, "reasons": reasons})
    open_cases = CaseRequest.objects.filter(
        university=request.user.university, status=CaseRequest.Status.REQUESTED
    )
    if request.user.department:
        open_cases = open_cases.filter(student__program__department=request.user.department)
    return Response({
        "department": request.user.department,
        "students": len(students),
        "at_risk": at_risk,
        "open_cases": open_cases.count(),
        "blocked_marks": blocked_total,
        "pending_marks": pending_total,
    })


@api_view(["GET"])
@permission_classes([IsHod])
def hod_curriculum(request):
    qs = Unit.objects.filter(university=request.user.university).select_related("program", "lecturer")
    if request.user.department:
        qs = qs.filter(program__department=request.user.department)
    return Response([
        {"id": u.id, "code": u.code, "title": u.title, "credits": u.credits, "year": u.year, "semester": u.semester,
         "is_core": u.is_core, "program": u.program.name,
         "lecturer": services.full_name(u.lecturer) if u.lecturer else None,
         "prerequisites": list(u.prerequisites.values_list("code", flat=True))}
        for u in qs
    ])


# ==========================================================================
# Staff (ICT / registry)
# ==========================================================================
@api_view(["GET"])
@permission_classes([IsStaff])
def staff_validation(request):
    """Everything blocking a transcript, grouped per unit, so staff can clear it."""
    out = []
    for u in Unit.objects.filter(university=request.user.university).select_related("lecturer"):
        rows = [r for r in services.roster(u) if r["status"] != rules.COMPLETE]
        if rows:
            out.append({
                "unit": {"id": u.id, "code": u.code, "title": u.title},
                "lecturer": services.full_name(u.lecturer) if u.lecturer else None,
                "rows": rows,
            })
    return Response(out)


@api_view(["GET"])
@permission_classes([IsStaff])
def staff_students(request):
    out = []
    for s in services.students_in_scope(request.user):
        state = services.student_state(s)
        out.append({
            "id": s.id, "reg_no": s.reg_no, "name": services.full_name(s.user), "program": s.program.name,
            "year": s.year, "gpa": state["gpa"], "credits": state["credits"], "fees_balance": float(s.fees_balance),
            "transcript_ready": rules.transcript_readiness(state["statuses"])["ready"],
        })
    return Response(out)


def _transcript(student):
    state = services.student_state(student)
    rows = []
    for m in student.marks.select_related("unit").order_by("academic_year", "unit__code"):
        row = services.mark_payload(student, m.unit, m)
        row["academic_year"] = m.academic_year
        row["credits"] = m.unit.credits
        rows.append(row)
    return {
        "student": {"id": student.id, "reg_no": student.reg_no, "name": services.full_name(student.user), "program": student.program.name},
        "rows": rows, "gpa": state["gpa"], "credits": state["credits"],
        "readiness": rules.transcript_readiness(state["statuses"]),
    }


@api_view(["GET"])
@permission_classes([IsStaff])
def staff_transcript(request, pk):
    s = services.students_in_scope(request.user).filter(pk=pk).first()
    if not s:
        return bad("Student not found.", http.HTTP_404_NOT_FOUND)
    return Response(_transcript(s))


@api_view(["POST"])
@permission_classes([IsStaff])
def staff_transcript_release(request, pk):
    s = services.students_in_scope(request.user).filter(pk=pk).first()
    if not s:
        return bad("Student not found.", http.HTTP_404_NOT_FOUND)
    t = _transcript(s)
    if not t["readiness"]["ready"]:
        audit(request.user, "transcript_blocked", f"{s.reg_no}: " + ",".join(t["readiness"]["blocked_units"]))
        return bad(
            "Transcript cannot be released: marks are missing for " + ", ".join(t["readiness"]["blocked_units"]) + ".",
            http.HTTP_422_UNPROCESSABLE_ENTITY, readiness=t["readiness"],
        )
    audit(request.user, "transcript_released", f"{s.reg_no} transcript released (pending: {','.join(t['readiness']['pending_units']) or 'none'})")
    return Response({"released": True, **t})


@api_view(["GET"])
@permission_classes([IsStaff])
def staff_graduation(request):
    out = []
    for s in services.students_in_scope(request.user):
        g = services.graduation_for(s)
        out.append({"id": s.id, "reg_no": s.reg_no, "name": services.full_name(s.user), "year": s.year, **g})
    out.sort(key=lambda r: (not r["eligible"], r["reg_no"]))
    return Response(out)


@api_view(["PUT"])
@permission_classes([IsStaff])
def staff_set_fees(request, pk):
    s = services.students_in_scope(request.user).filter(pk=pk).first()
    if not s:
        return bad("Student not found.", http.HTTP_404_NOT_FOUND)
    try:
        balance = number(request.data.get("fees_balance"), "Fee balance")
    except ValueError as exc:
        return bad(str(exc))
    if balance is None or balance < 0:
        return bad("Enter the outstanding balance (0 if cleared).")
    old = float(s.fees_balance)
    s.fees_balance = balance
    s.save(update_fields=["fees_balance"])
    audit(request.user, "fees_updated", f"{s.reg_no}: KES {old:,.0f} -> {balance:,.0f}")
    return Response({"id": s.id, "fees_balance": balance})


@api_view(["GET"])
@permission_classes([IsStaff])
def staff_users(request):
    qs = User.objects.filter(university=request.user.university).order_by("role", "username")
    return Response([{**services.user_payload(u), "is_active": u.is_active} for u in qs])


@api_view(["PATCH"])
@permission_classes([IsStaff])
def staff_user_update(request, pk):
    u = User.objects.filter(pk=pk, university=request.user.university).first()
    if not u:
        return bad("User not found.", http.HTTP_404_NOT_FOUND)
    if u.id == request.user.id:
        return bad("You cannot change your own role or access.", http.HTTP_403_FORBIDDEN)
    changes = []
    role = request.data.get("role")
    if role is not None:
        if role not in User.Role.values:
            return bad("Unknown role.")
        if role == "student" and not hasattr(u, "student"):
            return bad("This account has no student record, so it cannot become a student.")
        changes.append(f"role {u.role}->{role}")
        u.role = role
    if "is_active" in request.data:
        active = bool(request.data["is_active"])
        changes.append(f"active {u.is_active}->{active}")
        u.is_active = active
    u.save()
    audit(request.user, "user_updated", f"{u.username}: " + ", ".join(changes))
    return Response({**services.user_payload(u), "is_active": u.is_active})


# ==========================================================================
# Adviser feedback and tickets (handing a question to a person)
# ==========================================================================
@api_view(["POST"])
@permission_classes([IsStudent])
def student_ask_feedback(request, log_id):
    log = AdviserLog.objects.filter(pk=log_id, student=my_student(request)).first()
    if not log:
        return bad("Answer not found.", http.HTTP_404_NOT_FOUND)
    helpful = request.data.get("helpful")
    if not isinstance(helpful, bool):
        return bad("Say whether the answer helped (true or false).")
    log.helpful = helpful
    log.comment = (request.data.get("comment") or "").strip()[:300]
    log.save(update_fields=["helpful", "comment"])
    return Response({"id": log.id, "helpful": log.helpful})


def ticket_payload(t, staff=False):
    data = {
        "id": t.id,
        "status": t.status,
        "question": t.question,
        "ai_answer": t.ai_answer,
        "citations": [c for c in t.citations.split(",") if c],
        "response": t.response,
        "responded_by": services.full_name(t.responded_by) if t.responded_by else None,
        "created_at": t.created_at,
        "answered_at": t.answered_at,
    }
    if staff:
        data["student"] = {
            "id": t.student_id, "reg_no": t.student.reg_no,
            "name": services.full_name(t.student.user), "program": t.student.program.name,
        }
        data["context"] = t.context
    return data


@api_view(["GET", "POST"])
@permission_classes([IsStudent])
def student_tickets(request):
    s = my_student(request)
    if request.method == "POST":
        question = (request.data.get("question") or "").strip()
        log = None
        if request.data.get("log_id"):
            log = AdviserLog.objects.filter(pk=request.data["log_id"], student=s).first()
            if not log:
                return bad("Answer not found.", http.HTTP_404_NOT_FOUND)
            if log.ticket_id:
                return bad("This question was already sent to an advisor.", http.HTTP_409_CONFLICT)
            question = question or log.question
        if len(question) < 5:
            return bad("Write your question (at least 5 characters).")
        if len(question) > 1000:
            return bad("Keep your question under 1000 characters.")
        if s.tickets.filter(status=Ticket.Status.OPEN).count() >= 3:
            return bad("You already have 3 open questions. Wait for an answer first.", http.HTTP_409_CONFLICT)
        t = Ticket.objects.create(
            university=request.user.university, student=s, question=question,
            ai_answer=log.answer if log else "", citations=log.citations if log else "",
            context=services.student_snapshot(s),
        )
        if log:
            log.ticket = t
            log.save(update_fields=["ticket"])
        audit(request.user, "ticket_opened", f"{s.reg_no}: {question[:200]}")
        return Response(ticket_payload(t), status=http.HTTP_201_CREATED)
    tickets = list(s.tickets.select_related("responded_by"))
    s.tickets.filter(status=Ticket.Status.ANSWERED, seen_by_student=False).update(seen_by_student=True)
    return Response([ticket_payload(t) for t in tickets])


def _tickets_in_scope(user):
    qs = Ticket.objects.filter(university=user.university).select_related("student__user", "student__program", "responded_by")
    if user.role == "hod" and user.department:
        qs = qs.filter(student__program__department=user.department)
    return qs


@api_view(["GET"])
@permission_classes([IsHodOrStaff])
def tickets_queue(request):
    qs = _tickets_in_scope(request.user)
    wanted = request.query_params.get("status")
    if wanted in (Ticket.Status.OPEN, Ticket.Status.ANSWERED):
        qs = qs.filter(status=wanted)
    qs = qs.order_by("created_at") if wanted == Ticket.Status.OPEN else qs.order_by("-created_at")
    return Response([ticket_payload(t, staff=True) for t in qs[:200]])


@api_view(["POST"])
@permission_classes([IsHodOrStaff])
def ticket_respond(request, pk):
    t = _tickets_in_scope(request.user).filter(pk=pk).first()
    if not t:
        return bad("Question not found.", http.HTTP_404_NOT_FOUND)
    text = (request.data.get("response") or "").strip()
    if len(text) < 5:
        return bad("Write an answer the student can act on (at least 5 characters).")
    if t.status != Ticket.Status.OPEN:
        return bad("This question was already answered.", http.HTTP_409_CONFLICT)
    t.response = text[:2000]
    t.responded_by = request.user
    t.status = Ticket.Status.ANSWERED
    t.answered_at = timezone.now()
    t.seen_by_student = False
    t.save()
    audit(request.user, "ticket_answered", f"#{t.id} for {t.student.reg_no}")
    return Response(ticket_payload(t, staff=True))


# ==========================================================================
# Appointments
# ==========================================================================
def appointment_payload(a, staff=False):
    data = {
        "id": a.id, "starts_at": a.starts_at, "minutes": a.minutes, "topic": a.topic, "status": a.status,
        "host": services.full_name(a.host), "host_role": a.host.role,
        "upcoming": a.status == Appointment.Status.BOOKED and a.starts_at > timezone.now(),
    }
    if a.student_id and (staff or a.status != Appointment.Status.OPEN):
        data["note"] = a.note
    if staff and a.student_id:
        data["student"] = {"id": a.student_id, "reg_no": a.student.reg_no, "name": services.full_name(a.student.user)}
    return data


def _host_can_see(host, student):
    """An HOD's slots are for students in their own department; staff slots are open to all."""
    return not (host.role == "hod" and host.department and host.department != student.program.department)


@api_view(["GET", "POST"])
@permission_classes([IsStudent])
def student_appointments(request):
    s = my_student(request)
    now = timezone.now()
    if request.method == "POST":
        note = (request.data.get("note") or "").strip()[:200]
        with transaction.atomic():
            a = Appointment.objects.select_for_update().filter(pk=request.data.get("slot_id"), university=request.user.university).first()
            if not a:
                return bad("That slot does not exist.", http.HTTP_404_NOT_FOUND)
            if a.status != Appointment.Status.OPEN or a.student_id:
                return bad("Someone just took that slot. Pick another.", http.HTTP_409_CONFLICT)
            if a.starts_at <= now:
                return bad("That time has passed.")
            if not _host_can_see(a.host, s):
                return bad("This slot is for another department.", http.HTTP_403_FORBIDDEN)
            if Appointment.objects.filter(student=s, status=Appointment.Status.BOOKED, starts_at__gt=now).exists():
                return bad("You already have an upcoming appointment. Cancel it before booking another.", http.HTTP_409_CONFLICT)
            a.student, a.note, a.status = s, note, Appointment.Status.BOOKED
            a.save()
        audit(request.user, "appointment_booked", f"{s.reg_no} with {services.full_name(a.host)} at {a.starts_at:%Y-%m-%d %H:%M}")
        return Response(appointment_payload(a), status=http.HTTP_201_CREATED)

    open_slots = Appointment.objects.filter(
        university=request.user.university, status=Appointment.Status.OPEN, student__isnull=True, starts_at__gt=now
    ).select_related("host")[:100]
    mine = Appointment.objects.filter(student=s).select_related("host").order_by("-starts_at")[:30]
    return Response({
        "slots": [appointment_payload(a) for a in open_slots if _host_can_see(a.host, s)],
        "mine": [appointment_payload(a) for a in mine],
    })


@api_view(["DELETE"])
@permission_classes([IsStudent])
def student_appointment_cancel(request, pk):
    a = Appointment.objects.filter(pk=pk, student=my_student(request), status=Appointment.Status.BOOKED).first()
    if not a:
        return bad("Appointment not found.", http.HTTP_404_NOT_FOUND)
    if a.starts_at <= timezone.now():
        return bad("This appointment has already started.", http.HTTP_409_CONFLICT)
    a.student, a.note, a.status = None, "", Appointment.Status.OPEN
    a.save()
    audit(request.user, "appointment_cancelled", f"{request.user.username} released slot #{a.id}")
    return Response(status=http.HTTP_204_NO_CONTENT)


def _overlaps(host, begin, end):
    window = Appointment.objects.filter(host=host, starts_at__lt=end, starts_at__gte=begin - timedelta(minutes=60))
    return any(e.starts_at < end and e.starts_at + timedelta(minutes=e.minutes) > begin for e in window)


@api_view(["GET", "POST"])
@permission_classes([IsHodOrStaff])
def host_appointments(request):
    now = timezone.now()
    if request.method == "POST":
        start = parse_datetime(str(request.data.get("starts_at") or ""))
        if start is None:
            return bad("Choose a valid date and time.")
        if timezone.is_naive(start):
            start = timezone.make_aware(start)
        try:
            minutes = int(request.data.get("minutes") or 20)
            count = int(request.data.get("count") or 1)
        except (TypeError, ValueError):
            return bad("Minutes and count must be numbers.")
        if not 10 <= minutes <= 60:
            return bad("A slot must be between 10 and 60 minutes.")
        if not 1 <= count <= 12:
            return bad("You can add 1 to 12 back-to-back slots at a time.")
        if start <= now:
            return bad("Choose a time in the future.")
        topic = (request.data.get("topic") or "").strip()[:120]
        spans = [(start + timedelta(minutes=minutes * i), start + timedelta(minutes=minutes * (i + 1))) for i in range(count)]
        if any(_overlaps(request.user, b, e) for b, e in spans):
            return bad("One of those times overlaps a slot you already offer.", http.HTTP_409_CONFLICT)
        made = [
            Appointment.objects.create(
                university=request.user.university, host=request.user, starts_at=b, minutes=minutes, topic=topic
            )
            for b, _ in spans
        ]
        audit(request.user, "slots_added", f"{count} slot(s) from {start:%Y-%m-%d %H:%M}")
        return Response([appointment_payload(a, staff=True) for a in made], status=http.HTTP_201_CREATED)
    mine = Appointment.objects.filter(host=request.user, starts_at__gte=now - timedelta(days=1)).select_related("student__user", "host")
    return Response([appointment_payload(a, staff=True) for a in mine])


@api_view(["DELETE"])
@permission_classes([IsHodOrStaff])
def host_appointment_detail(request, pk):
    a = Appointment.objects.filter(pk=pk, host=request.user).first()
    if not a:
        return bad("Slot not found.", http.HTTP_404_NOT_FOUND)
    if a.status != Appointment.Status.OPEN:
        return bad("This slot is booked. Mark it done, or contact the student to cancel.", http.HTTP_409_CONFLICT)
    a.delete()
    return Response(status=http.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@permission_classes([IsHodOrStaff])
def host_appointment_done(request, pk):
    a = Appointment.objects.filter(pk=pk, host=request.user, status=Appointment.Status.BOOKED).select_related("student__user", "host").first()
    if not a:
        return bad("Booked appointment not found.", http.HTTP_404_NOT_FOUND)
    a.status = Appointment.Status.DONE
    a.save(update_fields=["status"])
    return Response(appointment_payload(a, staff=True))


# ==========================================================================
# Semester planner and graduation "what if"
# ==========================================================================
class _PlanBlocked(Exception):
    def __init__(self, unit, issues):
        super().__init__(unit.code)
        self.unit, self.issues = unit, issues


@api_view(["POST"])
@permission_classes([IsStudent])
def student_planner(request):
    """Check a whole semester plan. With apply=true and an OK plan, register the new units."""
    s = my_student(request)
    ids = request.data.get("unit_ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids) or len(ids) > 20:
        return bad("Send unit_ids as a list of up to 20 numbers.")
    units = list(Unit.objects.filter(pk__in=ids, program=s.program).prefetch_related("prerequisites"))
    if len(units) != len(set(ids)):
        return bad("One of those units is not in your programme.", http.HTTP_404_NOT_FOUND)
    state = services.student_state(s)
    waived = set(
        CaseRequest.objects.filter(student=s, kind=CaseRequest.Kind.PREREQ_WAIVER, status=CaseRequest.Status.APPROVED)
        .values_list("unit__code", flat=True)
    )
    spec = []
    for u in units:
        prereqs = [p.code for p in u.prerequisites.all()]
        spec.append({"code": u.code, "credits": u.credits, "prereqs": prereqs,
                     "waived": prereqs if u.code in waived else [], "timeslot": u.timeslot})
    plan = planner.plan_check(spec, state["passed"], float(s.fees_balance))
    plan["profile_issues"] = [i.as_dict() for i in rules.check_profile(s.next_of_kin_phone)]
    if not request.data.get("apply"):
        return Response(plan)

    if not plan["ok"] or plan["profile_issues"]:
        return Response({"detail": "This plan cannot be registered yet. Fix the items shown.", **plan},
                        status=http.HTTP_422_UNPROCESSABLE_ENTITY)
    already = set(s.registrations.filter(academic_year=services.current_year()).values_list("unit_id", flat=True))
    created = []
    try:
        with transaction.atomic():
            for u in units:
                if u.id in already:
                    continue
                blocking = [i for i in services.registration_issues(s, u, state) if i.blocking]
                if blocking:
                    raise _PlanBlocked(u, blocking)
                Registration.objects.create(student=s, unit=u, academic_year=services.current_year())
                created.append(u.code)
    except _PlanBlocked as exc:
        audit(request.user, "plan_blocked", f"{s.reg_no} {exc.unit.code}: " + ",".join(i.code for i in exc.issues))
        return Response(
            {"detail": f"{exc.unit.code} cannot be registered: " + " ".join(i.message for i in exc.issues),
             "issues": [i.as_dict() for i in exc.issues]},
            status=http.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    audit(request.user, "plan_registered", f"{s.reg_no} registered " + (", ".join(created) or "nothing new"))
    return Response({**plan, "registered": created}, status=http.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([IsStudent])
def student_whatif(request):
    """When can I finish, and which units can I still take? Optional: assume=CIT 305,CIT 310 and load=18."""
    s = my_student(request)
    state = services.student_state(s)
    regs = list(s.registrations.filter(academic_year=services.current_year()).select_related("unit"))
    reg_codes = {r.unit.code for r in regs}
    in_progress = sum(r.unit.credits for r in regs)
    try:
        load = int(request.query_params.get("load", 18))
    except ValueError:
        load = 18
    load = max(3, min(rules.MAX_CREDITS_PER_SEMESTER, load))

    units = list(s.program.units.prefetch_related("prerequisites"))
    by_code = {u.code.upper(): u for u in units}
    assumed = []
    for raw in (request.query_params.get("assume") or "").split(","):
        code = raw.strip()
        if not code:
            continue
        u = by_code.get(code.upper())
        if not u:
            return bad(f"Unknown unit: {code}.")
        if u.code not in state["passed"] and u.code not in reg_codes and u not in assumed:
            assumed.append(u)
    assumed_codes = {u.code for u in assumed}
    assumed_credits = sum(u.credits for u in assumed)

    outstanding = [
        {"code": u.code, "credits": u.credits, "prereqs": [p.code for p in u.prerequisites.all()]}
        for u in units
        if u.is_core and u.code not in state["passed"] and u.code not in reg_codes and u.code not in assumed_codes
    ]
    proj = planner.projection(s.program.required_credits, state["credits"], in_progress, outstanding,
                              s.year, s.semester, load, assumed_credits)
    proj["finish_label"] = (
        f"Year {proj['finish_year']}, Semester {proj['finish_semester']}" if proj["finish_year"] else None
    )

    passed = set(state["passed"]) | assumed_codes
    available, locked = [], []
    for u in units:
        if u.code in passed or u.code in reg_codes:
            continue
        missing = [p.code for p in u.prerequisites.all() if p.code not in passed]
        row = {"code": u.code, "title": u.title, "credits": u.credits, "is_core": u.is_core,
               "year": u.year, "semester": u.semester}
        if missing:
            locked.append({**row, "missing": missing})
        else:
            available.append(row)
    return Response({
        "projection": proj,
        "passed_credits": state["credits"],
        "in_progress_credits": in_progress,
        "required_credits": s.program.required_credits,
        "assumed": sorted(assumed_codes),
        "available": available,
        "locked": locked,
        "assumptions": [
            f"You take {load} credits each semester.",
            "You pass every unit you take.",
            "Credits you are registered for this semester count as earned.",
        ],
    })


# ==========================================================================
# Insights for the HOD and staff: are the queues shrinking, and where are the rules unclear?
# ==========================================================================
@api_view(["GET"])
@permission_classes([IsHodOrStaff])
def insights(request):
    try:
        days = int(request.query_params.get("days", 30))
    except ValueError:
        days = 30
    days = max(1, min(365, days))
    now = timezone.now()
    since = now - timedelta(days=days)
    user = request.user

    qs = AdviserLog.objects.filter(university=user.university, created_at__gte=since)
    if user.role == "hod" and user.department:
        qs = qs.filter(student__program__department=user.department)
    logs = list(qs)
    total = len(logs)
    escalated = sum(1 for log in logs if log.escalated)
    yes = sum(1 for log in logs if log.helpful is True)
    no = sum(1 for log in logs if log.helpful is False)

    units = Counter()
    for log in logs:
        for a, b in advisor.UNIT_RE.findall(log.question):
            units[f"{a.upper()} {b}"] += 1
    rules_cited = Counter(c for log in logs for c in log.citations.split(",") if c)
    unclear = [
        {"question": log.question, "reason": "Outside the records" if log.escalated else "Marked not helpful",
         "created_at": log.created_at}
        for log in logs if log.escalated or log.helpful is False
    ][:10]

    tickets = _tickets_in_scope(user)
    answered = list(tickets.filter(status=Ticket.Status.ANSWERED, answered_at__gte=since))
    hours = [(t.answered_at - t.created_at).total_seconds() / 3600 for t in answered if t.answered_at]
    booked = Appointment.objects.filter(university=user.university, status=Appointment.Status.BOOKED, starts_at__gte=now)
    if user.role == "hod":
        booked = booked.filter(host=user)

    return Response({
        "days": days,
        "questions": total,
        "answered_by_ai": total - escalated,
        "escalated": escalated,
        "ai_resolution_percent": round(100 * (total - escalated) / total) if total else None,
        "helpful_percent": round(100 * yes / (yes + no)) if (yes + no) else None,
        "rated": yes + no,
        "by_intent": [{"intent": k, "count": v} for k, v in Counter(log.intent for log in logs).most_common()],
        "top_rules": [{"code": k, "count": v} for k, v in rules_cited.most_common(8)],
        "top_units": [{"code": k, "count": v} for k, v in units.most_common(8)],
        "unclear": unclear,
        "tickets": {
            "open": tickets.filter(status=Ticket.Status.OPEN).count(),
            "answered": len(answered),
            "avg_response_hours": round(sum(hours) / len(hours), 1) if hours else None,
        },
        "appointments_upcoming": booked.count(),
    })
