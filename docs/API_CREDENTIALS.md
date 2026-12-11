# Where to put the API credentials

Nothing here requires touching source code.

| What | Where | Value you need | State on 6 Dec 2026 |
|---|---|---|---|
| Shopify | file `scar-flow\.env` | Client ID + Client secret | **Keys in place. Waiting for the store to approve the app** (§1) |
| Delivery companies | in the app: **Settings → Delivery companies → Connect its API** | API address, key(s), documentation | To do by the owner |
| Sign in with Google | file `scar-flow\.env` | Google OAuth client ID + secret | Optional, not configured |
| Password reset emails | file `scar-flow\.env` | SMTP server | Optional, not configured (link shown in the server window) |
| AI assistant | file `scar-flow\.env` | API key | Optional, not configured |

`.env` is created the first time `start.ps1` runs. It is git-ignored. Never send it or paste its content in a chat.

## 1. Shopify

### Get the values (about 10 minutes, with the account that owns the store)
1. Sign in to <https://dev.shopify.com> (Dev Dashboard). Since 1 January 2026, new custom apps are created there, no longer in the store admin.
2. Create an app named `SCAR FLOW`.
3. In its version settings, request exactly: `read_products`, `read_orders`, `read_inventory`, `read_locations`, `read_customers`. Release the version.
4. Install the app on the SCAR store.
5. In the app settings, copy **Client ID** and **Client secret**.

The app and the store must be in the same Shopify organization, otherwise Shopify answers `shop_not_permitted`.

### Put them in `scar-flow\.env`
```
SHOPIFY_ENABLED=true
SHOPIFY_CLIENT_ID=paste here
SHOPIFY_CLIENT_SECRET=paste here
```
Already filled in: `SHOPIFY_STORE_DOMAIN=ca9263.myshopify.com` (the API host; `scartn.shop` is only the public address) and `SHOPIFY_API_VERSION=2026-10`.

If you already own a legacy custom app created before 2026, use `SHOPIFY_ACCESS_TOKEN=shpat_…` instead of the two values.

### Current state (6 Dec 2026)
The app **SCAR FLOW** (read-only) exists in the Dev Dashboard organization "Scar shop", and its keys are in `.env`. Shopify answers `shop_not_permitted` for `ca9263.myshopify.com`: the app is not installed on that store, and that store is not listed in the organization (only `scar-general.myshopify.com`, a development store, is).

One of these two, then **Settings → Shopify and AI → Test connection**:

**A. Connect from SCAR FLOW (works for any store, recommended)**
1. Dev Dashboard → SCAR FLOW app → **Versions → Create version**. Keep the 5 read scopes. In *Allowed redirection URL(s)* put `http://localhost:8000/api/integrations/shopify/callback`. Release.
2. If the Dev Dashboard requires it for a store outside the organization: Distribution → Custom distribution → `ca9263.myshopify.com`, and add your Internet address to the IP allowlist (Shopify requires it since 20 Nov 2026).
3. In SCAR FLOW: Settings → Shopify and AI → **Connect store**. Sign in with the account that owns scartn.shop and approve. You come back to SCAR FLOW with "Store connected".

The token is renewed automatically (1 h tokens, 90-day refresh). If the refresh expires (90 days without use), click Connect store again.

**B. Install from the Dev Dashboard** (only if `ca9263.myshopify.com` appears in your organization): SCAR FLOW app → Home → **Install app** → choose the store. Nothing else to do: the keys in `.env` then work as they are.

### Activate
1. Run `start.ps1` again. An invalid configuration stops the start with a clear message.
2. There is no demo choice anymore: with Shopify configured, SCAR FLOW always works on real data (any old demo data is erased once at startup).
3. Settings → Delivery companies: add at least one company (imported orders are assigned to the first active one; you can change it per order before shipping).
4. Settings → Shopify and AI → **Test connection**. It lists any missing permission.
5. **Synchronize now**, then **Import opening stock** (once).
6. Check Settings → **Import issues**.

Afterwards, synchronization runs every `AUTO_SYNC_MINUTES` (10).

### What is imported, and how mismatches are avoided

| Shopify | SCAR FLOW | Rule |
|---|---|---|
| Product | Product | Matched by Shopify ID. Title, price and photo follow Shopify; category, gender and alert levels remain yours |
| Variant | Variant | Matched by Shopify variant ID, never by SKU (most SCAR SKUs are empty). An internal SKU is generated; duplicates get a suffix |
| Options | Color / size | Found by option name (Size, Taille, Color, Couleur…). "Xl" becomes "XL". "Default Title" becomes "Standard / One size" |
| Unit cost | Purchase cost | Only if filled in Shopify |
| On-hand quantity | Main Stock | Only on request, only for variants that never moved |
| Order | Order | Matched by order ID, so it is never duplicated. The COD equals the Shopify total to the millime |
| Line item | Order line | Current quantity, price after all discounts |
| Cancelled order | Cancelled | Stock released if not shipped; otherwise reported as an issue |

Deliberately **not** guessed, and listed in Import issues instead: prepaid or partly paid orders, currencies other than TND, custom or deleted items, unknown variants, items edited after import.

Already fulfilled orders are skipped: their stock has already left and their payment history is unknown. Without the extra `read_all_orders` permission, Shopify only exposes the last 60 days.

SCAR FLOW never writes to Shopify.

### Webhooks (optional)
They need a public HTTPS address, which a local computer does not have. Polling covers local use. When hosted, subscribe `orders/create`, `orders/updated`, `orders/cancelled`, `products/update` to `https://YOUR-DOMAIN/api/webhooks/shopify`. Signatures are verified with the Client secret.

## 2. Delivery companies

Settings → Delivery companies → **Add a company** (name, fee, return fee, payment delay), then **Connect its API**.

What to ask each company for:

1. API documentation (PDF or link)
2. API address, starting with `https://`
3. Key, token, or username and password; and how they are sent (header name…)
4. The call that returns a parcel's status, and one example answer
5. The full list of status words they use
6. The call that lists payouts, if any, and one example answer
7. Whether parcel numbers are created by them or by you

Fill in the form, **Save and test**, map each of their words to a status, then **Enable**. Keys are encrypted in PostgreSQL with `APP_SECRET_KEY` and never shown again.

A company whose API is not simple REST/JSON (SOAP, OAuth, parcel creation) needs one new connector file: see [TECHNICAL.md](TECHNICAL.md#15-delivery-company-integrations). Send its documentation.

Each order needs its tracking number (order → Details → Edit) before its status can be followed.

## 3. Sign in with Google (optional)

1. <https://console.cloud.google.com> → create a project → **APIs & Services → OAuth consent screen**: type *External*, app name "SCAR FLOW", your email. Add yourself as a test user while the app is in *Testing*.
2. **Credentials → Create credentials → OAuth client ID** → type *Web application*.
   - Authorized JavaScript origins: `http://localhost:8000`
   - Authorized redirect URIs: `http://localhost:8000/api/auth/google/callback`
3. Copy the client ID and the client secret into `scar-flow\.env`:
```
GOOGLE_CLIENT_ID=paste here
GOOGLE_CLIENT_SECRET=paste here
```
4. Run `start.ps1` again. The "Continue with Google" buttons become active.

A Google account whose email matches an existing SCAR FLOW account is linked to it. Any new account, Google or email, waits for the owner's approval.

## 4. Password reset emails (optional)

Without SMTP, "Forgot password" works, but the link is printed in the SCAR FLOW server window instead of being emailed. To send real emails, e.g. with a Gmail address and an *app password*:
```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=the 16-character app password
SMTP_FROM=SCAR FLOW <you@gmail.com>
```

## 5. AI assistant

1. Create a key on <https://platform.claude.com> and add credit.
2. In `scar-flow\.env`:
```
AI_ENABLED=true
AI_API_KEY=paste here
```
3. Run `start.ps1` again.

`AI_MODEL` defaults to `claude-opus-5-5`; `AI_EFFORT` can be `low`, `medium` or `high`. Usage is billed by the provider. Without a key, the built-in assistant answers.

## 6. Checklist

- [x] Shopify Client ID and Client secret, pasted in `.env`
- [ ] Shopify: let the store approve the app (§1, A or B)
- [ ] For each delivery company: real name, fee, return fee, payment delay
- [ ] For each delivery company: the seven items above
- [ ] AI key (optional)
- [ ] Opening cash balance, purchase cost of each product, and a stock count if Shopify quantities are not reliable
