# Spec: Add Expense

## Overview
Until now the only expenses in Spendly come from `seed_db()`. Step 7 lets a signed-in
user record their own: a form at `/expenses/add` takes an amount in rupees, a category,
a date and an optional description, validates them on the server, and inserts a row into
the existing `expenses` table for the signed-in user. On success the user is sent back to
`/profile` with a flash notice, and the new expense appears in "Recent expenses", the
summary tiles and the category breakdown. This replaces the Step 7 placeholder string and
makes the "Add expense" / "Add your first expense" buttons on the profile page (already
linked to `url_for('add_expense')`) work.

## Depends on
- Step 1 — database setup (`expenses` table, `CATEGORIES` list in `database/db.py`)
- Step 2 — registration
- Step 3 — login and logout (`session["user_id"]`, `login_required`)
- Step 4 / 5 — profile page, query layer in `database/queries.py`, flash notice
- Step 6 — date filter (profile must keep working with new rows)

## Routes
- `GET /expenses/add` — render the empty add-expense form; the date field defaults to
  today — logged-in
- `POST /expenses/add` — validate the form, insert the expense for `session["user_id"]`,
  flash "Expense added." and redirect to `/profile`; on a validation error re-render the
  form with status 400, an inline error and the submitted values kept — logged-in

Both are the existing `add_expense` endpoint (keep the function name so every
`url_for('add_expense')` still resolves), changed to `methods=["GET", "POST"]` and
wrapped in `@login_required`. Signed out, both redirect to `/login`.

## Database changes
No database changes. The `expenses` table already has `user_id` (FK, `ON DELETE
CASCADE`), `amount REAL NOT NULL CHECK (amount > 0)`, `category TEXT NOT NULL`,
`date TEXT NOT NULL` (stored `YYYY-MM-DD`), `description TEXT` and `created_at`.

Add one write helper to `database/queries.py`:
- `add_expense(user_id, amount, category, date, description)` — `INSERT` with `?`
  placeholders, commit, return the new row id. Opens its connection with `db.get_db()`
  and closes it in `try/finally`, like the other helpers. Store an empty description as
  `NULL`.

## Templates
- **Create:** `templates/add_expense.html` — extends `base.html`; loads
  `static/css/expense.css` in the `head` block. A card titled "Add an expense" with a
  `<form method="POST" action="{{ url_for('add_expense') }}">` containing:
  - `{% if error %}<div class="auth-error">{{ error }}</div>{% endif %}` above the fields
  - Amount: `<input type="number" name="amount" id="amount" step="0.01" min="0.01" required>` with a "₹" prefix
  - Category: `<select name="category" id="category" required>` with a disabled
    "Choose a category" placeholder and one `<option>` per entry in `categories`
    (passed from `CATEGORIES`), the submitted value `selected` on re-render
  - Date: `<input type="date" name="date" id="date" required>`, value defaults to today
  - Description: `<input type="text" name="description" id="description" maxlength="200">`, optional
  - Buttons: `btn-primary` "Add expense" submit, and a `btn-ghost` "Cancel" link to `url_for('profile')`
  - Uses shared `form-group` / `form-input` classes; every input has a `<label for>`
- **Modify:** `templates/profile.html` — none required; the existing "Add expense"
  buttons already link to `url_for('add_expense')` and the flash block already shows
  `success` messages. Verify only.

## Files to change
- `app.py` — replace the `add_expense` placeholder with the GET/POST route; import
  `CATEGORIES` from `database.db` and `add_expense` (as e.g. `insert_expense`) from
  `database.queries`; add a small `_expense_error(...)` helper that re-renders the form
  with status 400.
- `database/queries.py` — add the `add_expense` insert helper.
- `CLAUDE.md` — mark `GET /expenses/add` as implemented (GET + POST) in the routes table.

## Files to create
- `templates/add_expense.html`
- `static/css/expense.css` — page styles, classes prefixed `ex-` (also reusable by
  Step 8's edit form)
- `tests/test_add_expense.py`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only (`?` placeholders; never put form values into an f-string SQL)
- Passwords hashed with werkzeug (no password handling in this step — don't touch auth)
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- The `user_id` always comes from `session["user_id"]`, never from the form.
- Validate on the server even though the inputs have HTML `required`/`min` attributes.
  Check in this order and stop at the first failure (status 400, form values kept):

  | Check | Error message |
  |-------|---------------|
  | amount, category or date missing | "Amount, category and date are required." |
  | amount not a number, not finite, or ≤ 0 | "Amount must be a number greater than 0." |
  | amount has more than 2 decimal places, or > 10,00,00,000 | "Enter an amount up to ₹10,00,00,000 with at most 2 decimals." |
  | category not in `CATEGORIES` | "Please choose a valid category." |
  | date not strict `YYYY-MM-DD` (reuse `_parse_iso`) | "Please enter the date as YYYY-MM-DD." |
  | description longer than 200 characters | "Description must be 200 characters or fewer." |

- Parse the amount with `Decimal` (reject `nan`, `inf`), round-trip to `float` for the
  insert. Strip whitespace from all text fields.
- Future dates are allowed.
- After a successful insert use Post/Redirect/Get: `flash("Expense added.", "success")`
  then `redirect(url_for("profile"))`.
- If the signed-in user no longer exists, clear the session and redirect to `/login`
  (reuse `_signed_out_redirect`).
- Jinja autoescaping handles echoed values; never use `|safe`.
- Page-specific CSS goes in `expense.css` with an `ex-` prefix; no inline styles, no JS
  required.
- Leave `edit_expense` and `delete_expense` placeholders untouched (Steps 8 and 9).

## Definition of done
- [ ] Signed out, `GET /expenses/add` and `POST /expenses/add` both redirect to `/login`.
- [ ] Signed in, `GET /expenses/add` returns 200 with the form; the date field is
      pre-filled with today and the category dropdown lists all 7 categories.
- [ ] Clicking "Add expense" on the profile page opens the form; "Cancel" returns to `/profile`.
- [ ] Submitting `450.50`, Food, today, "Lunch" redirects to `/profile`, shows the
      "Expense added." notice, and the expense is at the top of "Recent expenses" as ₹450.50.
- [ ] "Total spent", "Expenses recorded", "This month" and the Food category total all
      go up accordingly.
- [ ] Leaving the description blank works and stores `NULL`.
- [ ] Each invalid input in the table above returns 400 with its exact message, keeps the
      typed values in the form, and inserts nothing.
- [ ] Amount `0`, `-5`, `abc`, `nan`, `12.345` and a category not in the list (sent by
      editing the form) are all rejected.
- [ ] The new expense belongs only to the signed-in user; a second user's profile does
      not show it.
- [ ] Refreshing `/profile` after adding does not resubmit the form.
- [ ] An expense dated inside a Step 6 date filter range shows up in that filtered view.
- [ ] The page uses only CSS variables (no hex values in `expense.css`) and looks
      consistent with the auth/profile cards.
- [ ] `.venv/Scripts/python -m pytest` passes, including the new `tests/test_add_expense.py`.
