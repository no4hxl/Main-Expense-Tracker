"""SQLAlchemy models for expense tracking and expense categories."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class Category(Base):
    """Represent a user-visible label that can group related expenses."""

    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    expenses: Mapped[list["Expense"]] = relationship(back_populates="category")


class Expense(Base):
    """Represent a single dated expense and the category assigned to it."""

    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(100))
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    spent_on: Mapped[date] = mapped_column(Date, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"), index=True)
    category: Mapped[Category] = relationship(back_populates="expenses")


class ExchangeRate(Base):
    """Cache the latest successful USD-to-NGN rate and provider refresh times."""

    __tablename__ = "exchange_rates"

    pair: Mapped[str] = mapped_column(String(7), primary_key=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    provider_updated_at: Mapped[datetime] = mapped_column(DateTime())
    next_update_at: Mapped[datetime] = mapped_column(DateTime())
