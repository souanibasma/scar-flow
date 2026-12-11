"""Normalized schema. Money is BIGINT millimes (1 TND = 1000). Timestamps are timezone-aware.

Business rules that must never be broken are also enforced here (CHECK / UNIQUE), so a bug in
application code is rejected by PostgreSQL instead of corrupting stock or money.
"""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Sequence, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

TS = DateTime(timezone=True)


class Base(DeclarativeBase):
    type_annotation_map = {datetime: TS, dict: JSONB, list: JSONB, str: Text}


state_version = Sequence("state_version", metadata=Base.metadata)
order_number_seq = Sequence("order_number_seq", start=1001, metadata=Base.metadata)
transfer_number_seq = Sequence("transfer_number_seq", start=1001, metadata=Base.metadata)


def pk():
    return mapped_column(Integer, primary_key=True)


def fk(t, **k):
    return mapped_column(ForeignKey(t), index=True, **k)


def one_of(col, *values):
    return CheckConstraint(f"{col} in ({', '.join(repr(v) for v in values)})", name=f"ck_{col}")


# ── users ────────────────────────────────────────────────
class User(Base):
    __tablename__ = "users"
    __table_args__ = (one_of("role", "owner", "member"), one_of("status", "active", "pending", "disabled"))
    id: Mapped[int] = pk()
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str]
    password_hash: Mapped[str | None]  # None for accounts created with Google only
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True)
    role: Mapped[str] = mapped_column(default="member", server_default="member")
    status: Mapped[str] = mapped_column(default="pending", server_default="active")
    last_login_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PasswordReset(Base):
    __tablename__ = "password_resets"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class ShopifyConnection(Base):
    """Token obtained by the OAuth install flow (stores outside the app's organization). Encrypted."""
    __tablename__ = "shopify_connection"
    shop: Mapped[str] = mapped_column(String(255), primary_key=True)
    secrets: Mapped[str]
    scope: Mapped[str] = mapped_column(default="")
    expires_at: Mapped[datetime | None]
    refresh_expires_at: Mapped[datetime | None]
    connected_at: Mapped[datetime] = mapped_column(server_default=func.now())


class UserSession(Base):
    __tablename__ = "user_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]


class AppSettings(Base):
    __tablename__ = "app_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_single_row"), one_of("data_mode", "empty", "demo", "live"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    data_mode: Mapped[str] = mapped_column(default="empty")
    opening_cash: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_charged: Mapped[int] = mapped_column(BigInteger, default=8000)
    transit_alert_days: Mapped[int] = mapped_column(default=6)
    company_name: Mapped[str] = mapped_column(default="SCAR")
    phone: Mapped[str] = mapped_column(default="")
    address: Mapped[str] = mapped_column(default="Tunisia")
    seeded_at: Mapped[datetime] = mapped_column(server_default=func.now())


# ── catalog ──────────────────────────────────────────────
class Product(Base):
    __tablename__ = "products"
    __table_args__ = (one_of("gender", "Men", "Women", "Unisex"), CheckConstraint("price >= 0 and cost >= 0", name="ck_money"))
    id: Mapped[int] = pk()
    name: Mapped[str]
    category: Mapped[str]
    gender: Mapped[str]
    collection: Mapped[str] = mapped_column(default="SCAR")
    image: Mapped[str] = mapped_column(default="")
    cost: Mapped[int] = mapped_column(BigInteger)
    price: Mapped[int] = mapped_column(BigInteger)
    archived: Mapped[bool] = mapped_column(default=False)
    restockable: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime]
    shopify_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)


class Variant(Base):
    __tablename__ = "product_variants"
    id: Mapped[int] = pk()
    product_id: Mapped[int] = fk("products.id")
    color: Mapped[str]
    size: Mapped[str]
    sku: Mapped[str] = mapped_column(String(120), unique=True)
    min_stock: Mapped[int] = mapped_column(default=3)
    archived: Mapped[bool] = mapped_column(default=False)
    price: Mapped[int | None] = mapped_column(BigInteger)  # overrides product price
    cost: Mapped[int | None] = mapped_column(BigInteger)
    shopify_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    shopify_sku: Mapped[str | None]  # informative: Shopify SKUs may be empty or duplicated
    product: Mapped[Product] = relationship()


# ── inventory ────────────────────────────────────────────
class Inventory(Base):
    """One row per variant: the unit of locking. available = main - reserved."""
    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("main >= 0 and returns >= 0 and damaged >= 0 and reserved >= 0", name="ck_non_negative"),
        CheckConstraint("reserved <= main", name="ck_no_oversell"),
    )
    variant_id: Mapped[int] = mapped_column(ForeignKey("product_variants.id", ondelete="CASCADE"), primary_key=True)
    main: Mapped[int] = mapped_column(default=0)
    returns: Mapped[int] = mapped_column(default=0)
    damaged: Mapped[int] = mapped_column(default=0)
    reserved: Mapped[int] = mapped_column(default=0)


class Movement(Base):
    __tablename__ = "inventory_movements"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_qty"),
        one_of("type", "purchase", "adjustment", "shipment", "return_to_agency", "return_received", "damaged", "transfer"),
        # A given order can ship, come back, or be received only once per variant.
        Index("uq_movement_once_per_order", "order_id", "variant_id", "type", unique=True, postgresql_where=text("order_id is not null")),
    )
    id: Mapped[int] = pk()
    date: Mapped[datetime] = mapped_column(index=True)
    variant_id: Mapped[int] = fk("product_variants.id")
    qty: Mapped[int]
    from_loc: Mapped[str]
    to_loc: Mapped[str]
    type: Mapped[str]
    order_id: Mapped[int | None] = fk("orders.id")
    note: Mapped[str | None]
    user: Mapped[str]
    main_after: Mapped[int]
    returns_after: Mapped[int]


class Reservation(Base):
    __tablename__ = "inventory_reservations"
    __table_args__ = (
        one_of("status", "active", "consumed", "released"), CheckConstraint("qty > 0", name="ck_qty"),
        Index("uq_active_reservation", "order_id", "variant_id", unique=True, postgresql_where=text("status = 'active'")),
    )
    id: Mapped[int] = pk()
    order_id: Mapped[int] = fk("orders.id")
    variant_id: Mapped[int] = fk("product_variants.id")
    qty: Mapped[int]
    status: Mapped[str]
    created_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]


# ── delivery companies ───────────────────────────────────
class Carrier(Base):
    __tablename__ = "delivery_companies"
    id: Mapped[int] = pk()
    name: Mapped[str] = mapped_column(String(120), unique=True)
    fee: Mapped[int] = mapped_column(BigInteger)
    return_fee: Mapped[int] = mapped_column(BigInteger)
    pay_days: Mapped[int]
    phone: Mapped[str] = mapped_column(default="")
    active: Mapped[bool] = mapped_column(default=True)
    # "Not assigned yet": holds imported orders until the owner picks a real company. Cannot ship.
    placeholder: Mapped[bool] = mapped_column(default=False, server_default="false")


class CarrierIntegration(Base):
    """API connection of one delivery company. `secrets` is encrypted and never leaves the server."""
    __tablename__ = "delivery_integrations"
    carrier_id: Mapped[int] = mapped_column(ForeignKey("delivery_companies.id", ondelete="CASCADE"), primary_key=True)
    connector: Mapped[str] = mapped_column(default="generic_rest")
    enabled: Mapped[bool] = mapped_column(default=False)
    config: Mapped[dict] = mapped_column(default=dict)
    secrets: Mapped[str | None]
    secret_hints: Mapped[dict] = mapped_column(default=dict)
    last_test_at: Mapped[datetime | None]
    last_test_ok: Mapped[bool | None]
    last_test_message: Mapped[str | None]
    last_sync_at: Mapped[datetime | None]
    last_error: Mapped[str | None]


# ── orders ───────────────────────────────────────────────
class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        one_of("status", "new", "confirmed", "preparing", "ready", "collected", "at_agency", "in_transit", "out_for_delivery", "delivered", "return_requested", "return_in_transit", "return_at_agency", "returned", "cancelled"),
        one_of("finance", "expected", "held", "transfer_pending", "partial", "received", "reconciled", "adjusted"),
        one_of("source", "shopify", "manual"), CheckConstraint("received >= 0", name="ck_received"),
    )
    id: Mapped[int] = pk()
    number: Mapped[str] = mapped_column(String(40), unique=True)
    source: Mapped[str]
    shopify_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    shopify_updated_at: Mapped[datetime | None]
    customer: Mapped[str]
    phone: Mapped[str]
    address: Mapped[str] = mapped_column(default="")
    city: Mapped[str] = mapped_column(default="")
    shipping_charged: Mapped[int] = mapped_column(BigInteger)
    adjustment: Mapped[int] = mapped_column(BigInteger, default=0)  # order-level discount/rounding so COD equals the source total
    status: Mapped[str] = mapped_column(index=True)
    finance: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(index=True)
    paid_at: Mapped[datetime | None]
    return_at: Mapped[datetime | None]
    return_agency_at: Mapped[datetime | None]
    return_received_at: Mapped[datetime | None]
    return_fee: Mapped[int | None] = mapped_column(BigInteger)
    received: Mapped[int] = mapped_column(BigInteger, default=0)
    refund_amount: Mapped[int | None] = mapped_column(BigInteger)
    refund_date: Mapped[datetime | None]
    gap_accepted: Mapped[int | None] = mapped_column(BigInteger)
    reserved: Mapped[bool] = mapped_column(Boolean, default=False)
    items: Mapped[list["OrderItem"]] = relationship(cascade="all, delete-orphan", order_by="OrderItem.id")
    history: Mapped[list["StatusHistory"]] = relationship(cascade="all, delete-orphan", order_by="StatusHistory.id")
    shipment: Mapped["Shipment"] = relationship(cascade="all, delete-orphan", uselist=False)


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_qty"),)
    id: Mapped[int] = pk()
    order_id: Mapped[int] = fk("orders.id")
    variant_id: Mapped[int] = fk("product_variants.id")
    qty: Mapped[int]
    price: Mapped[int] = mapped_column(BigInteger)  # frozen at order time
    cost: Mapped[int] = mapped_column(BigInteger)


class Shipment(Base):
    __tablename__ = "shipments"
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    carrier_id: Mapped[int] = fk("delivery_companies.id")
    fee: Mapped[int] = mapped_column(BigInteger)
    tracking: Mapped[str | None]
    collected_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    external_status: Mapped[str | None]
    synced_at: Mapped[datetime | None]
    __table_args__ = (Index("uq_tracking", "carrier_id", "tracking", unique=True, postgresql_where=text("tracking is not null")),)


class StatusHistory(Base):
    __tablename__ = "order_status_history"
    __table_args__ = (one_of("kind", "status", "finance", "note", "call"),)
    id: Mapped[int] = pk()
    order_id: Mapped[int] = fk("orders.id")
    date: Mapped[datetime]
    kind: Mapped[str]
    value: Mapped[str]
    user: Mapped[str]


class Shortage(Base):
    __tablename__ = "stock_shortages"
    __table_args__ = (
        one_of("resolution", "open", "restocked", "partial", "substituted", "cancelled"),
        Index("uq_open_shortage", "order_id", unique=True, postgresql_where=text("resolution = 'open'")),
    )
    id: Mapped[int] = pk()
    order_id: Mapped[int] = fk("orders.id")
    date: Mapped[datetime]
    order_value: Mapped[int] = mapped_column(BigInteger)
    resolution: Mapped[str] = mapped_column(default="open")
    resolved_at: Mapped[datetime | None]
    lost_value: Mapped[int] = mapped_column(BigInteger, default=0)
    lines: Mapped[list["ShortageLine"]] = relationship(cascade="all, delete-orphan", order_by="ShortageLine.id")


class ShortageLine(Base):
    __tablename__ = "stock_shortage_lines"
    id: Mapped[int] = pk()
    shortage_id: Mapped[int] = fk("stock_shortages.id")
    variant_id: Mapped[int] = fk("product_variants.id")
    requested: Mapped[int]
    available: Mapped[int]
    missing: Mapped[int]
    price: Mapped[int] = mapped_column(BigInteger)


# ── money ────────────────────────────────────────────────
class Transfer(Base):
    __tablename__ = "payment_transfers"
    __table_args__ = (one_of("status", "announced", "received", "reconciled"),)
    id: Mapped[int] = pk()
    ref: Mapped[str] = mapped_column(String(80), unique=True)
    carrier_id: Mapped[int] = fk("delivery_companies.id")
    status: Mapped[str]
    announced_at: Mapped[datetime]
    received_at: Mapped[datetime | None]
    reconciled_at: Mapped[datetime | None]
    lines: Mapped[list["TransferLine"]] = relationship(cascade="all, delete-orphan", order_by="TransferLine.id")


class TransferLine(Base):
    __tablename__ = "payment_transfer_lines"
    __table_args__ = (
        CheckConstraint("received >= 0 and received <= expected", name="ck_amounts"),
        Index("uq_line_per_transfer", "transfer_id", "order_id", unique=True),
        # An order can be in only one pending transfer: no double counting.
        Index("uq_order_in_one_open_transfer", "order_id", unique=True, postgresql_where=text("open")),
    )
    id: Mapped[int] = pk()
    transfer_id: Mapped[int] = fk("payment_transfers.id")
    order_id: Mapped[int] = fk("orders.id")
    expected: Mapped[int] = mapped_column(BigInteger)
    received: Mapped[int] = mapped_column(BigInteger, default=0)
    open: Mapped[bool] = mapped_column(Boolean, default=True)


class FinancialTransaction(Base):
    """Immutable cash journal of order-related money. dedupe_key makes every event bookable only once."""
    __tablename__ = "financial_transactions"
    __table_args__ = (one_of("type", "transfer", "refund", "return_fee", "gap_accepted"),)
    id: Mapped[int] = pk()
    date: Mapped[datetime] = mapped_column(index=True)
    type: Mapped[str]
    amount: Mapped[int] = mapped_column(BigInteger)
    order_id: Mapped[int | None] = fk("orders.id")
    transfer_id: Mapped[int | None] = fk("payment_transfers.id")
    dedupe_key: Mapped[str] = mapped_column(String(120), unique=True)


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (one_of("kind", "fixed", "variable"), one_of("recurrence", "none", "weekly", "monthly", "yearly"), CheckConstraint("amount > 0", name="ck_amount"))
    id: Mapped[int] = pk()
    name: Mapped[str]
    category: Mapped[str]
    amount: Mapped[int] = mapped_column(BigInteger)
    date: Mapped[datetime]
    description: Mapped[str] = mapped_column(default="")
    kind: Mapped[str]
    recurrence: Mapped[str] = mapped_column(default="none")
    end_date: Mapped[datetime | None]


# ── operations, integrations, AI ─────────────────────────
class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = pk()
    date: Mapped[datetime] = mapped_column(index=True)
    user: Mapped[str]
    action: Mapped[str]
    target: Mapped[str]


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SyncRun(Base):
    __tablename__ = "sync_runs"
    id: Mapped[int] = pk()
    source: Mapped[str] = mapped_column(index=True)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    ok: Mapped[bool | None]
    summary: Mapped[dict] = mapped_column(default=dict)
    error: Mapped[str | None]


class ImportIssue(Base):
    """Something external we refused to guess about: shown to the user for a manual decision."""
    __tablename__ = "import_issues"
    __table_args__ = (Index("uq_issue", "source", "external_id", "code", unique=True),)
    id: Mapped[int] = pk()
    source: Mapped[str]
    external_id: Mapped[str]
    label: Mapped[str]
    code: Mapped[str]
    message: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    resolved: Mapped[bool] = mapped_column(default=False)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    topic: Mapped[str]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ForecastSnapshot(Base):
    __tablename__ = "forecasts"
    __table_args__ = (Index("uq_forecast_day", "made_on", "month", unique=True),)
    id: Mapped[int] = pk()
    made_on: Mapped[str] = mapped_column(String(10))
    month: Mapped[str] = mapped_column(String(7))
    data: Mapped[dict]


class Conversation(Base):
    __tablename__ = "ai_conversations"
    id: Mapped[int] = pk()
    user_id: Mapped[int] = fk("users.id")
    title: Mapped[str]
    context: Mapped[dict] = mapped_column(default=dict)  # memory of the offline engine
    updated_at: Mapped[datetime]


class ChatMessage(Base):
    __tablename__ = "ai_messages"
    id: Mapped[int] = pk()
    conversation_id: Mapped[int] = mapped_column(ForeignKey("ai_conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str]
    text: Mapped[str]  # what the user sees
    payload: Mapped[list | None]  # provider blocks, replayed unchanged
    engine: Mapped[str | None]
    sources: Mapped[list] = mapped_column(default=list)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
