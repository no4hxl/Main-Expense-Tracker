# Personal Expense Tracker

A Python-first full-stack expense tracker built with FastAPI, SQLite,
SQLAlchemy, Jinja2, HTMX, and Tailwind CSS.

**Suggested repository name:** `naira-expense-tracker`

Record individual expenses in Nigerian naira (NGN), organize them by category,
and review monthly spending. The dashboard converts the selected month's total
to US dollars (USD) using the latest available USD/NGN exchange rate.

> **Project status:** Learning project and local MVP. Bank-statement import is
> proposed, not implemented. See [FEATURE_UPDATES.md](./FEATURE_UPDATES.md).

## Features

- Create, view, edit, and delete expenses with a title, amount, date, category,
  and optional note.
- Enter and display individual expense amounts in NGN.
- Create, rename, and delete categories. A category cannot be deleted while
  expenses still use it.
- View expenses, the expense count, and total spending for a selected month.
  The dashboard initially selects the current month; each expense is grouped by
  its transaction date.
- Convert the monthly NGN total to USD using the latest USD/NGN rate.
- Cache successful exchange rates in SQLite until the provider's next scheduled
  update. If refresh fails, show the cached rate with a stale-rate warning; if
  no rate is cached, return an explicit service-unavailable error.
- Use HTMX to refresh dashboard sections without a full page reload, while
  keeping the forms usable as regular HTML forms.
- Responsive layout with persistent light/dark themes and an accessible month
  picker.

## Technical overview

### Request and rendering flow

1. The browser requests a page or submits a form.
2. FastAPI routes in `main.py` validate input and coordinate the operation.
3. SQLAlchemy models and a request-scoped session read or write SQLite data.
4. Jinja2 renders the full page or an HTMX dashboard fragment.
5. HTMX swaps updated dashboard content into the page; Tailwind styles the
   interface.

There is no separate JavaScript single-page application. FastAPI serves the
templates directly.

### Exchange-rate flow

- The app calls [ExchangeRate-API's open USD endpoint](https://open.er-api.com/v6/latest/USD)
  using HTTPX. The provider returns the number of naira per US dollar.
- The cached rate is stored in the `exchange_rates` table with the provider's
  last-update and next-update times.
- When the cached rate is due for refresh, the app fetches and validates a new
  rate, then uses it to convert the monthly NGN sum to USD. The displayed USD
  amount is rounded to cents; stored expense amounts are not converted.
- If the request fails and a prior rate exists, the dashboard uses it and
  marks it as stale. If no cached rate exists, the dashboard request returns
  HTTP 503 rather than inventing a rate.
- The provider updates daily. Rates are indicative and may differ from a bank's
  or payment provider's actual exchange rate. Network access is needed to
  refresh an expired rate.

### Database models

- `Expense`: title, NGN amount, transaction date, optional description, and
  category.
- `Category`: unique category name associated with expenses.
- `ExchangeRate`: cached USD/NGN rate and provider refresh timestamps.

Tables are created from SQLAlchemy metadata when the app is initialized.
Database migrations are not yet configured.

### Main routes

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Render the dashboard; accepts an optional `month=YYYY-MM` query. |
| `GET` | `/dashboard` | Return the dashboard fragment for the HTMX month filter. |
| `POST` | `/expenses` | Create an expense. |
| `GET` | `/expenses/{id}/edit` | Show the edit form for an expense. |
| `POST` | `/expenses/{id}/edit` | Update an expense. |
| `POST` | `/expenses/{id}/delete` | Delete an expense. |
| `POST` | `/categories` | Create a category. |
| `POST` | `/categories/{id}/edit` | Rename a category. |
| `POST` | `/categories/{id}/delete` | Delete an unused category. |

FastAPI's interactive API documentation is available at `/docs` while the
application is running.

## Project structure

```text
expense-tracker/
├── database.py              # SQLAlchemy engine, sessions, and model base
├── main.py                  # FastAPI app, routes, exchange-rate logic
├── models.py                # Expense, category, and exchange-rate tables
├── requirements.txt         # Runtime and test dependencies
├── FEATURE_UPDATES.md       # Implemented features and proposed improvements
├── static/
│   └── theme.js             # Theme and month-picker interactions
├── templates/
│   ├── base.html            # Shared layout and theme styles
│   ├── index.html           # Dashboard page wrapper
│   ├── _dashboard.html      # Dashboard and HTMX fragment
│   └── expense_form.html    # Expense edit form
└── tests/
    └── test_app.py          # CRUD, summary, and exchange-rate tests
```

## Requirements

- Python 3.10 or newer
- Internet access for the first exchange-rate lookup and later refreshes
- A modern browser with JavaScript enabled for HTMX, theme switching, and the
  month-picker button. Standard forms remain usable without HTMX.

## Run locally on Windows

From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn main:app --reload
```

Open <http://127.0.0.1:8000>. FastAPI's interactive API documentation is at
<http://127.0.0.1:8000/docs>.

The SQLite database, `expense_tracker.db`, is created in the project directory.
Set `EXPENSE_TRACKER_DATABASE_URL` to use a different SQLAlchemy database URL;
the corresponding database driver must also be installed.

## Run tests

```powershell
python -m pytest
```

The integration tests use isolated temporary SQLite databases and mock
exchange-rate requests, so the test suite does not depend on the external rate
provider.

## Current limitations and production considerations

- Authentication and per-user data isolation are not implemented.
- CSRF protection and database migrations are not configured.
- The app has not been hardened or load-tested for public production use.
- Tailwind CSS and HTMX are loaded from CDNs. For production, use a compiled
  stylesheet and review external asset hosting and Content Security Policy.
- Check ExchangeRate-API's current terms and rate suitability before relying on
  it for financial decisions or deployment.
- Bank-statement file upload and parsing are **not implemented**. CSV/PDF
  support with a review-before-save flow is only a proposal in
  [FEATURE_UPDATES.md](./FEATURE_UPDATES.md).
