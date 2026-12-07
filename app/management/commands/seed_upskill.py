from datetime import datetime

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from app.models import (
    ActivityEvent,
    Center,
    Coach,
    Course,
    CoursePrerequisite,
    CourseProgress,
    CourseSkill,
    Enrollment,
    Skill,
    Student,
    StudentCenterTransfer,
    StudentGoal,
)

CENTERS = [
    {'id': 'hyd', 'code': 'hyderabad', 'name': 'Hyderabad'},
    {'id': 'blr', 'code': 'bengaluru', 'name': 'Bengaluru'},
]

COACHES = [
    {
        'id': 'coach1',
        'name': 'Ananya Verma',
        'email': 'ananya.verma@upskill.internal',
        'center_id': 'hyd',
    },
    {
        'id': 'coach2',
        'name': 'Vikram Rao',
        'email': 'vikram.rao@upskill.internal',
        'center_id': 'blr',
    },
]

SKILLS = [
    ('html', 'HTML'),
    ('css', 'CSS'),
    ('frontend', 'Frontend'),
    ('javascript', 'JavaScript'),
    ('react', 'React'),
    ('sql', 'SQL'),
    ('data', 'Data'),
    ('dashboards', 'Dashboards'),
    ('user-research', 'User Research'),
    ('product', 'Product'),
]

BASE_COURSES = [
    {
        'id': 'c1',
        'title': 'Web Foundations',
        'total_lessons': 12,
        'skills': ['html', 'css', 'frontend'],
        'prerequisites': [],
    },
    {
        'id': 'c2',
        'title': 'JavaScript Essentials',
        'total_lessons': 12,
        'skills': ['javascript', 'frontend'],
        'prerequisites': ['c1'],
    },
    {
        'id': 'c3',
        'title': 'React Basics',
        'total_lessons': 16,
        'skills': ['react', 'frontend'],
        'prerequisites': ['c2'],
    },
    {
        'id': 'c4',
        'title': 'SQL Fundamentals',
        'total_lessons': 10,
        'skills': ['sql', 'data'],
        'prerequisites': [],
    },
    {
        'id': 'c5',
        'title': 'Building Dashboards',
        'total_lessons': 12,
        'skills': ['dashboards', 'sql'],
        'prerequisites': ['c4'],
    },
    {
        'id': 'c6',
        'title': 'User Research 101',
        'total_lessons': 10,
        'skills': ['user-research', 'product'],
        'prerequisites': [],
    },
]

FOLLOW_UP_COURSE = {
    'id': 'c7',
    'title': 'Advanced React Patterns',
    'total_lessons': 10,
    'skills': ['react', 'frontend'],
    'prerequisites': ['c3'],
}

STUDENTS = [
    {
        'id': 's1',
        'name': 'Aisha Rahman',
        'center_id': 'hyd',
        'goals': ['react', 'frontend'],
    },
    {
        'id': 's2',
        'name': 'Rohan Mehta',
        'center_id': 'hyd',
        'goals': ['sql', 'dashboards'],
    },
    {
        'id': 's3',
        'name': 'Priya Nair',
        'center_id': 'blr',
        'goals': ['product', 'user-research'],
    },
]

ENROLLMENTS = [
    {
        'student_id': 's1',
        'course_id': 'c1',
        'enrolled_at': '2026-08-12T09:00:00+05:30',
        'completed_lessons': 12,
        'last_active_at': '2026-09-14T18:00:00+05:30',
    },
    {
        'student_id': 's1',
        'course_id': 'c2',
        'enrolled_at': '2026-08-28T09:00:00+05:30',
        'completed_lessons': 10,
        'last_active_at': '2026-10-04T20:15:00+05:30',
    },
    {
        'student_id': 's1',
        'course_id': 'c3',
        'enrolled_at': '2026-09-15T09:00:00+05:30',
        'completed_lessons': 4,
        'last_active_at': '2026-10-05T12:00:00+05:30',
    },
    {
        'student_id': 's2',
        'course_id': 'c4',
        'enrolled_at': '2026-07-20T10:00:00+05:30',
        'completed_lessons': 10,
        'last_active_at': '2026-08-30T17:00:00+05:30',
    },
    {
        'student_id': 's2',
        'course_id': 'c5',
        'enrolled_at': '2026-09-01T10:00:00+05:30',
        'completed_lessons': 3,
        'last_active_at': '2026-09-28T16:40:00+05:30',
    },
    {
        'student_id': 's3',
        'course_id': 'c6',
        'enrolled_at': '2026-09-10T11:00:00+05:30',
        'completed_lessons': 5,
        'last_active_at': '2026-10-03T21:10:00+05:30',
    },
]


def _parse_ts(raw: str) -> datetime:
    parsed = parse_datetime(raw)
    assert parsed is not None
    return parsed


class Command(BaseCommand):
    help = 'Idempotently seed the Upskill dashboard database.'

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            '--strict-seed',
            action='store_true',
            help='Load only c1-c6 (omitting c7) to demonstrate empty recommendations.',
        )

    @transaction.atomic
    def handle(self, *args, **options) -> None:
        strict_seed: bool = options['strict_seed']

        centers_by_id: dict[str, Center] = {}
        for item in CENTERS:
            center, _ = Center.objects.update_or_create(
                id=item['id'],
                defaults={'code': item['code'], 'name': item['name']},
            )
            centers_by_id[center.id] = center

        for item in COACHES:
            Coach.objects.update_or_create(
                id=item['id'],
                defaults={
                    'name': item['name'],
                    'email': item['email'],
                    'center': centers_by_id[item['center_id']],
                },
            )

        skills_by_slug: dict[str, Skill] = {}
        for slug, name in SKILLS:
            skill, _ = Skill.objects.update_or_create(
                slug=slug,
                defaults={'name': name},
            )
            skills_by_slug[slug] = skill

        course_defs = list(BASE_COURSES)
        if not strict_seed:
            course_defs.append(FOLLOW_UP_COURSE)
        else:
            existing_c7 = Course.objects.filter(id=FOLLOW_UP_COURSE['id']).first()
            if existing_c7 and not Enrollment.objects.filter(course=existing_c7).exists():
                existing_c7.delete()

        courses_by_id: dict[str, Course] = {}
        for item in course_defs:
            course, _ = Course.objects.update_or_create(
                id=item['id'],
                defaults={
                    'title': item['title'],
                    'total_lessons': item['total_lessons'],
                },
            )
            courses_by_id[course.id] = course

        for item in course_defs:
            course = courses_by_id[item['id']]
            desired_skill_slugs = set(item['skills'])
            CourseSkill.objects.filter(course=course).exclude(
                skill__slug__in=desired_skill_slugs
            ).delete()
            for slug in item['skills']:
                CourseSkill.objects.get_or_create(
                    course=course,
                    skill=skills_by_slug[slug],
                )

            desired_prereq_ids = set(item['prerequisites'])
            CoursePrerequisite.objects.filter(course=course).exclude(
                prerequisite_course_id__in=desired_prereq_ids
            ).delete()
            for prereq_id in item['prerequisites']:
                CoursePrerequisite.objects.get_or_create(
                    course=course,
                    prerequisite_course=courses_by_id[prereq_id],
                )

        students_by_id: dict[str, Student] = {}
        for item in STUDENTS:
            student, created = Student.objects.update_or_create(
                id=item['id'],
                defaults={
                    'name': item['name'],
                    'current_center': centers_by_id[item['center_id']],
                },
            )
            students_by_id[student.id] = student

            if created or not StudentCenterTransfer.objects.filter(student=student).exists():
                StudentCenterTransfer.objects.create(
                    student=student,
                    from_center=None,
                    to_center=centers_by_id[item['center_id']],
                    moved_at=_parse_ts('2026-07-01T09:00:00+05:30'),
                )

            desired_goals = set(item['goals'])
            StudentGoal.objects.filter(student=student).exclude(
                skill__slug__in=desired_goals
            ).delete()
            for slug in item['goals']:
                StudentGoal.objects.get_or_create(
                    student=student,
                    skill=skills_by_slug[slug],
                )

        for item in ENROLLMENTS:
            student = students_by_id[item['student_id']]
            course = courses_by_id[item['course_id']]
            enrolled_at = _parse_ts(item['enrolled_at'])
            last_active_at = _parse_ts(item['last_active_at'])

            enrollment, _ = Enrollment.objects.update_or_create(
                student=student,
                course=course,
                defaults={
                    'enrolled_at': enrolled_at,
                    'center_at_enrollment': student.current_center,
                },
            )
            CourseProgress.objects.update_or_create(
                enrollment=enrollment,
                defaults={
                    'completed_lessons': item['completed_lessons'],
                    'last_active_at': last_active_at,
                },
            )

            activity_date = timezone.localdate(last_active_at)
            ActivityEvent.objects.get_or_create(
                student=student,
                course=course,
                activity_date=activity_date,
                defaults={
                    'lessons_completed': item['completed_lessons'],
                    'created_at': last_active_at,
                },
            )

        mode = 'strict (c1-c6)' if strict_seed else 'full (c1-c7)'
        self.stdout.write(
            self.style.SUCCESS(
                f'Successfully seeded Upskill data in {mode} mode: '
                f'{len(CENTERS)} centers, {len(COACHES)} coaches, '
                f'{len(STUDENTS)} students, {len(course_defs)} courses, '
                f'{len(ENROLLMENTS)} enrollments.'
            )
        )
