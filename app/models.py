from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class Skill(models.Model):
    """Canonical skill taught by courses and targeted by learner goals."""

    slug = models.SlugField(max_length=100, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ['slug']

    def __str__(self) -> str:
        return self.slug


class Course(models.Model):
    """Organization-wide learning course with a fixed lesson count."""

    id = models.CharField(max_length=32, primary_key=True)
    title = models.CharField(max_length=200)
    total_lessons = models.PositiveIntegerField()
    skills = models.ManyToManyField(Skill, through='CourseSkill', related_name='courses')

    class Meta:
        ordering = ['id']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(total_lessons__gt=0),
                name='course_total_lessons_gt_0',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.id}: {self.title}'


class CourseSkill(models.Model):
    """Explicit join table mapping courses to the skills they teach."""

    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name='course_skills',
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name='course_skills',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['course', 'skill'],
                name='unique_course_skill',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.course_id} -> {self.skill.slug}'


class CoursePrerequisite(models.Model):
    """Explicit self-referential join table defining prerequisite courses."""

    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name='prerequisites',
    )
    prerequisite_course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name='required_for',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['course', 'prerequisite_course'],
                name='unique_course_prerequisite',
            ),
            models.CheckConstraint(
                condition=~models.Q(course=models.F('prerequisite_course')),
                name='prevent_self_prerequisite',
            ),
        ]

    def clean(self) -> None:
        if self.course_id and self.course_id == self.prerequisite_course_id:
            raise ValidationError('A course cannot be a prerequisite of itself.')

    def __str__(self) -> str:
        return f'{self.course_id} requires {self.prerequisite_course_id}'


class Center(models.Model):
    """Physical or operational learning center."""

    id = models.CharField(max_length=32, primary_key=True)
    name = models.CharField(max_length=120)
    code = models.SlugField(max_length=64, unique=True)

    class Meta:
        ordering = ['name']

    def __str__(self) -> str:
        return f'{self.name} ({self.code})'


class Coach(models.Model):
    """Coach scoped strictly to a single center."""

    id = models.CharField(max_length=32, primary_key=True)
    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    center = models.ForeignKey(
        Center,
        on_delete=models.PROTECT,
        related_name='coaches',
    )

    class Meta:
        ordering = ['id']

    def __str__(self) -> str:
        return f'{self.name} [{self.center.code}]'


class Student(models.Model):
    """Learner enrolled at a current center with portable goals and progress."""

    id = models.CharField(max_length=32, primary_key=True)
    name = models.CharField(max_length=150)
    current_center = models.ForeignKey(
        Center,
        on_delete=models.PROTECT,
        related_name='students',
    )
    goals = models.ManyToManyField(
        Skill,
        through='StudentGoal',
        related_name='goal_students',
    )

    class Meta:
        ordering = ['id']

    def __str__(self) -> str:
        return f'{self.id}: {self.name}'


class StudentCenterTransfer(models.Model):
    """Audit log recording learner mobility between centers."""

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name='center_transfers',
    )
    from_center = models.ForeignKey(
        Center,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='outgoing_transfers',
    )
    to_center = models.ForeignKey(
        Center,
        on_delete=models.PROTECT,
        related_name='incoming_transfers',
    )
    moved_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-moved_at', '-id']
        indexes = [
            models.Index(
                fields=['student', '-moved_at'],
                name='idx_transfer_student_moved',
            ),
        ]

    def __str__(self) -> str:
        origin = self.from_center_id or 'onboarding'
        return f'{self.student_id}: {origin} -> {self.to_center_id}'


class StudentGoal(models.Model):
    """Explicit join table mapping students to their target skill goals."""

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name='student_goals',
    )
    skill = models.ForeignKey(
        Skill,
        on_delete=models.CASCADE,
        related_name='student_goals',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['student', 'skill'],
                name='unique_student_goal',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.student_id} goal: {self.skill.slug}'


class Enrollment(models.Model):
    """Course enrollment record preserving center attribution at enrollment time."""

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name='enrollments',
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name='enrollments',
    )
    enrolled_at = models.DateTimeField(default=timezone.now)
    center_at_enrollment = models.ForeignKey(
        Center,
        on_delete=models.PROTECT,
        related_name='enrollments',
    )

    class Meta:
        ordering = ['enrolled_at', 'course_id']
        constraints = [
            models.UniqueConstraint(
                fields=['student', 'course'],
                name='unique_student_course_enrollment',
            ),
        ]
        indexes = [
            models.Index(
                fields=['student', 'course'],
                name='idx_enrollment_student_course',
            ),
            models.Index(
                fields=['center_at_enrollment'],
                name='idx_enrollment_center',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.student_id} -> {self.course_id}'


class CourseProgress(models.Model):
    """Per-enrollment progress state tracking completed lessons and last activity."""

    enrollment = models.OneToOneField(
        Enrollment,
        on_delete=models.CASCADE,
        related_name='progress',
    )
    completed_lessons = models.PositiveIntegerField(default=0)
    last_active_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['last_active_at'], name='idx_progress_last_active'),
        ]

    def clean(self) -> None:
        if self.enrollment_id and self.completed_lessons > self.enrollment.course.total_lessons:
            raise ValidationError(
                'completed_lessons cannot exceed course total_lessons.'
            )

    def __str__(self) -> str:
        return f'{self.enrollment}: {self.completed_lessons} lessons'


class ActivityEvent(models.Model):
    """Normalized daily activity log for accurate 7-day active-day counts."""

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name='activity_events',
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name='activity_events',
    )
    activity_date = models.DateField()
    lessons_completed = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-activity_date', '-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(lessons_completed__gt=0),
                name='activity_lessons_gt_0',
            ),
        ]
        indexes = [
            models.Index(
                fields=['student', 'activity_date'],
                name='idx_activity_student_date',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.student_id} {self.course_id} on {self.activity_date}'
