"""FastAPI routes and application setup for the personal expense tracker."""

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path as FilePath
from typing import Annotated, Generator

import httpx
from fastapi import Depends, FastAPI, Form, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from database import Base, create_database_engine, create_session_factory
from models import Category, ExchangeRate, Expense


TEMPLATE_DIRECTORY = FilePath(__file__).resolve().parent / "templates"
STATIC_DIRECTORY = FilePath(__file__).resolve().parent / "static"
templates = Jinja2Templates(directory=str(TEMPLATE_DIRECTORY))
STARTER_CATEGORIES = ("Food", "Transport", "Housing", "Other")
EXCHANGE_RATE_URL = "https://open.er-api.com/v6/latest/USD"
EXCHANGE_RATE_PAIR = "USD_NGN"
EXCHANGE_RATE_TIMEOUT_SECONDS = 5.0


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield one request-scoped database session and always close it afterward.

    Args:
        request: Incoming request whose application state contains the session
            factory.

    Yields:
        An open SQLAlchemy session for the current request.
    """
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


def parse_month(month: str | None) -> str:
    """Validate a YYYY-MM month value, defaulting to the current calendar month.

    Args:
        month: Month string from the request, or None to use today's month.

    Returns:
        A normalized YYYY-MM string.

    Raises:
        HTTPException: If the supplied month is not a real YYYY-MM value.
    """
    resolved_month = month or date.today().strftime("%Y-%m")
    try:
        parsed_month = datetime.strptime(resolved_month, "%Y-%m")
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail="Month must be a valid YYYY-MM value."
        ) from error
    if parsed_month.strftime("%Y-%m") != resolved_month:
        raise HTTPException(
            status_code=422, detail="Month must be a valid YYYY-MM value."
        )
    return resolved_month


def fetch_usd_to_ngn_rate() -> tuple[Decimal, datetime, datetime]:
    """Fetch and validate the provider's latest USD-to-NGN rate and refresh times.

    Returns:
        The NGN-per-USD rate, the provider's last update time, and its next
        scheduled update time, all timestamps normalized to naive UTC.

    Raises:
        httpx.HTTPError: If the provider cannot be reached or returns an HTTP
            error status.
        InvalidOperation, KeyError, OverflowError, TypeError, ValueError: If the
            provider response is invalid or contains unusable values.
    """
    response = httpx.get(
        EXCHANGE_RATE_URL, timeout=EXCHANGE_RATE_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("result") != "success":
        raise ValueError("The exchange-rate provider returned an unsuccessful result.")
    if payload.get("base_code") != "USD" or not isinstance(payload.get("rates"), dict):
        raise ValueError("The exchange-rate provider returned an unexpected currency pair.")

    rate = Decimal(str(payload["rates"]["NGN"]))
    if not rate.is_finite() or rate <= 0:
        raise ValueError("The exchange-rate provider returned an invalid NGN rate.")

    updated_at = datetime.fromtimestamp(
        int(payload["time_last_update_unix"]), tz=timezone.utc
    ).replace(tzinfo=None)
    next_update_at = datetime.fromtimestamp(
        int(payload["time_next_update_unix"]), tz=timezone.utc
    ).replace(tzinfo=None)
    if next_update_at <= datetime.now(timezone.utc).replace(tzinfo=None):
        raise ValueError("The exchange-rate provider returned an expired rate.")

    return rate, updated_at, next_update_at


def get_usd_to_ngn_rate(db: Session) -> tuple[Decimal, bool, datetime]:
    """Return a current cached rate, refresh it, or visibly fall back if stale.

    Args:
        db: Open database session used to read and persist the rate cache.

    Returns:
        The NGN-per-USD rate, whether a stale cached rate was used, and the
        provider's last update time.

    Raises:
        HTTPException: If the provider is unavailable and no cached rate exists.
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cached_rate = db.get(ExchangeRate, EXCHANGE_RATE_PAIR)
    if cached_rate is not None and cached_rate.next_update_at > now:
        return cached_rate.rate, False, cached_rate.provider_updated_at

    try:
        rate, updated_at, next_update_at = fetch_usd_to_ngn_rate()
    except (
        httpx.HTTPError,
        InvalidOperation,
        KeyError,
        OverflowError,
        TypeError,
        ValueError,
    ) as error:
        if cached_rate is not None:
            return cached_rate.rate, True, cached_rate.provider_updated_at
        raise HTTPException(
            status_code=503,
            detail=(
                "The exchange-rate provider is unavailable and no cached "
                "USD/NGN rate exists yet."
            ),
        ) from error

    if cached_rate is None:
        cached_rate = ExchangeRate(pair=EXCHANGE_RATE_PAIR, rate=rate)
        db.add(cached_rate)
    else:
        cached_rate.rate = rate
    cached_rate.provider_updated_at = updated_at
    cached_rate.next_update_at = next_update_at
    db.commit()
    return rate, False, updated_at


def dashboard_context(db: Session, month: str) -> dict[str, object]:
    """Load monthly NGN expenses and convert their sum using the latest FX rate.

    Args:
        db: Open database session used to query dashboard data.
        month: Validated calendar month in YYYY-MM format.

    Returns:
        Template values including individual NGN expenses, the monthly USD
        total rounded half up to cents, and rate freshness information.
    """
    month_start = datetime.strptime(month, "%Y-%m").date()
    if month_start.month == 12:
        next_month = date(month_start.year + 1, 1, 1)
    else:
        next_month = date(month_start.year, month_start.month + 1, 1)

    expenses = list(
        db.scalars(
            select(Expense)
            .where(Expense.spent_on >= month_start, Expense.spent_on < next_month)
            .order_by(Expense.spent_on.desc(), Expense.id.desc())
        )
    )
    categories = list(db.scalars(select(Category).order_by(Category.name)))
    total_ngn = sum((expense.amount for expense in expenses), Decimal("0.00"))
    ngn_per_usd, exchange_rate_stale, exchange_rate_updated_at = (
        get_usd_to_ngn_rate(db)
    )
    total_usd = (total_ngn / ngn_per_usd).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    return {
        "month": month,
        "expenses": expenses,
        "categories": categories,
        "total_usd": total_usd,
        "ngn_per_usd": ngn_per_usd,
        "exchange_rate_stale": exchange_rate_stale,
        "exchange_rate_updated_at": exchange_rate_updated_at,
        "expense_count": len(expenses),
        "today": date.today().isoformat(),
    }


def render_dashboard(
    request: Request,
    db: Session,
    month: str,
    *,
    error: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    """Render the dashboard fragment used by both full-page and HTMX requests.

    Args:
        request: Incoming request used by Jinja2 and to detect HTMX requests.
        db: Open database session used to load the dashboard data.
        month: Validated calendar month to show.
        error: Optional user-facing message to show above the dashboard.
        status_code: HTTP status code for the rendered response.

    Returns:
        The full dashboard page for normal requests or its replaceable fragment
        for HTMX requests.
    """
    context = {"request": request, **dashboard_context(db, month), "error": error}
    template_name = (
        "_dashboard.html"
        if request.headers.get("HX-Request", "").lower() == "true"
        else "index.html"
    )
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=context,
        status_code=status_code,
    )


def create_app(database_url: str | URL | None = None) -> FastAPI:
    """Build the FastAPI application, initialize its database, and register routes.

    Args:
        database_url: Optional database URL, primarily useful for isolated tests.
            If omitted, the configured environment or local SQLite file is used.

    Returns:
        A ready-to-serve FastAPI application.
    """
    app = FastAPI(title="Personal Expense Tracker")
    engine = create_database_engine(database_url)
    Base.metadata.create_all(bind=engine)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.mount(
        "/static",
        StaticFiles(directory=str(STATIC_DIRECTORY)),
        name="static",
    )
    with app.state.session_factory() as db:
        for category_name in STARTER_CATEGORIES:
            existing_category = db.scalar(
                select(Category).where(func.lower(Category.name) == category_name.lower())
            )
            if existing_category is None:
                db.add(Category(name=category_name))
        db.commit()

    @app.get("/", response_class=HTMLResponse)
    def home(
        request: Request,
        month: Annotated[str | None, Query()] = None,
        db: Session = Depends(get_db),
    ) -> HTMLResponse:
        """Show the full expense dashboard for the requested calendar month.

        Args:
            request: Incoming page request.
            month: Optional YYYY-MM month filter from the query string.
            db: Request-scoped database session.

        Returns:
            The rendered dashboard page.
        """
        return render_dashboard(request, db, parse_month(month))

    @app.get("/dashboard", response_class=HTMLResponse)
    def dashboard_fragment(
        request: Request,
        month: Annotated[str | None, Query()] = None,
        db: Session = Depends(get_db),
    ) -> HTMLResponse:
        """Return the dashboard fragment used by the HTMX month filter.

        Args:
            request: Incoming HTMX request.
            month: Optional YYYY-MM month filter from the query string.
            db: Request-scoped database session.

        Returns:
            A replaceable dashboard fragment.
        """
        return render_dashboard(request, db, parse_month(month))

    @app.post("/expenses", response_class=HTMLResponse)
    def create_expense(
        request: Request,
        title: Annotated[str, Form(min_length=1, max_length=100)],
        amount: Annotated[Decimal, Form(gt=0, max_digits=10, decimal_places=2)],
        spent_on: Annotated[date, Form()],
        category_id: Annotated[int, Form(gt=0)],
        description: Annotated[str, Form(max_length=500)] = "",
        db: Session = Depends(get_db),
    ) -> Response:
        """Validate and save an expense submitted from the dashboard form.

        Args:
            request: Incoming form request, possibly sent by HTMX.
            title: Short expense label.
            amount: Positive amount with no more than two decimal places.
            spent_on: Calendar date on which the expense occurred.
            category_id: Existing category selected by the user.
            description: Optional longer note for the expense.
            db: Request-scoped database session.

        Returns:
            The created expense's month as dashboard HTML or a normal-form
            redirect.

        Raises:
            HTTPException: If the selected category does not exist or the title
                contains only whitespace.
        """
        clean_title = title.strip()
        if not clean_title:
            raise HTTPException(status_code=422, detail="Expense title cannot be blank.")
        category = db.get(Category, category_id)
        if category is None:
            raise HTTPException(status_code=422, detail="Choose an existing category.")

        db.add(
            Expense(
                title=clean_title,
                amount=amount,
                spent_on=spent_on,
                description=description.strip(),
                category_id=category.id,
            )
        )
        db.commit()
        return _after_dashboard_change(request, db, spent_on.strftime("%Y-%m"))

    @app.get("/expenses/{expense_id}/edit", response_class=HTMLResponse)
    def edit_expense_form(
        request: Request,
        expense_id: Annotated[int, Path(gt=0)],
        db: Session = Depends(get_db),
    ) -> HTMLResponse:
        """Show the pre-filled form for editing one existing expense.

        Args:
            request: Incoming page request.
            expense_id: Database identifier of the expense to edit.
            db: Request-scoped database session.

        Returns:
            The rendered expense edit form.

        Raises:
            HTTPException: If no expense has the requested identifier.
        """
        expense = db.get(Expense, expense_id)
        if expense is None:
            raise HTTPException(status_code=404, detail="Expense not found.")
        return templates.TemplateResponse(
            request=request,
            name="expense_form.html",
            context={
                "request": request,
                "expense": expense,
                "categories": list(db.scalars(select(Category).order_by(Category.name))),
                "month": expense.spent_on.strftime("%Y-%m"),
            },
        )

    @app.post("/expenses/{expense_id}/edit")
    def update_expense(
        expense_id: Annotated[int, Path(gt=0)],
        title: Annotated[str, Form(min_length=1, max_length=100)],
        amount: Annotated[Decimal, Form(gt=0, max_digits=10, decimal_places=2)],
        spent_on: Annotated[date, Form()],
        category_id: Annotated[int, Form(gt=0)],
        description: Annotated[str, Form(max_length=500)] = "",
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        """Validate and update the selected expense, then return to its month.

        Args:
            expense_id: Database identifier of the expense to update.
            title: Replacement expense label.
            amount: Replacement positive amount with at most two decimal places.
            spent_on: Replacement date on which the expense occurred.
            category_id: Existing category selected by the user.
            description: Replacement optional note.
            db: Request-scoped database session.

        Returns:
            A redirect to the updated expense's calendar month.

        Raises:
            HTTPException: If the expense or selected category does not exist,
                or if the title contains only whitespace.
        """
        expense = db.get(Expense, expense_id)
        if expense is None:
            raise HTTPException(status_code=404, detail="Expense not found.")
        category = db.get(Category, category_id)
        if category is None:
            raise HTTPException(status_code=422, detail="Choose an existing category.")
        clean_title = title.strip()
        if not clean_title:
            raise HTTPException(status_code=422, detail="Expense title cannot be blank.")

        expense.title = clean_title
        expense.amount = amount
        expense.spent_on = spent_on
        expense.category_id = category.id
        expense.description = description.strip()
        db.commit()
        return RedirectResponse(
            url=f"/?month={spent_on.strftime('%Y-%m')}", status_code=303
        )

    @app.post("/expenses/{expense_id}/delete", response_class=HTMLResponse)
    def delete_expense(
        request: Request,
        expense_id: Annotated[int, Path(gt=0)],
        month: Annotated[str, Form()],
        db: Session = Depends(get_db),
    ) -> Response:
        """Delete the requested expense and refresh the selected dashboard month.

        Args:
            request: Incoming form request, possibly sent by HTMX.
            expense_id: Database identifier of the expense to delete.
            month: Dashboard month to retain after deletion.
            db: Request-scoped database session.

        Returns:
            Updated dashboard HTML for HTMX or a redirect for normal forms.

        Raises:
            HTTPException: If no expense has the requested identifier.
        """
        selected_month = parse_month(month)
        expense = db.get(Expense, expense_id)
        if expense is None:
            raise HTTPException(status_code=404, detail="Expense not found.")
        db.delete(expense)
        db.commit()
        return _after_dashboard_change(request, db, selected_month)

    @app.post("/categories", response_class=HTMLResponse)
    def create_category(
        request: Request,
        name: Annotated[str, Form(min_length=1, max_length=50)],
        month: Annotated[str, Form()],
        db: Session = Depends(get_db),
    ) -> Response:
        """Create a category unless its name is blank or already in use.

        Args:
            request: Incoming form request, possibly sent by HTMX.
            name: User-entered category name.
            month: Dashboard month to retain after saving.
            db: Request-scoped database session.

        Returns:
            Updated dashboard HTML or a normal-form redirect.

        Raises:
            HTTPException: If the category name contains only whitespace.
        """
        selected_month = parse_month(month)
        clean_name = name.strip()
        if not clean_name:
            raise HTTPException(status_code=422, detail="Category name cannot be blank.")
        duplicate = db.scalar(
            select(Category).where(func.lower(Category.name) == clean_name.lower())
        )
        if duplicate is not None:
            return render_dashboard(
                request,
                db,
                selected_month,
                error=f'The category "{clean_name}" already exists.',
                status_code=409,
            )
        db.add(Category(name=clean_name))
        db.commit()
        return _after_dashboard_change(request, db, selected_month)

    @app.post("/categories/{category_id}/edit", response_class=HTMLResponse)
    def update_category(
        request: Request,
        category_id: Annotated[int, Path(gt=0)],
        name: Annotated[str, Form(min_length=1, max_length=50)],
        month: Annotated[str, Form()],
        db: Session = Depends(get_db),
    ) -> Response:
        """Rename a category while preventing case-insensitive duplicate names.

        Args:
            request: Incoming form request, possibly sent by HTMX.
            category_id: Database identifier of the category to rename.
            name: Replacement category name.
            month: Dashboard month to retain after saving.
            db: Request-scoped database session.

        Returns:
            Updated dashboard HTML or a normal-form redirect.

        Raises:
            HTTPException: If the category does not exist or the replacement
                name contains only whitespace.
        """
        selected_month = parse_month(month)
        category = db.get(Category, category_id)
        if category is None:
            raise HTTPException(status_code=404, detail="Category not found.")
        clean_name = name.strip()
        if not clean_name:
            raise HTTPException(status_code=422, detail="Category name cannot be blank.")
        duplicate = db.scalar(
            select(Category).where(
                func.lower(Category.name) == clean_name.lower(),
                Category.id != category.id,
            )
        )
        if duplicate is not None:
            return render_dashboard(
                request,
                db,
                selected_month,
                error=f'The category "{clean_name}" already exists.',
                status_code=409,
            )
        category.name = clean_name
        db.commit()
        return _after_dashboard_change(request, db, selected_month)

    @app.post("/categories/{category_id}/delete", response_class=HTMLResponse)
    def delete_category(
        request: Request,
        category_id: Annotated[int, Path(gt=0)],
        month: Annotated[str, Form()],
        db: Session = Depends(get_db),
    ) -> Response:
        """Delete an unused category and reject deletion while expenses use it.

        Args:
            request: Incoming form request, possibly sent by HTMX.
            category_id: Database identifier of the category to delete.
            month: Dashboard month to retain after deletion.
            db: Request-scoped database session.

        Returns:
            Updated dashboard HTML or a normal-form redirect.

        Raises:
            HTTPException: If the category does not exist or still has expenses.
        """
        selected_month = parse_month(month)
        category = db.get(Category, category_id)
        if category is None:
            raise HTTPException(status_code=404, detail="Category not found.")
        linked_expense_count = db.scalar(
            select(func.count(Expense.id)).where(Expense.category_id == category.id)
        )
        if linked_expense_count:
            return render_dashboard(
                request,
                db,
                selected_month,
                error=(
                    f'Cannot delete "{category.name}" while it is assigned to '
                    f"{linked_expense_count} expense(s)."
                ),
                status_code=409,
            )
        db.delete(category)
        db.commit()
        return _after_dashboard_change(request, db, selected_month)

    return app


def _after_dashboard_change(
    request: Request, db: Session, month: str
) -> Response:
    """Refresh the dashboard after a successful create, update, or delete.

    Args:
        request: Incoming form request used to detect HTMX.
        db: Open session containing the committed database change.
        month: Validated calendar month to keep selected.

    Returns:
        Dashboard HTML for HTMX or a 303 redirect for regular browser forms.
    """
    if request.headers.get("HX-Request", "").lower() == "true":
        return render_dashboard(request, db, month)
    return RedirectResponse(url=f"/?month={month}", status_code=303)


app = create_app()
