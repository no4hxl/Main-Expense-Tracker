"""Focused integration tests for expense, category, and dashboard behavior."""

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from main import create_app
from models import Category, ExchangeRate, Expense


@pytest.fixture
def client(tmp_path):
    """Create a test client backed by an isolated temporary SQLite database.

    Args:
        tmp_path: Pytest-provided temporary directory for test database files.

    Yields:
        A FastAPI test client whose database is isolated from other tests.
    """
    database_file = tmp_path / "test_expenses.db"
    application = create_app(f"sqlite:///{database_file.as_posix()}")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with application.state.session_factory() as db:
        db.add(
            ExchangeRate(
                pair="USD_NGN",
                rate=Decimal("1300"),
                provider_updated_at=now - timedelta(hours=1),
                next_update_at=now + timedelta(hours=12),
            )
        )
        db.commit()
    with TestClient(application) as test_client:
        yield test_client
    application.state.engine.dispose()


def _category_id(client: TestClient, name: str = "Food") -> int:
    """Look up a seeded category identifier through the app's session factory.

    Args:
        client: Test client providing access to the application state.
        name: Name of the seeded category to find.

    Returns:
        The database identifier of the requested category.
    """
    with client.app.state.session_factory() as db:
        category = db.scalar(select(Category).where(Category.name == name))
        assert category is not None
        return category.id


def test_expense_can_be_created_edited_and_deleted(client: TestClient) -> None:
    """Verify the full expense CRUD flow and its reflected dashboard values.

    Args:
        client: Test client backed by an isolated SQLite database.
    """
    category_id = _category_id(client)
    create_response = client.post(
        "/expenses",
        data={
            "title": "Lunch",
            "amount": "13000.00",
            "spent_on": "2026-05-12",
            "category_id": str(category_id),
            "description": "Team meal",
        },
        follow_redirects=False,
    )

    assert create_response.status_code == 303
    dashboard = client.get("/?month=2026-05")
    assert "Lunch" in dashboard.text
    assert "$10.00" in dashboard.text
    assert "₦13000.00" in dashboard.text
    assert re.search(r"Number of expenses\s*</p>\s*<p[^>]*>1</p>", dashboard.text)

    with client.app.state.session_factory() as db:
        expense = db.scalar(select(Expense).where(Expense.title == "Lunch"))
        assert expense is not None
        expense_id = expense.id

    update_response = client.post(
        f"/expenses/{expense_id}/edit",
        data={
            "title": "Dinner",
            "amount": "26000.00",
            "spent_on": "2026-05-13",
            "category_id": str(category_id),
            "description": "",
        },
        follow_redirects=False,
    )
    assert update_response.status_code == 303
    assert "Dinner" in client.get("/?month=2026-05").text
    assert "$20.00" in client.get("/?month=2026-05").text
    assert "₦26000.00" in client.get("/?month=2026-05").text

    delete_response = client.post(
        f"/expenses/{expense_id}/delete",
        data={"month": "2026-05"},
        follow_redirects=False,
    )
    assert delete_response.status_code == 303
    assert "No expenses for this month yet." in client.get("/?month=2026-05").text


def test_month_filter_and_htmx_create_update_summary(client: TestClient) -> None:
    """Verify monthly totals are isolated and HTMX gets a refreshed fragment.

    Args:
        client: Test client backed by an isolated SQLite database.
    """
    category_id = _category_id(client)
    for title, amount, spent_on in (
        ("May purchase", "130000.00", "2026-05-31"),
        ("May snack", "65000.00", "2026-05-15"),
        ("June purchase", "32500.00", "2026-06-01"),
    ):
        response = client.post(
            "/expenses",
            data={
                "title": title,
                "amount": amount,
                "spent_on": spent_on,
                "category_id": str(category_id),
            },
            headers={"HX-Request": "true"},
        )
        assert response.status_code == 200
        assert 'id="dashboard"' in response.text

    may_dashboard = client.get("/?month=2026-05")
    june_dashboard = client.get("/?month=2026-06")
    assert "$150.00" in may_dashboard.text
    assert "₦130000.00" in may_dashboard.text
    assert re.search(
        r"Number of expenses\s*</p>\s*<p[^>]*>2</p>", may_dashboard.text
    )
    assert "May purchase" in may_dashboard.text
    assert "May snack" in may_dashboard.text
    assert "June purchase" not in may_dashboard.text
    assert "$25.00" in june_dashboard.text
    assert "₦32500.00" in june_dashboard.text
    assert re.search(
        r"Number of expenses\s*</p>\s*<p[^>]*>1</p>", june_dashboard.text
    )
    assert "May purchase" not in june_dashboard.text


def test_categories_cannot_be_duplicated_or_deleted_while_in_use(
    client: TestClient,
) -> None:
    """Verify category name uniqueness and protection for linked expenses.

    Args:
        client: Test client backed by an isolated SQLite database.
    """
    category_id = _category_id(client)
    duplicate_response = client.post(
        "/categories",
        data={"name": "food", "month": "2026-05"},
        headers={"HX-Request": "true"},
    )
    assert duplicate_response.status_code == 409
    assert "already exists" in duplicate_response.text

    with client.app.state.session_factory() as db:
        db.add(
            Expense(
                title="Groceries",
                amount=Decimal("20.00"),
                spent_on=date(2026, 5, 10),
                category_id=category_id,
            )
        )
        db.commit()

    delete_response = client.post(
        f"/categories/{category_id}/delete",
        data={"month": "2026-05"},
        headers={"HX-Request": "true"},
    )
    assert delete_response.status_code == 409
    assert "Cannot delete" in delete_response.text


def test_category_can_be_created_renamed_and_deleted(client: TestClient) -> None:
    """Verify an unused category can complete its full management lifecycle.

    Args:
        client: Test client backed by an isolated SQLite database.
    """
    create_response = client.post(
        "/categories",
        data={"name": "Books", "month": "2026-05"},
        follow_redirects=False,
    )
    assert create_response.status_code == 303

    with client.app.state.session_factory() as db:
        category = db.scalar(select(Category).where(Category.name == "Books"))
        assert category is not None
        category_id = category.id

    rename_response = client.post(
        f"/categories/{category_id}/edit",
        data={"name": "Reading", "month": "2026-05"},
        follow_redirects=False,
    )
    assert rename_response.status_code == 303

    delete_response = client.post(
        f"/categories/{category_id}/delete",
        data={"month": "2026-05"},
        follow_redirects=False,
    )
    assert delete_response.status_code == 303
    with client.app.state.session_factory() as db:
        assert db.get(Category, category_id) is None


def test_invalid_month_is_reported_to_the_client(client: TestClient) -> None:
    """Verify malformed month filters return a validation error.

    Args:
        client: Test client backed by an isolated SQLite database.
    """
    response = client.get("/?month=2026-13")

    assert response.status_code == 422
    assert "valid YYYY-MM" in response.text

    non_padded_month_response = client.get("/?month=2026-5")
    assert non_padded_month_response.status_code == 422


def test_expired_exchange_rate_refreshes_from_provider(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refresh an expired cached rate from the external provider and persist it.

    Args:
        client: Test client backed by an isolated SQLite database.
        monkeypatch: Pytest helper for replacing the external HTTP request.
    """
    provider_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    provider_next_update = provider_updated_at + timedelta(days=1)
    provider_response = Mock()
    provider_response.json.return_value = {
        "result": "success",
        "base_code": "USD",
        "rates": {"NGN": 1400},
        "time_last_update_unix": int(
            provider_updated_at.replace(tzinfo=timezone.utc).timestamp()
        ),
        "time_next_update_unix": int(
            provider_next_update.replace(tzinfo=timezone.utc).timestamp()
        ),
    }
    monkeypatch.setattr(main.httpx, "get", Mock(return_value=provider_response))

    with client.app.state.session_factory() as db:
        cached_rate = db.get(ExchangeRate, "USD_NGN")
        assert cached_rate is not None
        cached_rate.next_update_at = datetime(2020, 1, 1)
        db.commit()

    response = client.get("/")

    assert response.status_code == 200
    assert "₦1400.00 per $1" in response.text
    with client.app.state.session_factory() as db:
        refreshed_rate = db.get(ExchangeRate, "USD_NGN")
        assert refreshed_rate is not None
        assert refreshed_rate.rate == Decimal("1400")


def test_stale_exchange_rate_is_used_with_warning_when_provider_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the dashboard usable with a visible warning when refresh fails.

    Args:
        client: Test client backed by an isolated SQLite database.
        monkeypatch: Pytest helper for replacing the external HTTP request.
    """
    monkeypatch.setattr(
        main.httpx,
        "get",
        Mock(side_effect=httpx.ConnectError("Provider is unreachable.")),
    )
    with client.app.state.session_factory() as db:
        cached_rate = db.get(ExchangeRate, "USD_NGN")
        assert cached_rate is not None
        cached_rate.next_update_at = datetime(2020, 1, 1)
        db.commit()

    response = client.get("/")

    assert response.status_code == 200
    assert "Rate service unavailable. Using cached rate" in response.text
    assert "₦1300.00 per $1" in response.text


def test_exchange_rate_failure_without_cache_returns_service_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Return an explicit service error when no rate can be fetched or reused.

    Args:
        client: Test client backed by an isolated SQLite database.
        monkeypatch: Pytest helper for replacing the external HTTP request.
    """
    monkeypatch.setattr(
        main.httpx,
        "get",
        Mock(side_effect=httpx.ConnectError("Provider is unreachable.")),
    )
    with client.app.state.session_factory() as db:
        cached_rate = db.get(ExchangeRate, "USD_NGN")
        assert cached_rate is not None
        db.delete(cached_rate)
        db.commit()

    response = client.get("/")

    assert response.status_code == 503
    assert "no cached USD/NGN rate exists" in response.json()["detail"]


def test_theme_toggle_is_rendered_and_its_script_is_served(
    client: TestClient,
) -> None:
    """Verify the theme control is present and its JavaScript is accessible.

    Args:
        client: Test client backed by an isolated SQLite database.
    """
    page_response = client.get("/")
    script_response = client.get("/static/theme.js")

    assert page_response.status_code == 200
    assert 'id="theme-toggle"' in page_response.text
    assert 'id="month-picker-button"' in page_response.text
    assert script_response.status_code == 200
    assert 'localStorage.setItem("expense-tracker-theme"' in script_response.text
