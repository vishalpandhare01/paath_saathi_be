from django.urls import path

from .views import (
    StudentDashboardView,
    StudentEnrollView,
    StudentListView,
    StudentLogLessonView,
    StudentTransferCenterView,
)

urlpatterns = [
    path('students/', StudentListView.as_view(), name='student-list'),
    path(
        'students/<str:student_id>/dashboard/',
        StudentDashboardView.as_view(),
        name='student-dashboard',
    ),
    path(
        'students/<str:student_id>/enroll/',
        StudentEnrollView.as_view(),
        name='student-enroll',
    ),
    path(
        'students/<str:student_id>/courses/<str:course_id>/log-lesson/',
        StudentLogLessonView.as_view(),
        name='student-log-lesson',
    ),
    path(
        'students/<str:student_id>/transfer-center/',
        StudentTransferCenterView.as_view(),
        name='student-transfer-center',
    ),
]
