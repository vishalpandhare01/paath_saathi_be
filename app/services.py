from __future__ import annotations

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Any

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .models import (
    ActivityEvent,
    Center,
    Coach,
    Course,
    CourseProgress,
    Enrollment,
    Student,
    StudentCenterTransfer,
)


class ServiceError(Exception):
    """Base domain error mapped to HTTP status codes by views."""

    status_code: int = 400

    def __init__(self, detail: str, extra: dict[str, Any] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.extra = extra or {}

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {'detail': self.detail}
        payload.update(self.extra)
        return payload


class InvalidTimestampError(ServiceError):
    status_code = 400


class ResourceNotFoundError(ServiceError):
    status_code = 404


class CoachAccessDeniedError(ServiceError):
    status_code = 403


class DomainValidationError(ServiceError):
    status_code = 400


class PrerequisiteNotMetError(ServiceError):
    status_code = 400


AT_RISK_THRESHOLD = timedelta(days=3)
EARNED_SKILL_PERCENT_THRESHOLD = 80


def parse_reference_timestamp(as_of_raw: str | None) -> datetime:
    """Parse an optional ISO-8601 `as_of` timestamp, defaulting to timezone.now()."""
    if not as_of_raw or not as_of_raw.strip():
        return timezone.now()

    raw = as_of_raw.strip()
    parsed = parse_datetime(raw)
    if parsed is None:
        parsed_date = parse_date(raw)
        if parsed_date is not None:
            parsed = datetime(
                parsed_date.year,
                parsed_date.month,
                parsed_date.day,
                23,
                59,
                59,
                tzinfo=dt_timezone.utc,
            )

    if parsed is None:
        raise InvalidTimestampError(
            "Invalid 'as_of' timestamp. Expected ISO-8601 format such as 2026-10-06T12:00:00Z."
        )

    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, dt_timezone.utc)
    return parsed


def resolve_coach(coach_id: str | None) -> Coach | None:
    """Look up a coach when center scoping is requested."""
    if not coach_id:
        return None
    coach = Coach.objects.select_related('center').filter(pk=coach_id).first()
    if coach is None:
        raise ResourceNotFoundError(f"Coach '{coach_id}' not found.")
    return coach


def assert_coach_can_access_student(coach: Coach | None, student: Student) -> None:
    """Enforce that a coach can only access learners currently assigned to their center."""
    if coach is not None and student.current_center_id != coach.center_id:
        raise CoachAccessDeniedError(
            f"Coach '{coach.id}' (center '{coach.center_id}') cannot access student "
            f"'{student.id}' (center '{student.current_center_id}')."
        )


def compute_percent_complete(completed_lessons: int, total_lessons: int) -> float:
    return round((completed_lessons / total_lessons) * 100, 2)


def is_skill_earned(completed_lessons: int, total_lessons: int) -> bool:
    """Return True when course completion is >= 80% without floating-point drift."""
    return completed_lessons * 100 >= EARNED_SKILL_PERCENT_THRESHOLD * total_lessons


def compute_course_status(
    completed_lessons: int,
    total_lessons: int,
    last_active_at: datetime | None,
    enrolled_at: datetime,
    reference_ts: datetime,
) -> tuple[str, int]:
    """Compute enrollment status ('completed' | 'on_track' | 'at_risk') and inactive days."""
    effective_last_active = last_active_at or enrolled_at
    inactivity = reference_ts - effective_last_active
    days_inactive = max(0, inactivity.days)

    if completed_lessons >= total_lessons:
        return 'completed', days_inactive
    if inactivity > AT_RISK_THRESHOLD:
        return 'at_risk', days_inactive
    return 'on_track', days_inactive


def compute_active_days_last_7(student: Student, reference_ts: datetime) -> int:
    """Count distinct calendar dates with activity in the 7-day window ending on reference_ts."""
    end_date = timezone.localdate(reference_ts)
    start_date = end_date - timedelta(days=6)

    event_dates = set(
        ActivityEvent.objects.filter(
            student=student,
            activity_date__gte=start_date,
            activity_date__lte=end_date,
        ).values_list('activity_date', flat=True)
    )

    for enrollment in student.enrollments.all():
        progress = getattr(enrollment, 'progress', None)
        if progress and progress.last_active_at is not None:
            active_date = timezone.localdate(progress.last_active_at)
            if start_date <= active_date <= end_date:
                event_dates.add(active_date)

    return len(event_dates)


def _serialize_center(center: Center) -> dict[str, str]:
    return {
        'id': center.id,
        'code': center.code,
        'name': center.name,
    }


def _recommend_next_course(
    enrolled_course_ids: set[str],
    completed_course_ids: set[str],
    goal_slugs: list[str],
    earned_skill_slugs: set[str],
) -> dict[str, Any] | None:
    """Return the highest-ranked eligible goal-aligned course, or None."""
    if not goal_slugs:
        return None

    goal_set = set(goal_slugs)
    candidates: list[tuple[tuple[int, int, str], Course, list[str], list[str]]] = []

    all_courses = Course.objects.prefetch_related(
        'skills',
        'prerequisites',
    ).order_by('id')

    for course in all_courses:
        if course.id in enrolled_course_ids:
            continue

        prereq_ids = [prereq.prerequisite_course_id for prereq in course.prerequisites.all()]
        if not all(prereq_id in completed_course_ids for prereq_id in prereq_ids):
            continue

        course_skill_slugs = sorted(skill.slug for skill in course.skills.all())
        matched_goals = [slug for slug in course_skill_slugs if slug in goal_set]
        if not matched_goals:
            continue

        unearned_matched_goals = [
            slug for slug in matched_goals if slug not in earned_skill_slugs
        ]
        rank_key = (-len(unearned_matched_goals), -len(matched_goals), course.id)
        candidates.append((rank_key, course, matched_goals, unearned_matched_goals))

    if not candidates:
        return None

    candidates.sort(key=lambda item: item[0])
    _, best_course, matched_goals, unearned_matched_goals = candidates[0]

    if unearned_matched_goals:
        reason = (
            f"Teaches unearned goal skill(s): {', '.join(unearned_matched_goals)}; "
            'all prerequisites completed.'
        )
    else:
        reason = (
            f"Reinforces goal skill(s): {', '.join(matched_goals)}; "
            'all prerequisites completed.'
        )

    return {
        'id': best_course.id,
        'title': best_course.title,
        'reason': reason,
        'matched_goals': matched_goals,
    }


def _build_student_dashboard(student: Student, reference_ts: datetime) -> dict[str, Any]:
    goal_slugs = sorted(
        student.student_goals.select_related('skill').values_list('skill__slug', flat=True)
    )

    enrollments = (
        student.enrollments.select_related('course', 'progress', 'center_at_enrollment')
        .prefetch_related('course__skills', 'course__prerequisites')
        .order_by('enrolled_at', 'course_id')
    )

    courses_payload: list[dict[str, Any]] = []
    earned_skills: set[str] = set()
    enrolled_course_ids: set[str] = set()
    completed_course_ids: set[str] = set()

    for enrollment in enrollments:
        course = enrollment.course
        enrolled_course_ids.add(course.id)

        progress = getattr(enrollment, 'progress', None)
        completed_lessons = progress.completed_lessons if progress else 0
        last_active_at = progress.last_active_at if progress else None

        percent_complete = compute_percent_complete(completed_lessons, course.total_lessons)
        status, days_inactive = compute_course_status(
            completed_lessons=completed_lessons,
            total_lessons=course.total_lessons,
            last_active_at=last_active_at,
            enrolled_at=enrollment.enrolled_at,
            reference_ts=reference_ts,
        )

        if completed_lessons >= course.total_lessons:
            completed_course_ids.add(course.id)

        course_skills = sorted(skill.slug for skill in course.skills.all())
        if is_skill_earned(completed_lessons, course.total_lessons):
            earned_skills.update(course_skills)

        prereq_ids = sorted(
            prereq.prerequisite_course_id for prereq in course.prerequisites.all()
        )

        courses_payload.append(
            {
                'id': course.id,
                'title': course.title,
                'skills_taught': course_skills,
                'prerequisites': prereq_ids,
                'enrolled_at': enrollment.enrolled_at.isoformat(),
                'center_at_enrollment': _serialize_center(enrollment.center_at_enrollment),
                'completed_lessons': completed_lessons,
                'total_lessons': course.total_lessons,
                'percent_complete': percent_complete,
                'last_active_at': last_active_at.isoformat() if last_active_at else None,
                'days_inactive': days_inactive,
                'status': status,
            }
        )

    active_days_last_7 = compute_active_days_last_7(student, reference_ts)
    recommended_next = _recommend_next_course(
        enrolled_course_ids=enrolled_course_ids,
        completed_course_ids=completed_course_ids,
        goal_slugs=goal_slugs,
        earned_skill_slugs=earned_skills,
    )

    return {
        'as_of': reference_ts.isoformat(),
        'student': {
            'id': student.id,
            'name': student.name,
            'current_center': _serialize_center(student.current_center),
        },
        'goals': goal_slugs,
        'earned_skills': sorted(earned_skills),
        'active_days_last_7': active_days_last_7,
        'courses': courses_payload,
        'recommended_next': recommended_next,
    }


def _get_student_or_404(student_id: str) -> Student:
    student = (
        Student.objects.select_related('current_center')
        .prefetch_related('enrollments__course', 'enrollments__progress')
        .filter(pk=student_id)
        .first()
    )
    if student is None:
        raise ResourceNotFoundError(f"Student '{student_id}' not found.")
    return student


def list_students(
    coach_id: str | None = None,
    reference_ts: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return student picker summaries, optionally scoped to a coach's center."""
    effective_ts = reference_ts or timezone.now()
    coach = resolve_coach(coach_id)

    students_qs = (
        Student.objects.select_related('current_center')
        .prefetch_related('goals', 'enrollments__course', 'enrollments__progress')
        .order_by('id')
    )
    if coach is not None:
        students_qs = students_qs.filter(current_center=coach.center)

    results: list[dict[str, Any]] = []
    for student in students_qs:
        at_risk_count = 0
        for enrollment in student.enrollments.all():
            progress = getattr(enrollment, 'progress', None)
            completed_lessons = progress.completed_lessons if progress else 0
            last_active_at = progress.last_active_at if progress else None
            status, _ = compute_course_status(
                completed_lessons=completed_lessons,
                total_lessons=enrollment.course.total_lessons,
                last_active_at=last_active_at,
                enrolled_at=enrollment.enrolled_at,
                reference_ts=effective_ts,
            )
            if status == 'at_risk':
                at_risk_count += 1

        results.append(
            {
                'id': student.id,
                'name': student.name,
                'current_center': _serialize_center(student.current_center),
                'goals': sorted(goal.slug for goal in student.goals.all()),
                'has_at_risk_course': at_risk_count > 0,
                'at_risk_count': at_risk_count,
                'active_days_last_7': compute_active_days_last_7(student, effective_ts),
            }
        )

    return results


def get_student_dashboard(
    student_id: str,
    coach_id: str | None = None,
    reference_ts: datetime | None = None,
) -> dict[str, Any]:
    """Return the complete single-screen dashboard payload for a student."""
    effective_ts = reference_ts or timezone.now()
    coach = resolve_coach(coach_id)
    student = _get_student_or_404(student_id)
    assert_coach_can_access_student(coach, student)
    return _build_student_dashboard(student, effective_ts)


def enroll_student(
    student_id: str,
    course_id: str,
    coach_id: str | None = None,
    reference_ts: datetime | None = None,
) -> dict[str, Any]:
    """Enroll a student in an eligible course and return the updated dashboard."""
    effective_ts = reference_ts or timezone.now()
    coach = resolve_coach(coach_id)
    student = _get_student_or_404(student_id)
    assert_coach_can_access_student(coach, student)

    course = (
        Course.objects.prefetch_related('prerequisites__prerequisite_course')
        .filter(pk=course_id)
        .first()
    )
    if course is None:
        raise ResourceNotFoundError(f"Course '{course_id}' not found.")

    with transaction.atomic():
        if Enrollment.objects.filter(student=student, course=course).exists():
            raise DomainValidationError(
                f"Student '{student.id}' is already enrolled in course '{course.id}'."
            )

        enrollments_by_course: dict[str, Enrollment] = {
            e.course_id: e
            for e in Enrollment.objects.select_related('course', 'progress').filter(
                student=student
            )
        }

        missing_prerequisites: list[dict[str, Any]] = []
        for prereq_link in course.prerequisites.all().order_by('prerequisite_course_id'):
            prereq_course = prereq_link.prerequisite_course
            prereq_enrollment = enrollments_by_course.get(prereq_course.id)
            completed_lessons = 0
            if prereq_enrollment is not None:
                progress = getattr(prereq_enrollment, 'progress', None)
                completed_lessons = progress.completed_lessons if progress else 0

            if completed_lessons < prereq_course.total_lessons:
                missing_prerequisites.append(
                    {
                        'id': prereq_course.id,
                        'title': prereq_course.title,
                        'completed_lessons': completed_lessons,
                        'total_lessons': prereq_course.total_lessons,
                    }
                )

        if missing_prerequisites:
            raise PrerequisiteNotMetError(
                'Cannot enroll: prerequisite course(s) are not 100% complete.',
                extra={'missing_prerequisites': missing_prerequisites},
            )

        enrollment = Enrollment.objects.create(
            student=student,
            course=course,
            enrolled_at=effective_ts,
            center_at_enrollment=student.current_center,
        )
        CourseProgress.objects.create(
            enrollment=enrollment,
            completed_lessons=0,
            last_active_at=None,
        )

    student = _get_student_or_404(student_id)
    return _build_student_dashboard(student, effective_ts)


def log_lesson_progress(
    student_id: str,
    course_id: str,
    lessons: int = 1,
    coach_id: str | None = None,
    reference_ts: datetime | None = None,
) -> dict[str, Any]:
    """Log lesson completion for an enrolled course and return the updated dashboard."""
    if lessons < 1:
        raise DomainValidationError("'lessons' must be at least 1.")

    effective_ts = reference_ts or timezone.now()
    coach = resolve_coach(coach_id)
    student = _get_student_or_404(student_id)
    assert_coach_can_access_student(coach, student)

    with transaction.atomic():
        enrollment = (
            Enrollment.objects.select_related('course', 'progress')
            .filter(student=student, course_id=course_id)
            .first()
        )
        if enrollment is None:
            raise ResourceNotFoundError(
                f"Enrollment for student '{student.id}' in course '{course_id}' not found."
            )

        progress = getattr(enrollment, 'progress', None)
        if progress is None:
            progress = CourseProgress.objects.create(
                enrollment=enrollment,
                completed_lessons=0,
                last_active_at=None,
            )

        previous_lessons = progress.completed_lessons
        new_lessons = min(enrollment.course.total_lessons, previous_lessons + lessons)
        actual_increment = new_lessons - previous_lessons

        progress.completed_lessons = new_lessons
        progress.last_active_at = effective_ts
        progress.save(update_fields=['completed_lessons', 'last_active_at'])

        ActivityEvent.objects.create(
            student=student,
            course=enrollment.course,
            activity_date=timezone.localdate(effective_ts),
            lessons_completed=max(1, actual_increment),
            created_at=effective_ts,
        )

    student = _get_student_or_404(student_id)
    return _build_student_dashboard(student, effective_ts)


def transfer_student_center(
    student_id: str,
    center_id: str,
    coach_id: str | None = None,
    reference_ts: datetime | None = None,
) -> dict[str, Any]:
    """Transfer a student to a new center while preserving goals, skills, and progress."""
    effective_ts = reference_ts or timezone.now()
    coach = resolve_coach(coach_id)
    student = _get_student_or_404(student_id)
    assert_coach_can_access_student(coach, student)

    target_center = Center.objects.filter(pk=center_id).first()
    if target_center is None:
        raise ResourceNotFoundError(f"Center '{center_id}' not found.")

    if student.current_center_id == target_center.id:
        raise DomainValidationError(
            f"Student '{student.id}' is already in center '{target_center.id}'."
        )

    with transaction.atomic():
        from_center = student.current_center
        student.current_center = target_center
        student.save(update_fields=['current_center'])

        StudentCenterTransfer.objects.create(
            student=student,
            from_center=from_center,
            to_center=target_center,
            moved_at=effective_ts,
        )

    student = _get_student_or_404(student_id)
    return _build_student_dashboard(student, effective_ts)
