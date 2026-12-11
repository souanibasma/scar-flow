"""Write API: a typed list of commands executed in ONE database transaction (all or nothing)."""
from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from . import operations as op
from . import orders as od
from .core import Ctx

Id = Annotated[int, Field(strict=False)]
Money = Annotated[int, Field(ge=-10**12, le=10**12)]
Qty = Annotated[int, Field(ge=-100000, le=100000)]
Text = Annotated[str, Field(max_length=2000)]


class Cmd(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    def args(self):
        return self.model_dump(exclude={"type"})


class Line(Cmd):
    variant_id: Id
    qty: Qty
    price: Money | None = None


class CreateOrder(Cmd):
    type: Literal["createOrder"]
    customer: Text
    phone: Text
    address: Text = ""
    city: Text = ""
    items: list[Line]
    carrier_id: Id
    shipping_charged: Annotated[Money, Field(ge=0)] | None = None

    def run(self, c):
        items = [{"variant_id": i.variant_id, "qty": i.qty, **({"price": i.price} if i.price is not None and i.price >= 0 else {})} for i in self.items]
        return str(od.create_order(c, **{**self.args(), "items": items}).id)


class SetStatus(Cmd):
    type: Literal["setStatus"]
    order_id: Id
    to: str

    def run(self, c):
        od.set_status(c, self.order_id, self.to)


class ReceiveReturn(Cmd):
    type: Literal["receiveReturn"]
    order_id: Id
    damaged: dict[int, int] = {}

    def run(self, c):
        od.receive_return(c, self.order_id, self.damaged)


class OrderOnly(Cmd):
    type: Literal["retryReservation", "fulfillPartially"]
    order_id: Id

    def run(self, c):
        (od.retry_reservation if self.type == "retryReservation" else od.fulfill_partially)(c, self.order_id)


class Substitute(Cmd):
    type: Literal["substitute"]
    order_id: Id
    from_variant: Id
    to_variant: Id

    def run(self, c):
        od.substitute(c, self.order_id, self.from_variant, self.to_variant)


class AddNote(Cmd):
    type: Literal["addNote"]
    order_id: Id
    text: Text
    kind: Literal["note", "call"] = "note"

    def run(self, c):
        od.add_note(c, self.order_id, self.text, self.kind)


class UpdateDetails(Cmd):
    type: Literal["updateDetails"]
    order_id: Id
    customer: Text
    phone: Text
    address: Text
    city: Text
    carrier_id: Id
    tracking: Text | None = None

    def run(self, c):
        od.update_details(c, **self.args())


class AdjustStock(Cmd):
    type: Literal["adjustStock"]
    variant_id: Id
    delta: Qty
    note: Text
    purchase: bool = False
    location: Literal["main", "returns"] = "main"

    def run(self, c):
        op.adjust_stock(c, **self.args())


class SetStockCount(Cmd):
    type: Literal["setStockCount"]
    variant_id: Id
    counted: Annotated[int, Field(ge=0, le=100000)]
    note: Text
    location: Literal["main", "returns"] = "main"

    def run(self, c):
        op.set_stock_count(c, **self.args())


class StockOp(Cmd):
    type: Literal["markDamaged", "addReturnStock", "transferReturnsToMain"]
    variant_id: Id
    qty: Qty
    note: Text

    def run(self, c):
        {"markDamaged": op.mark_damaged, "addReturnStock": op.add_return_stock, "transferReturnsToMain": op.transfer_returns_to_main}[self.type](c, **self.args())


class AnnounceTransfer(Cmd):
    type: Literal["announceTransfer"]
    carrier_id: Id
    order_ids: list[Id]
    ref: Text | None = None

    def run(self, c):
        return str(op.announce_transfer(c, **self.args()).id)


class ReceiveTransfer(Cmd):
    type: Literal["receiveTransfer"]
    transfer_id: Id
    amounts: dict[int, Money] = {}

    def run(self, c):
        op.receive_transfer(c, self.transfer_id, self.amounts)


class ReconcileTransfer(Cmd):
    type: Literal["reconcileTransfer"]
    transfer_id: Id
    accept_gaps: bool = False

    def run(self, c):
        op.reconcile_transfer(c, **self.args())


class VariantIn(Cmd):
    id: Id | None = None
    color: Text
    size: Text
    sku: Annotated[str, Field(max_length=120)]
    min_stock: Annotated[int, Field(ge=0, le=100000)] = 3
    initial: Annotated[int, Field(ge=0, le=100000)] = 0


class SaveProduct(Cmd):
    type: Literal["saveProduct"]
    id: Id | None = None
    name: Text
    category: Text
    gender: Literal["Men", "Women", "Unisex"]
    image: Annotated[str, Field(max_length=400_000, pattern=r"^(https://|data:image/(png|jpeg|webp);base64,|$)")] = ""
    cost: Money
    price: Money
    variants: list[VariantIn]

    def run(self, c):
        return str(op.save_product(c, **self.args()).id)


class ProductOp(Cmd):
    type: Literal["setArchived", "deleteProduct"]
    product_id: Id
    archived: bool = True

    def run(self, c):
        op.set_archived(c, self.product_id, self.archived) if self.type == "setArchived" else op.delete_product(c, self.product_id)


class SaveExpense(Cmd):
    type: Literal["saveExpense"]
    id: Id | None = None
    name: Text
    category: Text
    amount: Money
    date: datetime
    description: Text = ""
    kind: Literal["fixed", "variable"]
    recurrence: Literal["none", "weekly", "monthly", "yearly"] = "none"
    end_date: datetime | None = None

    def run(self, c):
        op.save_expense(c, **self.args())


class DeleteExpense(Cmd):
    type: Literal["deleteExpense"]
    expense_id: Id

    def run(self, c):
        op.delete_expense(c, self.expense_id)


class SaveCarrier(Cmd):
    type: Literal["saveCarrier"]
    id: Id | None = None
    name: Annotated[str, Field(max_length=120)]
    fee: Money
    return_fee: Money
    pay_days: Annotated[int, Field(ge=0, le=365)]
    phone: Text = ""
    active: bool = True

    def run(self, c):
        return str(op.save_carrier(c, **self.args()).id)


class UpdateSettings(Cmd):
    type: Literal["updateSettings"]
    opening_cash: Money
    shipping_charged: Money
    transit_alert_days: Annotated[int, Field(ge=1, le=365)]
    company_name: Text
    phone: Text
    address: Text

    def run(self, c):
        op.update_settings(c, **self.args())


Command = Annotated[Union[CreateOrder, SetStatus, ReceiveReturn, OrderOnly, Substitute, AddNote, UpdateDetails, AdjustStock, SetStockCount, StockOp, AnnounceTransfer, ReceiveTransfer, ReconcileTransfer, SaveProduct, ProductOp, SaveExpense, DeleteExpense, SaveCarrier, UpdateSettings], Field(discriminator="type")]


def execute(c: Ctx, commands: list) -> list:
    out = [cmd.run(c) for cmd in commands]
    c.s.flush()
    return out
