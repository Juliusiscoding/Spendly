# Spec 06 — Date filter for the profile page

## Goal
Let a signed-in user narrow the figures on `/profile` to a period of time. They can
choose a quick preset ("Last 7 days", "Last 30 days", "This year", "All time") or pick
their own start and end dates. The "Total spent" and "Expenses recorded" tiles, the
"Spending by category" card and the "Recent expenses" list then only count expenses
in that period.

## Scope
- In scope: optional `start` / `end` query parameters on `GET /profile`; validation
  with an inline error; optional date bounds on the three read queries in
  `database/queries.py`; a "Filter by date" card with preset chips and a custom-range
  form; an empty state for "no expenses in this period"; and
  `tests/test_date_filter.py`.
- Already done and not changed here: `login_required`, the `inr` filter, the account
  settings routes and forms from Step 5, the flash notice, and the Step 4/5 markup that
  `tests/test_profile.py` and `tests/test_profile_routes.py` assert on.
- Out of scope: filtering by category or amount, a full paginated expense list (the
  recent list stays capped at 5), remembering the filter in the session or a cookie,
  charts over time, CSV export, client-side JavaScript, and adding, editing or deleting
  expenses (Steps 7, 8 and 9). The account-settings POST routes re-render the page
  **unfiltered** when there is an error. Carrying the filter through those forms is out
  of scope.

## Files touched
- `database/queries.py`: add a private `_date_clause(start, end)` helper. Add
  keyword-only `start=None, end=None` to `get_summary_stats`, `get_recent_expenses` and
  `get_category_breakdown`.
- `app.py`: add the `parse_date_range(args)` and `_date_presets(today)` helpers. Pass
  `start` / `end` through `_profile_transactions`, `_profile_summary` and
  `_profile_categories` (each gains `start=None, end=None`). Extend `_render_profile`
  and make `profile()` read `request.args`.
- `templates/profile.html`: add the filter card and a filtered empty state.
- `static/css/profile.css`: add styles for the filter card, chips and range inputs.
  All classes are prefixed `pf-`.
- `tests/test_date_filter.py` (new).
- `database/db.py`, `templates/base.html`, `static/css/style.css`,
  `static/js/main.js`: no changes.
- **No schema changes.** `expenses.date` is already stored as `YYYY-MM-DD` text and
  indexed with `user_id`, so string comparison gives correct date ordering.

## Behaviour

### Query layer (`database/queries.py`)
`_date_clause(start, end)` returns `(sql_fragment, params)`:
- `start` set: append `" AND date >= ?"` with `start`.
- `end` set: append `" AND date <= ?"` with `end`. Both bounds are inclusive.
- Neither set: return `("", [])`.

`start` / `end` are ISO strings (`"2026-11-01"`) or `None`. The callers append the
fragment after `WHERE user_id = ?`.

| Function | Change |
|----------|--------|
| `get_summary_stats(user_id, today=None, *, start=None, end=None)` | `total_spent` and `expense_count` respect the range. `month_spent` **ignores** the range and always means the calendar month of `today`. |
| `get_recent_expenses(user_id, limit=5, *, start=None, end=None)` | Same ordering and limit, restricted to the range. |
| `get_category_breakdown(user_id, *, start=None, end=None)` | Totals and percentages are computed over the range only. |

When neither bound is given, every function behaves exactly as it does today.

### `GET /profile` (endpoint `profile`)
1. `login_required`, and the stale-user handling, stay as they are.
2. Call `start, end, error = parse_date_range(request.args)`.
3. If `error` is set, return
   `_render_profile(user_id, 400, filter_error=error, filter_start=<raw start>, filter_end=<raw end>)`.
   The figures render **unfiltered**, and the inputs keep what the user typed.
4. Otherwise return `_render_profile(user_id, start=start, end=end)` with status 200.

`parse_date_range(args)`:
1. Read `args.get("start", "").strip()` and `args.get("end", "").strip()`. An empty
   value means that side is open. Both empty means "All time" with no error.
2. Check each non-empty value against `[0-9]{4}-[0-9]{2}-[0-9]{2}` (full match), then
   parse it with `datetime.strptime(value, "%Y-%m-%d").date()`. The regex rejects
   unpadded forms such as `2026-1-5` that `strptime` alone would accept. When the
   page is re-rendered with an error, the echoed raw values are cut to 10 characters.
3. Validate in this order and stop at the first failure:

   | Check | Error message | Status |
   |-------|---------------|--------|
   | `start` or `end` doesn't parse as `YYYY-MM-DD` | "Please enter dates as YYYY-MM-DD." | 400 |
   | both set and `start > end` | "Start date must be on or before end date." | 400 |

4. On success, return `(start_iso_or_None, end_iso_or_None, None)`. Use `.isoformat()`
   so the value passed to SQL is always normalised.

Future dates and one-sided ranges ("From 01 Nov 2026", "Up to 30 Nov 2026") are valid.
There is no redirect on this route: success and error both render the page.

### `_render_profile` changes
New signature: `_render_profile(user_id, status=200, start=None, end=None, **form_state)`.
1. Pass `start` / `end` to `_profile_transactions`, `_profile_summary` and
   `_profile_categories`. `_profile_summary` forwards them to `get_summary_stats`
   as keywords.
2. Add these context defaults, which `form_state` can override:
   - `filter_start = start or ""`, `filter_end = end or ""` (these fill the date
     inputs)
   - `filter_active = bool(start or end)`
   - `filter_error = None`
   - `range_label`: `"01 Nov 2026 – 30 Nov 2026"`, `"From 01 Nov 2026"`,
     `"Up to 30 Nov 2026"`, or `"All time"`. Dates use the `%d %b %Y` format already
     used for `display_date`.
   - `presets = _date_presets(date.today())`, each marked `active` when its
     `start`/`end` equal the current `start`/`end`. "All time" is active when
     `filter_active` is false.
3. The POST routes from Step 5 call `_render_profile` as before. They get the
   unfiltered defaults.

`_date_presets(today)` returns a list of dicts `{"label", "start", "end"}` in this
order:

| Label | start | end |
|-------|-------|-----|
| Last 7 days | `today - 6 days` | `today` |
| Last 30 days | `today - 29 days` | `today` |
| This year | `today.replace(month=1, day=1)` | `today` |
| All time | `None` | `None` |

### "Filter by date" card (`profile.html`)
- Place it in `.pf-main` directly after the flash notice and before `.pf-stats`.
- Markup: `<div class="pf-card pf-filter">`, with the title
  `<h2 class="pf-card-title"><i data-lucide="funnel">…</i>Filter by date</h2>` (Lucide
  renamed `filter` to `funnel`) and,
  on the right of the header, `<span class="pf-range-label">{{ range_label }}</span>`.
- Preset row: a `<nav class="pf-chips" aria-label="Date presets">` with one
  `<a class="pf-chip">` per preset. The `href` is
  `url_for('profile', start=p.start, end=p.end)`; for "All time" it is
  `url_for('profile')`. The active chip gets `pf-chip--active` and
  `aria-current="true"`.
- Custom range: `<form method="GET" action="{{ url_for('profile') }}" class="pf-filter-form">`
  - If `filter_error` is set, show `<div class="auth-error">{{ filter_error }}</div>`
    above the fields.
  - Two `.form-group`s, side by side in `.pf-filter-fields`:
    `<input type="date" id="filter-start" name="start" class="form-input" value="{{ filter_start }}">`
    labelled "From", and `filter-end` / `end` labelled "To". The fields are not
    `required`, so either side can be left open.
  - `<button type="submit" class="btn-primary">Apply</button>`. When `filter_active`
    or `filter_error` is set, also show `<a href="{{ url_for('profile') }}" class="btn-ghost">Clear</a>`.
- Styles:
  - Chips: `--radius-sm` corners, 1px `--border`, `--paper` background,
    `--ink-soft` text, 0.875rem, `0.375rem 0.875rem` padding. On hover the border
    turns `--accent`.
  - Active chip: `--accent` background and `--paper` text.
  - `.pf-filter-fields`: a two-column grid with `gap: 1rem` and the button row
    aligned to the end. It collapses to one column under 600px.
  - `.pf-range-label`: 0.875rem, `--ink-muted`.

### Tiles and cards under a filter
- "This month" stays the calendar month and is never filtered.
- "Total spent" and "Expenses recorded" show the filtered values. Their labels don't
  change; the `range_label` in the filter card provides the context.
- "Spending by category" uses the filtered breakdown and stays hidden when it is
  empty, as now.
- "Recent expenses" shows the 5 newest expenses inside the range. If the list is empty:
  - when `filter_active` is false, show the existing "No expenses yet." empty state,
    unchanged;
  - when `filter_active` is true, show a `.pf-empty` with the `calendar-x` icon, the
    title "No expenses in this period.", the text "Try a wider range or clear the
    filter.", and a `btn-ghost` "Clear filter" link to `url_for('profile')`. This
    state has no "Add your first expense" button.

## Implementation notes
- `app.py` imports: add `date` and `timedelta` to the `datetime` import
  (`from datetime import date, datetime, timedelta`).
- Use `?` placeholders only. `_date_clause` builds a fixed SQL string. The user's
  values only ever go into `params`, never into an f-string.
- Every query function already opens and closes its connection in `try/finally`.
  Keep that pattern, and keep calling `db.get_db()` so the `conftest.py` monkeypatch
  still applies.
- Make `start` / `end` keyword-only (`*,`) in the query functions. Existing calls such
  as `get_summary_stats(user, today=...)` and `get_recent_expenses(user, limit=2)`
  keep working, and nobody can pass a date as `limit` by mistake.
- The `_profile_*` helpers take `start=None, end=None` as defaults.
  `tests/test_profile_summary.py`, `test_profile_categories.py` and
  `test_profile_transactions.py` call them with only `user_id`, and their expected
  output must not change.
- Validate with `strptime`, not `date.fromisoformat`. On Python 3.11+,
  `fromisoformat` also accepts `20261104` and `2026-W45-1`, which the error message
  doesn't promise.
- Jinja autoescapes the raw `filter_start` / `filter_end` that are echoed back on an
  error. Don't use `|safe`. A browser may show an invalid value in a date input as
  blank, which is acceptable.
- `url_for('profile', start=None, end=None)` drops `None` values, so a single
  `url_for` call per chip works for every preset.
- **Trap:** `test_tile_order` in `tests/test_profile.py` finds the first occurrence of
  "This month". The filter card sits above the tiles, so no preset or label may contain
  that phrase. This is why the preset is "This year" and there is no "This month" chip.
- **Trap:** `test_empty_state` asserts "No expenses yet." and "Add your first expense"
  on the unfiltered page and that `<table` is absent. The filter card must not use a
  `<table>`.
- **Trap:** the seed data puts the demo user's expenses on days 01–12 of the current
  month. Early in a month, some of those rows are in the future, so they fall outside
  "Last 7 days" and "Last 30 days" (both end today) but count under "All time". That is
  correct, not a bug.
- **Trap:** keep `month_spent` out of the range logic. Applying the range there would
  make "This month" show the range total, which is misleading.

## Acceptance criteria
- [ ] `/profile` with no query string renders exactly as before, apart from the new
      filter card, with "All time" active.
- [ ] `?start=2026-11-01&end=2026-11-30` limits "Total spent", "Expenses recorded",
      the category breakdown and the recent list to expenses dated 1–30 Nov 2026,
      inclusive at both ends.
- [ ] A start-only or end-only range is accepted and applied one-sided.
- [ ] "This month" is the same with and without a filter.
- [ ] An unparseable date returns 400 with "Please enter dates as YYYY-MM-DD.", and
      `start > end` returns 400 with "Start date must be on or before end date.". In
      both cases the figures are unfiltered.
- [ ] Each preset chip links to the right `start`/`end` for today, and the matching
      chip has `pf-chip--active`.
- [ ] A filtered range with no expenses shows "No expenses in this period." and a
      "Clear filter" link, not the first-run empty state.
- [ ] Another user's expenses never appear in filtered figures.
- [ ] `GET /profile?start=...` while signed out redirects to `/login`.
- [ ] Filter values are escaped when echoed back. No SQL is built from user input.
- [ ] New classes start with `pf-`, apart from the shared `form-group`, `form-input`,
      `btn-primary`, `btn-ghost` and `auth-error`.
- [ ] All existing tests in `tests/` still pass.

## Tests (`tests/test_date_filter.py`, pytest + pytest-flask)
- Fixtures and helpers: `conftest.py` provides `temp_db` (a fresh DB, autouse) and
  `client`. Define these locally, matching `tests/test_profile.py`: `_insert_user`, the
  `user` and `other_user` fixtures, `add_expense(temp_db, user_id, amount, day,
  category="Food", description="")`, `sign_in(client, user_id, name)`, and
  `page(client, query="")`, which GETs `/profile` + query and returns the decoded HTML.
  Add a `ranged` fixture with these rows for `user`:
  - 100 Food on `2026-10-31`
  - 200 Bills on `2026-11-01`
  - 300 Food on `2026-11-15`
  - 400 Health on `2026-11-30`
  - 500 Food on `2026-12-01`

  It also adds 9000 Food on `2026-11-15` for `other_user`.
- Query layer:
  - `get_summary_stats(user, start="2026-11-01", end="2026-11-30")` returns
    `total_spent == 900.0` and `expense_count == 3`, so both bounds are inclusive.
  - Start only (`start="2026-11-15"`) gives 1200 / 3. End only (`end="2026-11-01"`)
    gives 300 / 2.
  - `month_spent` is the same with and without a range. Pass
    `today=date(2026, 11, 20)` and expect 900 either way.
  - `get_recent_expenses` with the November range returns the 30th, 15th and 1st
    rows in that order.
  - `get_category_breakdown` with the November range returns Health 400 (44%),
    Food 300 (33%), Bills 200 (22%). Use `round` on the expected values.
  - With no bounds, every function returns the same result as before. Compare against
    a call without the new arguments.
  - `other_user`'s 9000 never appears in a range.
- `parse_date_range`: parametrize over these inputs:
  - `{}` → `(None, None, None)`
  - `{"start": " 2026-11-01 "}` → start only
  - `{"start": "2026-11-30", "end": "2026-11-01"}` → the order error
  - `{"start": "01/11/2026"}`, `{"end": "2026-02-30"}` and `{"start": "20261101"}` →
    the format error
  - `{"start": "2026-11-01", "end": "2026-11-01"}` → valid, a single day
- Route:
  - Signed out, `/profile?start=2026-11-01` returns 302 to `/login`.
  - `?start=2026-11-01&end=2026-11-30` returns 200. The page contains `₹900.00`,
    `>3<` and "01 Nov 2026 – 30 Nov 2026". It does not contain `₹9,000.00`, and the
    recent list doesn't include the 31 Oct or 1 Dec rows. Give those rows
    descriptions so you can assert on them.
  - Parametrize the two errors: 400, the exact message in the page, the unfiltered
    `₹1,500.00` shown, and the raw input echoed in `value="..."`.
  - `?start=<script>` returns 400 and the response contains `&lt;script&gt;`, not
    `<script>` inside a `value` attribute.
  - No query string: the "All time" chip has `pf-chip--active` and there is no
    "Clear" link. With a filter, the "Clear" link is present.
  - Preset hrefs: compute `date.today()` in the test and assert that
    `start=<today-6>&end=<today>` (Last 7 days) and
    `start=<Jan 1>&end=<today>` (This year) appear in the HTML. Allow for `&amp;`.
  - A range with no expenses (`?start=2030-01-01`) shows "No expenses in this
    period." and does not show "Add your first expense".
  - A user with no expenses and no filter still gets "No expenses yet."
  - `html.index("This month") < html.index("Total spent")` still holds with the
    filter card present.
