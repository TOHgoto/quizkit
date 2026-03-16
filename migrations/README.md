# Database Migration

Run this script when upgrading an existing local database file to the latest schema.

```bash
cd quizkit
python3 migrations/migrate.py
```

Current migration coverage:

- Ensure table `schema_migrations` exists
- Add `exam_duration_seconds` column to `exams` if missing
