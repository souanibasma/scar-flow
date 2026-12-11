"""Contract every delivery connector fulfils. Adding a company with an unusual API = one new file implementing
this class plus one line in registry.py. The rest of the application (finance, orders, UI) does not change."""
from abc import ABC, abstractmethod
from dataclasses import dataclass


class ConnectorError(Exception):
    pass


@dataclass
class ParcelStatus:
    external: str          # the company's own wording, shown as is
    internal: str | None   # SCAR FLOW status, None when the wording is not mapped


@dataclass
class PayoutLine:
    ref: str
    tracking: str
    amount: int  # millimes


class DeliveryConnector(ABC):
    def __init__(self, config: dict, secrets: dict):
        self.config, self.secrets = config, secrets

    @abstractmethod
    def test(self) -> str: ...

    @abstractmethod
    def parcel(self, tracking: str) -> ParcelStatus: ...

    def payouts(self) -> list[PayoutLine]:
        return []

    @property
    def can_track(self) -> bool:
        return True
