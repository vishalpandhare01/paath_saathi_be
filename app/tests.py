from datetime import timedelta

from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from app.models import (
    ActivityEvent,
    Center,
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
from app.services import is_skill_earned


class SchemaConstraintTests(TestCase):
    def test_course_total_lessons_must_be_positive(self) -> None:
        with self.assertRaises(IntegrityError):
            Course.objects.create(id='c_bad', title='Invalid', total_lessons=0)

    def test_course_cannot_be_self_prerequisite(self) -> None:
        course = Course.objects.create(id='c_self', title='Self Ref', total_lessons=5)
        with self.assertRaises(IntegrityError):
            CoursePrerequisite.objects.create(course=course, prerequisite_course=course)

    def test_duplicate_enrollment_rejected_at_db_level(self) -> None:
        center = Center.objects.create(id='hyd', code='hyderabad', name='Hyderabad')
        student = Student.objects.create(id='s_dup', name='Dup', current_center=center)
        course = Course.objects.create(id='c_dup', title='Course', total_lessons=5)
        Enrollment.objects.create(
            student=student,
            course=course,
            center_at_enrollment=center,
        )
        with self.assertRaises(IntegrityError):
            Enrollment.objects.create(
                student=student,
                course=course,
                center_at_enrollment=center,
            )


class UpskillAPITests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        call_command('seed_upskill')

    def test_seed_is_idempotent(self) -> None:
        call_command('seed_upskill')
        self.assertEqual(Center.objects.count(), 2)
        self.assertEqual(Student.objects.count(), 3)
        self.assertEqual(Course.objects.count(), 7)
        self.assertEqual(Enrollment.objects.count(), 6)

    def test_strict_seed_produces_empty_recommendations(self) -> None:
        call_command('seed_upskill', strict_seed=True)
        self.assertEqual(Course.objects.count(), 6)

        as_of = '2026-10-06T12:00:00Z'
        for student_id in ('s1', 's2', 's3'):
            resp = self.client.get(f'/api/students/{student_id}/dashboard/?as_of={as_of}')
            self.assertEqual(resp.status_code, status.HTTP_200_OK)
            self.assertIsNone(resp.data['recommended_next'])

    def test_80_percent_skill_threshold_exact_and_live_log_lesson(self) -> None:
        # Exact boundary check on helper
        self.assertFalse(is_skill_earned(79, 100))
        self.assertTrue(is_skill_earned(80, 100))
        self.assertFalse(is_skill_earned(7, 10))
        self.assertTrue(is_skill_earned(8, 10))

        # s3 has c6 (10 lessons, skills: user-research, product) at 5/10 = 50%
        as_of = '2026-10-06T12:00:00Z'
        initial = self.client.get(f'/api/students/s3/dashboard/?as_of={as_of}')
        self.assertEqual(initial.status_code, status.HTTP_200_OK)
        self.assertEqual(initial.data['earned_skills'], [])

        # Log 2 lessons -> 7/10 = 70% (still unearned)
        step1 = self.client.post(
            f'/api/students/s3/courses/c6/log-lesson/?as_of={as_of}',
            {'lessons': 2},
            format='json',
        )
        self.assertEqual(step1.status_code, status.HTTP_200_OK)
        self.assertEqual(step1.data['courses'][0]['completed_lessons'], 7)
        self.assertEqual(step1.data['earned_skills'], [])

        # Log 1 more lesson -> 8/10 = 80% (skills earned!)
        step2 = self.client.post(
            f'/api/students/s3/courses/c6/log-lesson/?as_of={as_of}',
            {'lessons': 1},
            format='json',
        )
        self.assertEqual(step2.status_code, status.HTTP_200_OK)
        self.assertEqual(step2.data['courses'][0]['completed_lessons'], 8)
        self.assertEqual(step2.data['courses'][0]['percent_complete'], 80.0)
        self.assertEqual(step2.data['earned_skills'], ['product', 'user-research'])

    def test_prerequisite_blocking_and_unlock_on_enroll(self) -> None:
        as_of = '2026-10-06T12:00:00Z'

        # c7 requires c3 (100%). s1 currently has c3 at 4/16 -> blocked with 400
        blocked = self.client.post(
            f'/api/students/s1/enroll/?as_of={as_of}',
            {'course_id': 'c7'},
            format='json',
        )
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(blocked.data['missing_prerequisites'][0]['id'], 'c3')
        self.assertEqual(blocked.data['missing_prerequisites'][0]['completed_lessons'], 4)

        # Duplicate enrollment also returns 400
        dup = self.client.post(
            f'/api/students/s1/enroll/?as_of={as_of}',
            {'course_id': 'c3'},
            format='json',
        )
        self.assertEqual(dup.status_code, status.HTTP_400_BAD_REQUEST)

        # Complete remaining 12 lessons of c3
        completed = self.client.post(
            f'/api/students/s1/courses/c3/log-lesson/?as_of={as_of}',
            {'lessons': 12},
            format='json',
        )
        self.assertEqual(completed.status_code, status.HTTP_200_OK)
        self.assertIsNotNone(completed.data['recommended_next'])
        self.assertEqual(completed.data['recommended_next']['id'], 'c7')
        self.assertEqual(
            completed.data['recommended_next']['matched_goals'],
            ['frontend', 'react'],
        )

        # Now enrolling in c7 succeeds and updates dashboard in one round-trip
        enrolled = self.client.post(
            f'/api/students/s1/enroll/?as_of={as_of}',
            {'course_id': 'c7'},
            format='json',
        )
        self.assertEqual(enrolled.status_code, status.HTTP_201_CREATED)
        course_ids = [c['id'] for c in enrolled.data['courses']]
        self.assertIn('c7', course_ids)
        c7_entry = next(c for c in enrolled.data['courses'] if c['id'] == 'c7')
        self.assertEqual(c7_entry['completed_lessons'], 0)
        self.assertEqual(c7_entry['status'], 'on_track')
        self.assertIsNone(enrolled.data['recommended_next'])

    def test_at_risk_rule_strictly_greater_than_3_days(self) -> None:
        # s3's c6 last_active_at is 2026-10-03T21:10:00+05:30 = 2026-10-03T15:40:00Z
        # Exactly 3 days later -> on_track
        exact_3d = self.client.get('/api/students/s3/dashboard/?as_of=2026-10-06T15:40:00Z')
        self.assertEqual(exact_3d.status_code, status.HTTP_200_OK)
        self.assertEqual(exact_3d.data['courses'][0]['status'], 'on_track')

        # 3 days + 1 second later -> at_risk
        over_3d = self.client.get('/api/students/s3/dashboard/?as_of=2026-10-06T15:40:01Z')
        self.assertEqual(over_3d.status_code, status.HTTP_200_OK)
        self.assertEqual(over_3d.data['courses'][0]['status'], 'at_risk')

        # s2's c4 is 10/10 completed (last_active_at 2026-08-30) -> completed, never at_risk
        # s2's c5 is 3/12 (last_active_at 2026-09-28) -> at_risk at 2026-10-06
        s2_dash = self.client.get('/api/students/s2/dashboard/?as_of=2026-10-06T12:00:00Z')
        self.assertEqual(s2_dash.status_code, status.HTTP_200_OK)
        statuses = {c['id']: c['status'] for c in s2_dash.data['courses']}
        self.assertEqual(statuses['c4'], 'completed')
        self.assertEqual(statuses['c5'], 'at_risk')

    def test_coach_center_isolation_via_query_and_header(self) -> None:
        as_of = '2026-10-06T12:00:00Z'

        # coach1 (Hyderabad) sees s1, s2 only (s2 has at-risk c5)
        hyd_list = self.client.get(f'/api/students/?coach_id=coach1&as_of={as_of}')
        self.assertEqual(hyd_list.status_code, status.HTTP_200_OK)
        self.assertEqual([s['id'] for s in hyd_list.data], ['s1', 's2'])
        at_risk_map = {s['id']: s['has_at_risk_course'] for s in hyd_list.data}
        self.assertFalse(at_risk_map['s1'])
        self.assertTrue(at_risk_map['s2'])

        # coach2 (Bengaluru) via X-Coach-Id header sees s3 only
        blr_list = self.client.get(
            f'/api/students/?as_of={as_of}',
            HTTP_X_COACH_ID='coach2',
        )
        self.assertEqual(blr_list.status_code, status.HTTP_200_OK)
        self.assertEqual([s['id'] for s in blr_list.data], ['s3'])

        # Cross-center dashboard access is forbidden (403)
        forbidden = self.client.get(f'/api/students/s3/dashboard/?coach_id=coach1&as_of={as_of}')
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)

        forbidden_hdr = self.client.get(
            f'/api/students/s1/dashboard/?as_of={as_of}',
            HTTP_X_COACH_ID='coach2',
        )
        self.assertEqual(forbidden_hdr.status_code, status.HTTP_403_FORBIDDEN)

    def test_transfer_center_preserves_goals_skills_and_progress(self) -> None:
        as_of = '2026-10-06T12:00:00Z'
        before = self.client.get(f'/api/students/s1/dashboard/?as_of={as_of}').data

        transfer_resp = self.client.post(
            f'/api/students/s1/transfer-center/?coach_id=coach1&as_of={as_of}',
            {'center_id': 'blr'},
            format='json',
        )
        self.assertEqual(transfer_resp.status_code, status.HTTP_200_OK)
        after = transfer_resp.data

        # Center updated to Bengaluru
        self.assertEqual(after['student']['current_center']['id'], 'blr')

        # Goals, earned skills, and course progress preserved identically
        self.assertEqual(after['goals'], before['goals'])
        self.assertEqual(after['earned_skills'], before['earned_skills'])
        self.assertEqual(
            [(c['id'], c['completed_lessons']) for c in after['courses']],
            [(c['id'], c['completed_lessons']) for c in before['courses']],
        )
        # Historical enrollment center attribution preserved as Hyderabad
        self.assertEqual(after['courses'][0]['center_at_enrollment']['id'], 'hyd')

        # Audit log created
        latest_transfer = StudentCenterTransfer.objects.filter(student_id='s1').first()
        self.assertIsNotNone(latest_transfer)
        self.assertEqual(latest_transfer.from_center_id, 'hyd')
        self.assertEqual(latest_transfer.to_center_id, 'blr')

        # Coach isolation updates immediately
        self.assertEqual(
            self.client.get(f'/api/students/s1/dashboard/?coach_id=coach1').status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get(f'/api/students/s1/dashboard/?coach_id=coach2').status_code,
            status.HTTP_200_OK,
        )

    def test_active_days_last_7_counts_distinct_dates_across_sources(self) -> None:
        # s1 has seeded activity on 2026-10-04 (c2) and 2026-10-05 (c3), plus 2026-09-14 (outside 7d)
        dash = self.client.get('/api/students/s1/dashboard/?as_of=2026-10-06T12:00:00Z')
        self.assertEqual(dash.status_code, status.HTTP_200_OK)
        self.assertEqual(dash.data['active_days_last_7'], 2)

        # Log 2 lessons on the same day (2026-10-06) -> should count as +1 distinct day (total 3)
        self.client.post(
            '/api/students/s1/courses/c3/log-lesson/?as_of=2026-10-06T09:00:00Z',
            {'lessons': 1},
            format='json',
        )
        dash_same_day = self.client.post(
            '/api/students/s1/courses/c2/log-lesson/?as_of=2026-10-06T11:00:00Z',
            {'lessons': 1},
            format='json',
        )
        self.assertEqual(dash_same_day.data['active_days_last_7'], 3)

        # ActivityEvent outside 7-day window (2026-09-29 vs 2026-10-06) is excluded
        student = Student.objects.get(pk='s1')
        course = Course.objects.get(pk='c3')
        ActivityEvent.objects.create(
            student=student,
            course=course,
            activity_date=timezone.datetime(2026, 9, 29).date(),
            lessons_completed=1,
        )
        dash_check = self.client.get('/api/students/s1/dashboard/?as_of=2026-10-06T12:00:00Z')
        self.assertEqual(dash_check.data['active_days_last_7'], 3)

    def test_recommendation_ranking_prioritizes_unearned_goals_then_lowest_id(self) -> None:
        # Create an extra eligible course teaching an already-earned skill ('frontend')
        # with a lower ID ('c0') than 'c7' (which teaches unearned 'react').
        frontend = Skill.objects.get(slug='frontend')
        c0 = Course.objects.create(id='c0', title='CSS Grid Lab', total_lessons=4)
        CourseSkill.objects.create(course=c0, skill=frontend)

        # Complete c3 so c7 becomes eligible too
        as_of = '2026-10-06T12:00:00Z'
        self.client.post(
            f'/api/students/s1/courses/c3/log-lesson/?as_of={as_of}',
            {'lessons': 12},
            format='json',
        )

        # Now c3 is 100%, so 'react' IS earned! Wait: test before c3 is 80%:
        # Reset c3 progress to 4/16 and add c8 requiring nothing teaching unearned 'react'
        c3_progress = CourseProgress.objects.get(
            enrollment__student_id='s1', enrollment__course_id='c3'
        )
        c3_progress.completed_lessons = 4
        c3_progress.save()

        react = Skill.objects.get(slug='react')
        c8 = Course.objects.create(id='c8', title='React Hooks Deep Dive', total_lessons=6)
        CourseSkill.objects.create(course=c8, skill=react)

        # c0 teaches earned 'frontend'; c8 teaches unearned 'react' -> c8 wins despite higher ID
        dash1 = self.client.get(f'/api/students/s1/dashboard/?as_of={as_of}')
        self.assertEqual(dash1.data['recommended_next']['id'], 'c8')

        # Enroll in c8 and complete it so both 'react' and 'frontend' are earned,
        # and add c9 teaching only 'react' -> tie between c0 and c9 (0 unearned, 1 matched) -> c0 wins
        self.client.post(f'/api/students/s1/enroll/?as_of={as_of}', {'course_id': 'c8'}, format='json')
        self.client.post(
            f'/api/students/s1/courses/c8/log-lesson/?as_of={as_of}',
            {'lessons': 6},
            format='json',
        )
        c9 = Course.objects.create(id='c9', title='React Testing', total_lessons=5)
        CourseSkill.objects.create(course=c9, skill=react)

        dash2 = self.client.get(f'/api/students/s1/dashboard/?as_of={as_of}')
        self.assertEqual(dash2.data['recommended_next']['id'], 'c0')

    def test_cors_preflight_allows_x_coach_id_header(self) -> None:
        resp = self.client.options(
            '/api/students/',
            HTTP_ORIGIN='http://localhost:3000',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET',
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS='content-type,x-coach-id',
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp['Access-Control-Allow-Origin'], 'http://localhost:3000')
        self.assertIn('x-coach-id', resp['Access-Control-Allow-Headers'].lower())
