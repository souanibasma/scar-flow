"""Configurable REST/JSON connector: endpoints and field names are entered in Settings from the company's own
documentation, so a typical courier API needs no code. Nothing here assumes any particular company."""
import ipaddress
import socket
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, urlsplit

import httpx

from ...config import settings
from .base import ConnectorError, DeliveryConnector, ParcelStatus, PayoutLine


def check_url(url: str):
    """Refuse plain http and private addresses, so a mistyped URL cannot leak a key or reach internal services."""
    u = urlsplit(url)
    allowed = [h.strip() for h in settings().delivery_allowed_private_hosts.split(",") if h.strip()]
    if not u.hostname or u.username or u.password:
        raise ConnectorError("Enter a full API address, for example https://api.company.tn")
    if u.hostname in allowed:
        return
    if u.scheme != "https":
        raise ConnectorError("The API address must start with https://")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443)
    except OSError:
        raise ConnectorError(f"The address {u.hostname} could not be found")
    if any(not ipaddress.ip_address(i[4][0]).is_global for i in infos):
        raise ConnectorError("The API address points to a private network")


def dig(data, path: str):
    for key in [k for k in (path or "").split(".") if k]:
        if isinstance(data, list) and key.isdigit():
            data = data[int(key)] if int(key) < len(data) else None
        elif isinstance(data, dict):
            data = data.get(key)
        else:
            return None
    return data


class GenericRest(DeliveryConnector):
    transport = None  # replaced in tests

    def _get(self, path: str):
        c, s = self.config, self.secrets
        base = (c.get("base_url") or "").rstrip("/")
        if not base:
            raise ConnectorError("The API address is missing")
        if not path.startswith("/"):
            raise ConnectorError("API paths must start with /")
        url = base + path
        check_url(url)
        if urlsplit(url).netloc != urlsplit(base).netloc:
            raise ConnectorError("Invalid API path")
        headers, params, auth, kind = {"Accept": "application/json"}, {}, None, c.get("auth_type", "bearer")
        key = s.get("api_key", "")
        if kind == "bearer":
            headers["Authorization"] = f"Bearer {key}"
        elif kind == "header":
            headers[c.get("auth_name") or "X-API-Key"] = key
        elif kind == "query":
            params[c.get("auth_name") or "api_key"] = key
        elif kind == "basic":
            auth = (s.get("username", ""), s.get("password", ""))
        if s.get("api_secret") and c.get("secret_header"):
            headers[c["secret_header"]] = s["api_secret"]
        try:
            with httpx.Client(timeout=20, follow_redirects=False, transport=self.transport) as h:
                r = h.get(url, headers=headers, params=params or None, auth=auth)
        except httpx.HTTPError as e:
            raise ConnectorError(f"The company's server could not be reached ({type(e).__name__})")
        if r.status_code in (401, 403):
            raise ConnectorError(f"The company refused the credentials (HTTP {r.status_code})")
        if r.status_code == 404:
            raise ConnectorError("Not found (HTTP 404): check the path or the tracking number")
        if r.status_code != 200:
            raise ConnectorError(f"Unexpected response (HTTP {r.status_code})")
        try:
            return r.json()
        except ValueError:
            raise ConnectorError("The response is not JSON")

    @property
    def can_track(self):
        return bool(self.config.get("status_path") and self.config.get("status_field"))

    def test(self):
        if not self.config.get("test_path"):
            raise ConnectorError("Saved, but not testable yet: fill in 'Test path' from the company's API documentation")
        self._get(self.config["test_path"])
        return "Connection successful"

    def parcel(self, tracking):
        data = self._get(self.config["status_path"].replace("{tracking}", quote(tracking, safe="")))
        ext = dig(data, self.config["status_field"])
        if ext is None:
            raise ConnectorError(f"Field '{self.config['status_field']}' is absent from the response")
        mapping = {k.strip().lower(): v for k, v in (self.config.get("status_map") or {}).items()}
        return ParcelStatus(str(ext), mapping.get(str(ext).strip().lower()))

    def payouts(self):
        c = self.config
        if not all(c.get(k) for k in ("payout_path", "payout_ref", "payout_tracking", "payout_amount")):
            return []
        rows = dig(self._get(c["payout_path"]), c.get("payout_list", ""))
        if not isinstance(rows, list):
            raise ConnectorError("The payout list was not found in the response")
        out = []
        for r in rows:
            ref, tr, am = (dig(r, c[k]) for k in ("payout_ref", "payout_tracking", "payout_amount"))
            try:
                out.append(PayoutLine(str(ref), str(tr), int(Decimal(str(am)) * 1000)))
            except (InvalidOperation, ValueError):
                raise ConnectorError(f"Payout {ref}: '{am}' is not an amount")
        return out
