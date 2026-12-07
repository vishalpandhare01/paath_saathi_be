from typing import Any

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import (
    EnrollCourseSerializer,
    LogLessonSerializer,
    TransferCenterSerializer,
)
from .services import (
    ServiceError,
    enroll_student,
    get_student_dashboard,
    list_students,
    log_lesson_progress,
    parse_reference_timestamp,
    transfer_student_center,
)


def _extract_coach_id(request: Request) -> str | None:
    return request.query_params.get('coach_id') or request.headers.get('X-Coach-Id')


def _handle_service_error(exc: ServiceError) -> Response:
    return Response(exc.to_payload(), status=exc.status_code)


class StudentListView(APIView):
    """GET /api/students/ — student picker with optional coach center-scoping."""

    def get(self, request: Request) -> Response:
        try:
            reference_ts = parse_reference_timestamp(request.query_params.get('as_of'))
            coach_id = _extract_coach_id(request)
            payload = list_students(coach_id=coach_id, reference_ts=reference_ts)
            return Response(payload, status=status.HTTP_200_OK)
        except ServiceError as exc:
            return _handle_service_error(exc)


class StudentDashboardView(APIView):
    """GET /api/students/<id>/dashboard/ — single-screen learner/coach dashboard."""

    def get(self, request: Request, student_id: str) -> Response:
        try:
            reference_ts = parse_reference_timestamp(request.query_params.get('as_of'))
            coach_id = _extract_coach_id(request)
            payload = get_student_dashboard(
                student_id=student_id,
                coach_id=coach_id,
                reference_ts=reference_ts,
            )
            return Response(payload, status=status.HTTP_200_OK)
        except ServiceError as exc:
            return _handle_service_error(exc)


class StudentEnrollView(APIView):
    """POST /api/students/<id>/enroll/ — enroll in an eligible course."""

    def post(self, request: Request, student_id: str) -> Response:
        serializer = EnrollCourseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated: dict[str, Any] = serializer.validated_data

        try:
            reference_ts = parse_reference_timestamp(request.query_params.get('as_of'))
            coach_id = _extract_coach_id(request)
            payload = enroll_student(
                student_id=student_id,
                course_id=validated['course_id'],
                coach_id=coach_id,
                reference_ts=reference_ts,
            )
            return Response(payload, status=status.HTTP_201_CREATED)
        except ServiceError as exc:
            return _handle_service_error(exc)


class StudentLogLessonView(APIView):
    """POST /api/students/<id>/courses/<course_id>/log-lesson/ — increment lesson progress."""

    def post(self, request: Request, student_id: str, course_id: str) -> Response:
        serializer = LogLessonSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated: dict[str, Any] = serializer.validated_data

        try:
            reference_ts = parse_reference_timestamp(request.query_params.get('as_of'))
            coach_id = _extract_coach_id(request)
            payload = log_lesson_progress(
                student_id=student_id,
                course_id=course_id,
                lessons=validated['lessons'],
                coach_id=coach_id,
                reference_ts=reference_ts,
            )
            return Response(payload, status=status.HTTP_200_OK)
        except ServiceError as exc:
            return _handle_service_error(exc)


class StudentTransferCenterView(APIView):
    """POST /api/students/<id>/transfer-center/ — transfer student between centers."""

    def post(self, request: Request, student_id: str) -> Response:
        serializer = TransferCenterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated: dict[str, Any] = serializer.validated_data

        try:
            reference_ts = parse_reference_timestamp(request.query_params.get('as_of'))
            coach_id = _extract_coach_id(request)
            payload = transfer_student_center(
                student_id=student_id,
                center_id=validated['center_id'],
                coach_id=coach_id,
                reference_ts=reference_ts,
            )
            return Response(payload, status=status.HTTP_200_OK)
        except ServiceError as exc:
            return _handle_service_error(exc)
