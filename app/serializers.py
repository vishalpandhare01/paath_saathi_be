from rest_framework import serializers


class EnrollCourseSerializer(serializers.Serializer):
    course_id = serializers.CharField(max_length=32, trim_whitespace=True)


class LogLessonSerializer(serializers.Serializer):
    lessons = serializers.IntegerField(required=False, default=1, min_value=1)


class TransferCenterSerializer(serializers.Serializer):
    center_id = serializers.CharField(max_length=32, trim_whitespace=True)
