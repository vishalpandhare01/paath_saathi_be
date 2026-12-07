from django.contrib import admin

from .models import (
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

admin.site.register(Skill)
admin.site.register(Course)
admin.site.register(CourseSkill)
admin.site.register(CoursePrerequisite)
admin.site.register(Center)
admin.site.register(Coach)
admin.site.register(Student)
admin.site.register(StudentCenterTransfer)
admin.site.register(StudentGoal)
admin.site.register(Enrollment)
admin.site.register(CourseProgress)
admin.site.register(ActivityEvent)
