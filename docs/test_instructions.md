# QuizKit Test Instructions Collection

## 1. Environment And Startup

### 1.1 Install And Run

```bash
cd /Users/toh/Documents/Dev/TOHgoto/quizkit
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 -m streamlit run app.py
```

Expected:
- Streamlit starts successfully.
- No import errors related to `quiz_service`, `llm_service`, `ui.pages`, `ui.router`, or `ui.components`.

### 1.2 Migration Check

```bash
cd /Users/toh/Documents/Dev/TOHgoto/quizkit
source .venv/bin/activate
python3 migrations/migrate.py
```

Expected:
- Output contains `Migration complete.`
- No module import errors.

## 2. Navigation Component Checks

### 2.1 Sidebar Navigation Buttons

Steps:
1. Start app in Streamlit.
2. Click each sidebar button in order:
   - Home / Generate Exam
   - Exam
   - Result
   - History
   - Stats
   - Wrongbook

Expected:
- Every button switches page without crash.
- Unknown page error never appears during normal navigation.

### 2.2 Route Registry Behavior

Steps:
1. Use normal UI navigation to visit all pages once.
2. Refresh browser tab.
3. Navigate again.

Expected:
- Rendering behavior is stable across refresh.
- No regression compared to previous if/elif routing behavior.

## 3. Core Quiz Flow Checks

### 3.1 Reindex And Generate Exam

Steps:
1. Go to Home page.
2. Click `Reindex Lectures`.
3. Select lecture range.
4. Generate an exam.

Expected:
- Index stats shown.
- Exam page opens with question list.

### 3.2 Submit And Result

Steps:
1. In Exam page, answer questions.
2. Click `Submit`.
3. Verify Result page content.

Expected:
- Score and submission time shown.
- Per-question correctness displayed.

### 3.3 History And Stats

Steps:
1. Complete at least one attempt.
2. Open History page and choose attempt.
3. Open Stats page.

Expected:
- History details are shown.
- Stats tables render.
- CSV export buttons download files.

### 3.4 Wrongbook Practice

Steps:
1. Ensure at least one wrong answer exists.
2. Open Wrongbook page.
3. Start wrong-question practice.

Expected:
- Wrong questions list appears.
- Practice exam opens and can be submitted.

## 4. LLM Feature Checks

### 4.1 LLM Disabled Path

Config:
- Set `llm.enabled: false` in `config.yaml`.

Steps:
1. Restart app.
2. Open Home and Result pages.

Expected:
- Home shows LLM disabled message.
- Result page does not break when recommendation is unavailable.

### 4.2 LLM Enabled Path (Optional)

Config:
- Provide valid LLM provider fields in `config.yaml`.

Steps:
1. Use `Optimize Questions (Preview)`.
2. Use `Generate Missing Explanations`.
3. Apply optimization drafts.
4. Generate study recommendation in Result page.

Expected:
- Operations complete with status feedback.
- Audit table and draft summary update.

## 5. Fast Regression Commands

Run quick import regression from terminal:

```bash
cd /Users/toh/Documents/Dev/TOHgoto/quizkit
source .venv/bin/activate
python - <<'PY'
from quizkit.application.quiz_service import get_available_lectures
from quizkit.application.llm_service import get_recent_llm_audit
from quizkit.ui.components import render_nav
from quizkit.ui.router import PAGE_ROUTES, render_current_page
print('regression-import-ok', sorted(PAGE_ROUTES.keys()))
PY
```

Expected:
- Prints `regression-import-ok` and route keys.

## 6. Acceptance Checklist

Mark all as pass before merge:
- [ ] App startup works
- [ ] Migration script works
- [ ] Sidebar navigation works
- [ ] Route registry renders all pages
- [ ] Full quiz flow works
- [ ] History/stats export works
- [ ] Wrongbook flow works
- [ ] LLM disabled mode works
- [ ] LLM enabled mode (if configured) works
- [ ] No new runtime import errors
