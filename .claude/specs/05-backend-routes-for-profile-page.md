# Spec 05 — Backend routes for the profile page

## Goal
Move the profile page's SQL out of `app.py` into a small, tested query layer, and use it
to add a "Spending by category" breakdown to `/profile`. Give a signed-in user two new
routes, reached from an "Account settings" card on the profile page, to update their
name and email and to change their password.

## Scope
- In scope: a new `database/queries.py` module with the profile read queries plus the
  account-update writes; `profile()` rewritten to use it; a category breakdown card;
  `POST /profile/details` and `POST /profile/password` with validation; flashed success
  messages; re-rendering the profile page with the form error and the submitted values
  on failure; tests for the query functions and both routes.
- Already done and not changed here: `login_required`, `format_inr` / the `inr` filter,
  `_initials`, the existing profile markup and `pf-` styles from Step 4, and the
  variables the page already receives.
- Out of scope: deleting the account, profile photos, email verification, password
  reset by email, CSRF tokens (none of the forms in the app have them yet), rate
  limiting, date filtering of the profile figures, and adding, editing or deleting
  expenses (Steps 7, 8 and 9).

## Files touched
- `database/queries.py` (new): read helpers `get_user_by_id`, `get_summary_stats`,
  `get_recent_expenses`, `get_category_breakdown`; account helpers
  `get_password_hash`, `email_in_use`, `update_user_details`, `update_password`.
- `app.py`: import `flash` and the query helpers; add a `_render_profile` helper;
  rewrite `profile()` to use it; add `update_profile()` and `change_password()`.
  `get_db` stays imported (register and login still use it).
- `templates/profile.html`: a flash notice, a "Spending by category" card, and an
  "Account settings" card with two forms.
- `static/css/profile.css`: styles for the notice, breakdown bars and settings card,
  all `pf-` prefixed.
- `tests/test_profile_routes.py` (new).
- `static/css/style.css`, `templates/base.html`, `database/db.py`: no changes.
- **No schema changes.** Everything uses the existing `users` and `expenses` columns.

## Behaviour

### Query layer (`database/queries.py`)
Each function opens its own connection with `get_db()`, closes it in `try/finally`,
and uses `?` placeholders. Write functions commit before closing.

| Function | Returns |
|----------|---------|
| `get_user_by_id(user_id)` | row with `id`, `name`, `email`, `created_at`, or `None`. Never selects `password_hash`. |
| `get_summary_stats(user_id, today=None)` | dict `{"total_spent": float, "month_spent": float, "expense_count": int}`. `today` defaults to `date.today()`; the month filter is `date LIKE 'YYYY-MM-%'`, as now. Zero expenses gives `0.0, 0.0, 0`. |
| `get_recent_expenses(user_id, limit=5)` | list of rows (`date`, `category`, `description`, `amount`), `ORDER BY date DESC, id DESC LIMIT ?`. |
| `get_category_breakdown(user_id)` | list of dicts `{"category", "total", "percent"}`, from `GROUP BY category`, ordered by `total DESC, category ASC`. `percent` is `round(total / grand_total * 100)` as an int. Empty list when the user has no expenses. |
| `get_password_hash(user_id)` | the hash string, or `None` if no such user. |
| `email_in_use(email, exclude_user_id)` | `True` if another user (`id != ?`) has that email. |
| `update_user_details(user_id, name, email)` | runs the `UPDATE`; lets `sqlite3.IntegrityError` propagate. |
| `update_password(user_id, password_hash)` | runs the `UPDATE`. Takes an already-hashed value; hashing stays in `app.py`. |

### `GET /profile` (refactored, same output)
1. `login_required` as now.
2. Call `_render_profile(session["user_id"])`.
3. If it returns `None` (user row gone), `session.clear()` and redirect to
   `url_for("login")`, as now.

`_render_profile(user_id, status=200, **form_state)`:
1. `user = get_user_by_id(user_id)`; return `None` if missing.
2. Build every variable the template already gets (`user`, `initials`, `member_since`,
   `total_spent`, `month_spent`, `expense_count`, `recent_expenses` with
   `display_date`), using the query helpers instead of inline SQL.
3. Add `categories=get_category_breakdown(user_id)`.
4. Add form defaults, overridden by `form_state`: `form_name=user["name"]`,
   `form_email=user["email"]`, `details_error=None`, `password_error=None`.
5. Return `render_template("profile.html", ...), status`.

### `POST /profile/details` (endpoint `update_profile`)
1. `login_required`. If `get_user_by_id` finds no row, `session.clear()` and redirect
   to `url_for("login")`.
2. Read `name` (`strip()`) and `email` (`strip().lower()`) from `request.form`.
3. Validate in this order, stopping at the first failure. On failure, return
   `_render_profile(user_id, 400, details_error=<msg>, form_name=name, form_email=email)`.

   | Check | Error message | Status |
   |-------|---------------|--------|
   | name or email empty | "Name and email are required." | 400 |
   | email fails `EMAIL_RE` | "Please enter a valid email address." | 400 |
   | `email_in_use(email, user_id)` | "An account with that email already exists." (`DUPLICATE_EMAIL_ERROR`) | 400 |
   | `IntegrityError` from the update (race) | same `DUPLICATE_EMAIL_ERROR` | 400 |

4. On success: `update_user_details`, set `session["user_name"] = name`,
   `flash("Your details have been updated.", "success")`, redirect to
   `url_for("profile")`. Submitting unchanged values also succeeds.

### `POST /profile/password` (endpoint `change_password`)
1. `login_required`. If `get_password_hash` returns `None`, `session.clear()` and
   redirect to `url_for("login")`.
2. Read `current_password`, `new_password`, `confirm_password` from `request.form`.
   Passwords are never stripped and never sent back to the template.
3. Validate in this order, stopping at the first failure. On failure, return
   `_render_profile(user_id, 400, password_error=<msg>)`.

   | Check | Error message | Status |
   |-------|---------------|--------|
   | any of the three empty | "All password fields are required." | 400 |
   | `len(new_password) < 8` | "New password must be at least 8 characters." | 400 |
   | `new_password != confirm_password` | "New passwords do not match." | 400 |
   | `check_password_hash` fails on current | "Current password is incorrect." | 400 |
   | `new_password == current_password` | "New password must be different from your current password." | 400 |

4. On success: `update_password(user_id, generate_password_hash(new_password))`,
   `flash("Your password has been changed.", "success")`, redirect to
   `url_for("profile")`. The user stays signed in.

### Flash notice (`profile.html`)
At the top of `.pf-main`, render
`{% for message in get_flashed_messages(category_filter=["success"]) %}` as
`<div class="pf-notice" role="status">` with a `check` icon. `--accent-light`
background, `--accent` text, 1px `--accent` border at `--radius-sm`, padding
`0.75rem 1rem`, 0.875rem.

### "Spending by category" card (`profile.html`)
- Placed in `.pf-main` between `.pf-stats` and the recent-expenses card; rendered only
  when `categories` is non-empty (the empty state already covers no data).
- `<div class="pf-card pf-breakdown">` with
  `<h2 class="pf-card-title"><i data-lucide="chart-pie">…</i>Spending by category</h2>`.
- One `.pf-bar-row` per category: the label on the left, `total | inr` and
  `percent`% (muted) on the right, and under them a `.pf-bar-track`
  (`--border-soft`, 8px tall, `999px` radius) containing a
  `.pf-bar.pf-bar--{{ tone }}` with `style="width: {{ c.percent }}%"`.
- Bar tones reuse the Step 4 `tones` map: green `--accent`, amber `--accent-2`,
  red `--danger`, neutral `--ink-faint`.

### "Account settings" card (`profile.html`)
- Last item in `.pf-main`: `<div class="pf-card pf-settings">` with title
  `<i data-lucide="settings">` "Account settings" and two forms side by side
  (`.pf-settings-grid`, 2 columns, `gap: 1.5rem`; one column under 900px).
- **Details form**: `method="POST" action="{{ url_for('update_profile') }}"`,
  subheading "Your details" (`<h3 class="pf-form-title">`). If `details_error`, an
  `.auth-error` box above the fields. Fields reuse the shared `.form-group` /
  `.form-input` styles:
  - `name` (`id="account-name"`, `value="{{ form_name }}"`, `required`,
    `autocomplete="name"`)
  - `email` (`type="email"`, `id="account-email"`, `value="{{ form_email }}"`,
    `required`, `autocomplete="email"`)
  - `<button class="btn-submit">Save details</button>`
- **Password form**: `action="{{ url_for('change_password') }}"`, subheading
  "Change password", `password_error` box, three `type="password"` fields with no
  `value` attribute: `current_password` (`autocomplete="current-password"`),
  `new_password` and `confirm_password` (`autocomplete="new-password"`,
  placeholder "Min. 8 characters" on the new one), and
  `<button class="btn-submit">Change password</button>`.
- When the page is re-rendered with an error, add `id="account-settings"` to the card
  so the form is easy to find; the success redirect lands at the top where the notice
  is shown.

## Implementation notes
- `app.py` imports: add `flash` to the `flask` import and
  `from database.queries import (get_user_by_id, get_summary_stats, get_recent_expenses,
  get_category_breakdown, get_password_hash, email_in_use, update_user_details,
  update_password)`.
- In `queries.py`, import `from database import db` and call `db.get_db()`. That keeps
  the `conftest.py` monkeypatch of `db.DB_PATH` effective (it would also work with
  `from database.db import get_db`, since `get_db` reads the module global at call
  time, but the module reference makes it obvious).
- `profile()` must render exactly what it does today: `tests/test_profile.py` is the
  regression suite for the refactor. Don't change the existing markup it asserts on.
- Route decorators: `@app.route("/profile/details", methods=["POST"])` and
  `@app.route("/profile/password", methods=["POST"])`, each followed by
  `@login_required`. A `GET` to either returns 405; no GET handler is added.
- Reuse `EMAIL_RE` and `DUPLICATE_EMAIL_ERROR`; don't duplicate them.
- `get_category_breakdown`: query with
  `SELECT category, SUM(amount) AS total FROM expenses WHERE user_id = ? GROUP BY category
  ORDER BY total DESC, category ASC`, then compute `percent` in Python from the sum of
  the totals. Don't divide when the list is empty.
- Jinja autoescapes `form_name`, `form_email` and category names. No `|safe`. Build the
  bar class from the `tones` map, never from the raw category string.
- The inline `width` style is the only inline style on the page; its value is an int
  computed server-side, never user text.
- Trap: the seeded demo account's password `demo123` is shorter than 8 characters. The
  current-password check must not apply the length rule, so the demo user can still
  change their password to a valid one.
- Trap: `session["user_name"]` drives the navbar ("Hi, <name>"). Forgetting to update
  it after a name change leaves the old name in the navbar until the next login.
- Trap: on a failed details update the `user` row still holds the *old* name and email
  (the identity card shows them), while the form shows the submitted values. That is
  intended.
- Trap: `test_tile_order` in `tests/test_profile.py` uses the first index of
  "This month"; keep that phrase out of the new cards.

## Acceptance criteria
- [ ] `profile()` contains no SQL; all profile reads go through `database/queries.py`.
- [ ] Every existing assertion in `tests/test_profile.py` still holds after the refactor.
- [ ] `get_summary_stats`, `get_recent_expenses` and `get_category_breakdown` only count
      the given user's expenses and return zero / empty values for a user with none.
- [ ] `/profile` shows "Spending by category" with one bar per category, largest first,
      amounts in ₹ and percentages; the card is absent when there are no expenses.
- [ ] Posting a valid name and email updates the row and `session["user_name"]`,
      redirects to `/profile`, and shows "Your details have been updated.".
- [ ] Email is stored trimmed and lowercased.
- [ ] Each details validation failure returns 400 with its exact message and keeps the
      submitted name and email in the form; another user's email is rejected.
- [ ] Posting a valid password change stores a new hash, the new password works at
      `/login`, the old one doesn't, and "Your password has been changed." is shown.
- [ ] Each password validation failure returns 400 with its exact message, the hash is
      unchanged, and no submitted password appears in the response.
- [ ] Both POST routes redirect to `/login` when signed out, and clear the session and
      redirect to `/login` for a stale user id.
- [ ] New classes in `profile.html` / `profile.css` start with `pf-`, apart from the
      shared `form-group`, `form-input`, `btn-submit` and `auth-error`.
- [ ] All existing tests in `tests/` still pass.

## Tests (`tests/test_profile_routes.py`, pytest + pytest-flask)
- Fixtures/helpers: `conftest.py` provides `temp_db` (fresh empty DB, autouse) and
  `client`. Define locally, matching `tests/test_profile.py`: `_insert_user(temp_db,
  name, email, password="supersecret")`, `user` and `other_user` fixtures ("Asha Rao" /
  `asha@example.com`, "Ravi Kumar" / `ravi@example.com`), `add_expense(...)`,
  `sign_in(client, user_id, name)`, and `session_data(client)`. Add
  `stored_hash(temp_db, user_id)` to read `password_hash` directly.
- Query functions:
  - `get_user_by_id` returns name/email for a real id, `None` for 999, and the row has
    no `password_hash` key.
  - `get_summary_stats` with expenses today (100, 250.5), on `2020-01-15` (1000), and
    one for `other_user` (5000) → `350.5`, `1350.5`, `3`; with no expenses → `0, 0, 0`.
    Pass `today=date(2020, 1, 20)` and check `month_spent == 1000`.
  - `get_recent_expenses` returns at most `limit` rows, newest first.
  - `get_category_breakdown`: Food 300 + 100 and Bills 600 → Bills (600, 60%) then
    Food (400, 40%); an empty list for a user with no expenses; equal totals (Health
    50, Other 50) come back in name order.
  - `email_in_use` is `False` for the user's own email, `True` for `other_user`'s.
- Breakdown on the page: contains "Spending by category", `pf-bar--amber`,
  `width: 60%` and `₹600.00`; absent for a user with no expenses.
- Details route:
  - Signed out POST → 302 to `/login`. Stale session → 302 to `/login`, empty session.
  - Valid post with `"  New Name "` and `" ASHA.NEW@Example.com "` → 302 to `/profile`;
    DB row has `New Name` / `asha.new@example.com`; `session["user_name"] == "New Name"`;
    following the redirect shows the success message and "Hi, New Name".
  - Parametrize the validation table: empty name, empty email, `not-an-email`,
    `other_user`'s email → 400, exact message, submitted values present in the form,
    DB row unchanged.
  - Keeping the same email succeeds.
  - `GET /profile/details` → 405.
- Password route:
  - Signed out → 302 to `/login`; stale session → 302 to `/login`, empty session.
  - Valid change (`supersecret` → `newsecret123`) → 302 to `/profile`, success message
    after redirect; `check_password_hash(stored_hash(...), "newsecret123")` is true;
    logging out and posting to `/login` with the new password succeeds and with the old
    one returns 401.
  - Parametrize the validation table (missing field, `short1`, mismatched confirm,
    wrong current, new equals current) → 400, exact message, hash unchanged, and none
    of the submitted passwords appear in `resp.data`.
  - A user created with password `demo123` can change it to `newsecret123`.
