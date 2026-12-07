# Upskill — Internal Learning Dashboard Backend

A focused Django + Django REST Framework (DRF) backend for **Upskill**, a single-screen internal learning dashboard for coaches and learners across multiple training centers.

The system enforces a normalized 3NF relational schema (SQLite by default, PostgreSQL-ready via `.env`), isolates domain rules inside a clean `app/services.py` layer, and provides deterministic time-travel testing via `?as_of=YYYY-MM-DDTHH:MM:SSZ`.

---

## 1. Setup & Run Instructions

All commands below should be run from the `paath_saathi_be/` directory.

```bash
cd paath_saathi_be

# 1. Activate the virtual environment (or create one and install requirements.txt)
source .venv/bin/activate
# pip install -r requirements.txt

# 2. Apply database migrations
python manage.py migrate

# 3. Seed the initial dataset (centers, coaches, s1-s3, c1-c7)
python manage.py seed_upskill

# Optional: load only c1-c6 to demonstrate empty recommendation state
# python manage.py seed_upskill --strict-seed

# 4. Run the development server
python manage.py runserver 8000

# 5. Run the automated test suite
python manage.py test app -v 2
```

### Quick API Verification

```bash
# List Hyderabad students scoped to coach1 (Ananya Verma)
curl "http://127.0.0.1:8000/api/students/?coach_id=coach1&as_of=2026-10-06T12:00:00Z"

# Or using the X-Coach-Id header (Bengaluru coach2: Vikram Rao)
curl -H "X-Coach-Id: coach2" "http://127.0.0.1:8000/api/students/?as_of=2026-10-06T12:00:00Z"

# Single-screen dashboard for Aisha Rahman (s1)
curl "http://127.0.0.1:8000/api/students/s1/dashboard/?as_of=2026-10-06T12:00:00Z"

# Log lesson progress (crosses 80% threshold live or unlocks prerequisite courses)
curl -X POST "http://127.0.0.1:8000/api/students/s3/courses/c6/log-lesson/?as_of=2026-10-06T12:00:00Z" \
  -H "Content-Type: application/json" \
  -d '{"lessons": 3}'

# Attempt enrollment (returns 400 with missing_prerequisites if prerequisites < 100%)
curl -X POST "http://127.0.0.1:8000/api/students/s1/enroll/?as_of=2026-10-06T12:00:00Z" \
  -H "Content-Type: application/json" \
  -d '{"course_id": "c7"}'

# Transfer a learner between centers while preserving goals, skills, and progress
curl -X POST "http://127.0.0.1:8000/api/students/s1/transfer-center/?coach_id=coach1&as_of=2026-10-06T12:00:00Z" \
  -H "Content-Type: application/json" \
  -d '{"center_id": "blr"}'
```

---

## 2. API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/students/` | Student picker list with `has_at_risk_course`, `at_risk_count`, and `active_days_last_7`. Supports `?coach_id=` or `X-Coach-Id` for center isolation and optional `?as_of=`. |
| `GET` | `/api/students/<id>/dashboard/` | Single-screen dashboard payload: student info + `current_center`, `goals`, `earned_skills` (>= 80% courses), `active_days_last_7`, `courses` (`completed` / `on_track` / `at_risk`), and `recommended_next`. |
| `POST` | `/api/students/<id>/enroll/` | Validates duplicate enrollment and 100% prerequisite completion, creates `Enrollment` + initial `CourseProgress`, and returns the updated dashboard payload. |
| `POST` | `/api/students/<id>/courses/<course_id>/log-lesson/` | Increments `completed_lessons` (capped at `total_lessons`), updates `last_active_at`, writes an `ActivityEvent` for the reference date, and returns the updated dashboard. |
| `POST` | `/api/students/<id>/transfer-center/` | Moves `student.current_center` to `center_id`, logs a `StudentCenterTransfer` audit record, and preserves all goals, skills, and enrollments. |

### Domain Rules Summary (`app/services.py`)

- **Earned Skill Rule:** `completed_lessons * 100 >= 80 * total_lessons` (exact integer comparison avoids floating-point rounding drift).
- **Course Eligibility Rule:** All prerequisite courses must have `completed_lessons == total_lessons` for that student, and the student must not already be enrolled.
- **Recommendation Ranking:** Among eligible, un-enrolled courses teaching at least one of the student's goal skills, rank by `(-unearned_goal_skills_count, -matched_goal_skills_count, course.id)`. If none match (e.g. `--strict-seed`), `recommended_next` is `null`.
- **At-Risk Rule:** Incomplete enrollments (`completed_lessons < total_lessons`) are marked `at_risk` when `reference_ts - (last_active_at or enrolled_at) > 3 days`. Completed courses are always `completed`.
- **Active Days (Last 7 Days):** Counts distinct calendar dates in `[reference_date - 6 days, reference_date]` across `ActivityEvent.activity_date` and `CourseProgress.last_active_at`.

---

## 3. Entity-Relationship Diagram (3NF)

```mermaid
erDiagram
    SKILL ||--o{ COURSE_SKILL : "taught_in"
    COURSE ||--o{ COURSE_SKILL : "teaches"
    COURSE ||--o{ COURSE_PREREQUISITE : "requires"
    COURSE ||--o{ COURSE_PREREQUISITE : "prerequisite_for"

    CENTER ||--o{ COACH : "employs"
    CENTER ||--o{ STUDENT : "currently_hosts"
    CENTER ||--o{ ENROLLMENT : "center_at_enrollment"
    CENTER ||--o{ STUDENT_CENTER_TRANSFER : "from_center"
    CENTER ||--o{ STUDENT_CENTER_TRANSFER : "to_center"

    STUDENT ||--o{ STUDENT_GOAL : "targets"
    SKILL ||--o{ STUDENT_GOAL : "targeted_by"
    STUDENT ||--o{ STUDENT_CENTER_TRANSFER : "transfers"
    STUDENT ||--o{ ENROLLMENT : "enrolled_in"
    COURSE ||--o{ ENROLLMENT : "has_enrollments"
    ENROLLMENT ||--|| COURSE_PROGRESS : "tracks"
    STUDENT ||--o{ ACTIVITY_EVENT : "logs"
    COURSE ||--o{ ACTIVITY_EVENT : "activity_for"

    SKILL {
        bigint id PK
        slug slug UK
        string name
    }
    COURSE {
        string id PK
        string title
        int total_lessons "CHECK > 0"
    }
    COURSE_SKILL {
        bigint id PK
        string course_id FK
        bigint skill_id FK
    }
    COURSE_PREREQUISITE {
        bigint id PK
        string course_id FK
        string prerequisite_course_id FK
    }
    CENTER {
        string id PK
        string name
        slug code UK
    }
    COACH {
        string id PK
        string name
        string email UK
        string center_id FK
    }
    STUDENT {
        string id PK
        string name
        string current_center_id FK
    }
    STUDENT_CENTER_TRANSFER {
        bigint id PK
        string student_id FK
        string from_center_id FK "NULLABLE"
        string to_center_id FK
        datetime moved_at
    }
    STUDENT_GOAL {
        bigint id PK
        string student_id FK
        bigint skill_id FK
    }
    ENROLLMENT {
        bigint id PK
        string student_id FK
        string course_id FK
        datetime enrolled_at
        string center_at_enrollment_id FK
    }
    COURSE_PROGRESS {
        bigint id PK
        bigint enrollment_id PK_FK "OneToOne"
        int completed_lessons
        datetime last_active_at "NULLABLE"
    }
    ACTIVITY_EVENT {
        bigint id PK
        string student_id FK
        string course_id FK
        date activity_date
        int lessons_completed "CHECK > 0"
        datetime created_at
    }
```

---

## 4. Table-by-Table Documentation

### Organization-Wide Shared Tables

| Table (`Model`) | Primary Key | Foreign Keys | Constraints & Indexes | Purpose |
| --- | --- | --- | --- | --- |
| `app_skill` (`Skill`) | `id` (`BigAutoField`) | — | `slug` `UNIQUE` | Canonical skill taxonomy shared across all centers. |
| `app_course` (`Course`) | `id` (`CharField(32)`) | — | `CHECK (total_lessons > 0)` | Canonical courses (e.g., `c1`–`c7`) shared organization-wide. |
| `app_courseskill` (`CourseSkill`) | `id` (`BigAutoField`) | `course_id -> app_course(id)` (`CASCADE`), `skill_id -> app_skill(id)` (`CASCADE`) | `UNIQUE (course_id, skill_id)` | Normalized M2M join mapping courses to skills taught. |
| `app_courseprerequisite` (`CoursePrerequisite`) | `id` (`BigAutoField`) | `course_id -> app_course(id)` (`CASCADE`), `prerequisite_course_id -> app_course(id)` (`CASCADE`) | `UNIQUE (course_id, prerequisite_course_id)`, `CHECK (course_id <> prerequisite_course_id)` | Normalized DAG edges defining course prerequisites. |

### Multi-Center & Per-Learner Tables

| Table (`Model`) | Primary Key | Foreign Keys | Constraints & Indexes | Purpose |
| --- | --- | --- | --- | --- |
| `app_center` (`Center`) | `id` (`CharField(32)`) | — | `code` `UNIQUE` | Operational training centers (`hyd`, `blr`). |
| `app_coach` (`Coach`) | `id` (`CharField(32)`) | `center_id -> app_center(id)` (`PROTECT`) | `email` `UNIQUE` | Center-scoped coaches (`coach1`, `coach2`). |
| `app_student` (`Student`) | `id` (`CharField(32)`) | `current_center_id -> app_center(id)` (`PROTECT`) | — | Learners with a mutable `current_center` pointer. |
| `app_studentcentertransfer` (`StudentCenterTransfer`) | `id` (`BigAutoField`) | `student_id -> app_student(id)` (`CASCADE`), `from_center_id -> app_center(id)` (`PROTECT`, nullable), `to_center_id -> app_center(id)` (`PROTECT`) | `INDEX (student_id, -moved_at)` | Immutable audit trail of center onboarding and transfers. |
| `app_studentgoal` (`StudentGoal`) | `id` (`BigAutoField`) | `student_id -> app_student(id)` (`CASCADE`), `skill_id -> app_skill(id)` (`CASCADE`) | `UNIQUE (student_id, skill_id)` | Normalized learner skill goals (survive center transfers). |
| `app_enrollment` (`Enrollment`) | `id` (`BigAutoField`) | `student_id -> app_student(id)` (`CASCADE`), `course_id -> app_course(id)` (`PROTECT`), `center_at_enrollment_id -> app_center(id)` (`PROTECT`) | `UNIQUE (student_id, course_id)`, `INDEX (student_id, course_id)`, `INDEX (center_at_enrollment_id)` | Course enrollments with historical center attribution. |
| `app_courseprogress` (`CourseProgress`) | `id` (`BigAutoField`) | `enrollment_id -> app_enrollment(id)` (`OneToOneField`, `CASCADE`) | `INDEX (last_active_at)`, model `clean()` validates `completed_lessons <= course.total_lessons` | Current completion count and recency timestamp per enrollment. |
| `app_activityevent` (`ActivityEvent`) | `id` (`BigAutoField`) | `student_id -> app_student(id)` (`CASCADE`), `course_id -> app_course(id)` (`CASCADE`) | `CHECK (lessons_completed > 0)`, `INDEX (student_id, activity_date)` | Append-only daily activity log powering accurate 7-day active-day counts. |

---

## 5. Multi-Center Architecture: Shared vs. Per-Center

Upskill separates **curriculum ontology** from **center operations and learner ownership**:

1. **Shared Across Organization (`Skill`, `Course`, `CourseSkill`, `CoursePrerequisite`):**
   - Curriculum definitions are global so that `"React Basics"` (`c3`) and skill `"react"` mean the exact same thing in Hyderabad and Bengaluru.
   - Earned skills and prerequisite eligibility remain 100% consistent when learners collaborate across centers or relocate.
2. **Center-Scoped Operations (`Center`, `Coach`, `Student.current_center`):**
   - Each `Coach` belongs to exactly one `Center`.
   - When `?coach_id=` or `X-Coach-Id` is supplied, `services.py` restricts `GET /api/students/` to `Student.objects.filter(current_center=coach.center)` and raises `403 Forbidden` (`CoachAccessDeniedError`) if a coach queries or mutates a student outside their center.
3. **Learner Mobility & Auditability (`StudentCenterTransfer`, `Enrollment.center_at_enrollment`):**
   - Transferring a learner via `POST /api/students/<id>/transfer-center/` atomically updates `student.current_center` and appends a `StudentCenterTransfer` row.
   - Because `StudentGoal`, `Enrollment`, `CourseProgress`, and `ActivityEvent` key off `Student` (not `Center`), **all goals, earned skills, enrollments, and activity streaks stay intact**.
   - `Enrollment.center_at_enrollment` preserves historical attribution for center-level reporting without mutating past enrollments.

---

## 6. Product Sense Notes

### Add-on Endpoints Built
1. **`POST /api/students/<id>/courses/<course_id>/log-lesson/`:**
   - Lets coaches or learners log lesson progress directly from the single-screen dashboard, immediately updating `completed_lessons`, `last_active_at`, and `ActivityEvent` and returning the refreshed dashboard payload so crossing the 80% earned-skill threshold or unlocking `recommended_next` can be observed in one round-trip.
2. **`POST /api/students/<id>/transfer-center/`:**
   - Supports real-world learner mobility across physical centers with an explicit `StudentCenterTransfer` audit trail while preserving 100% of learner goals, skills, and enrollment progress.

### Intentionally Left Out
- **No Course Catalog / Browse API:** Enrollment is driven strictly by goal alignment and prerequisite readiness via `recommended_next` + `/enroll/`, keeping the experience single-screen.
- **No Multi-Screen Navigation Backend:** No separate profile, settings, syllabus, or notification endpoints.
- **No LMS Content / Video Player / Quiz Engine:** Lesson consumption is modeled cleanly as verified completion counts (`completed_lessons` + `ActivityEvent`) rather than heavy media/assessment workflows.
- **No JSONField Source of Truth:** All goals, skills, prerequisites, transfers, and activity logs live in normalized 3NF relational tables with explicit foreign keys, check constraints, and indexes.
