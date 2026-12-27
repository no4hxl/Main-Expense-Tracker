# Feature updates

This file tracks implemented features and planned improvements for the Personal
Expense Tracker. A planned item is not implemented until its status changes.

## Implemented

- Expense create, view, edit, and delete.
- Category create, rename, and delete, with protection for categories used by
  expenses.
- Monthly expense list, count, and total.
- Individual amounts entered and displayed in NGN; monthly totals converted to
  USD using ExchangeRate-API, with rates cached in SQLite and stale-rate
  warnings when the provider is unavailable.
- Responsive dashboard, HTMX updates, and persistent light/dark mode.

## Planned

### Import bank statements

- **Status:** Proposed; implementation not started.
- **Formats:** CSV and PDF.
- **Import flow:** Select a statement file, parse its transactions, preview the
  results, and let the user review them before saving.

Before implementation, decide:

- Which bank/export formats and PDF layouts to support.
- How to identify transaction date, description, debit, and credit columns.
- How to avoid importing duplicate transactions.
- Whether users can assign or change categories during review.
- How to handle password-protected, malformed, or unsupported files.
- File size limits, temporary-file cleanup, and confirmation that statement
  contents are processed locally and not sent to an external service.
