# SCAR FLOW: technical documentation (PFE)

Status labels used below: **[Implemented]** works and is tested · **[Simulated]** tested against a simulated external server, never against the real one · **[Future]** not built.

## 1. Business context
SCAR is a Tunisian online clothing store running on Shopify (scartn.shop). Customers pay cash on delivery (COD): a courier collects the cash and transfers it days later, minus its fee. Refused parcels come back through the courier's agencies.

## 2. Problem statement
Three kinds of money and stock are invisible in a COD business: cash held by couriers, goods travelling back, and sales accepted for products that are no longer available. How can a small shop know at any time where its money and products are, and prevent the losses caused by stock shortages?

## 3. Objectives
- Trace every dinar from the customer to the bank, per order and per courier.
- Trace every unit across Main Stock, Return Stock and damaged stock.
- Make overselling impossible, including under simultaneous orders, and measure the sales lost or saved.
- Produce understandable accounting and forecasts of known reliability.
- Stay usable without any external API, and accept new couriers without code.

## 4. Functional requirements [Implemented]
Authentication; products and variants; two stock locations plus damaged; reservations; 14-state order life cycle with an independent 7-state payment cycle; returns with quality control; shortages and their resolution; transfers and reconciliation; expenses with recurrence; profit and loss; forecasts; customers; reports (CSV); conversational assistant; settings and integrations; audit log; contextual explanations.

## 5. Non-functional requirements
Consistency (ACID transactions, database constraints), traceability (append-only journals), security (§21), usability for non-specialists (glossary of 74 terms), extensibility (connectors), local operation, English interface prepared for other languages (translation keys and RTL direction; most page strings still need extraction **[Future]**).

## 6. Technology choices

| Choice | Why | Alternative rejected |
|---|---|---|
| PostgreSQL (12+) | Row locks, partial unique indexes and CHECK constraints are the core of the solution | SQLite: one writer, no row locks. MongoDB: weaker relational guarantees |
| FastAPI + Pydantic | Typed validation at the boundary, generated OpenAPI | Django: heavier for an API |
| SQLAlchemy 2 + Alembic | Explicit `FOR UPDATE`, versioned migrations | Raw SQL everywhere |
| React + TypeScript + Vite | Typed UI, fast build | Next.js: server rendering is useless behind a login |
| Tailwind, Radix, Recharts | Design control, accessible dialogs and tooltips | Component kits with a generic look |
| Integer millimes | Exact money (1 DT = 1000) | Floating point: rounding errors |

## 7. System architecture
```mermaid
flowchart LR
  U[Browser: React app] -- "HTTPS/HTTP + session cookie" --> A[FastAPI]
  A -- transactions --> P[(PostgreSQL)]
  A -- "GraphQL, read-only" --> S[Shopify]
  A -- "REST, per company" --> D[Couriers]
  A -- "tool-use API" --> C[Claude]
  S -. webhooks .-> A
  T[Scheduler thread] --> A
```
One process serves the API and the built interface on `http://localhost:8000`.

**CQRS-like split.** Writes are typed *commands* sent to `POST /api/commands`, executed in one transaction. Reads use one *read model* (`GET /api/state`), cached per data version and gzipped. A command returns only the records it changed. Open pages poll a version number every 10 s and reload when someone else wrote.

## 8. Frontend architecture
```
frontend/src/
  App.tsx            shell, navigation, search, alerts, auth gate
  store.ts           live copy of the data; act() sends commands
  lib/               api client, formatting, i18n
  domain/            types, rules, analytics, forecast, glossary, customers (pure functions)
  components/        ui kit, charts, order drawer
  pages/             one file per screen
frontend/tools/demo  simulator that generated the demo data set (development only)
```
`act()` records commands through builders in `domain/commands.ts`, adds an idempotency key, and merges the returned changes. Business rules are never decided in the browser.

## 9. Backend architecture
```
backend/app/
  main.py            HTTP API, auth, static interface
  config.py          .env validation at startup
  models.py          schema and constraints
  db.py              sessions, retry on deadlock, data version
  serialize.py       read model and change sets
  analytics.py       calculations and forecasts
  security.py        passwords, sessions, encryption
  services/          core (locks, movements), orders, operations, commands, data
  integrations/
    runner.py        one sync at a time per source, journal, scheduler
    shopify/         client.py, mapper.py, sync.py
    delivery/        base.py, generic_rest.py, sync.py (registry)
    ai/              base.py, tools.py, claude.py, builtin.py
backend/alembic      migrations
backend/tests        132 tests
```

## 10. Database schema
30 tables. Main integrity rules live in the database itself:

| Rule | Mechanism |
|---|---|
| Never oversell | `CHECK (reserved <= main)` on `inventory` |
| Stock never negative | `CHECK (main, returns, damaged, reserved >= 0)` |
| One active reservation per order and variant | partial unique index |
| An order ships / comes back / is received once per variant | unique `(order_id, variant_id, type)` on movements |
| One open shortage per order | partial unique index |
| An order is in one pending transfer only | partial unique index `(order_id) WHERE open` |
| Never receive more than expected | `CHECK (received <= expected)` |
| Each money event booked once | unique `dedupe_key` |
| External orders never duplicated | unique `shopify_id` |
| Repeated request harmless | `idempotency_keys` |

`inventory` has one row per variant with columns for each location. A row per location would be more normalized, but a single row gives a single lock and lets `reserved <= main` be a CHECK constraint.

## 11. Entity Relationship Diagram
```mermaid
erDiagram
  products ||--o{ product_variants : has
  product_variants ||--|| inventory : "stock of"
  product_variants ||--o{ inventory_movements : journal
  product_variants ||--o{ inventory_reservations : reserved
  orders ||--o{ order_items : contains
  product_variants ||--o{ order_items : sold
  orders ||--|| shipments : ships
  delivery_companies ||--o{ shipments : carries
  delivery_companies ||--o| delivery_integrations : "API of"
  orders ||--o{ order_status_history : history
  orders ||--o{ inventory_reservations : holds
  orders ||--o{ inventory_movements : causes
  orders ||--o{ stock_shortages : hits
  stock_shortages ||--o{ stock_shortage_lines : details
  delivery_companies ||--o{ payment_transfers : pays
  payment_transfers ||--o{ payment_transfer_lines : covers
  orders ||--o{ payment_transfer_lines : "paid by"
  orders ||--o{ financial_transactions : books
  users ||--o{ user_sessions : opens
  users ||--o{ ai_conversations : owns
  ai_conversations ||--o{ ai_messages : contains
```
Standalone: `expenses`, `app_settings`, `audit_logs`, `sync_runs`, `import_issues`, `webhook_events`, `forecasts`, `idempotency_keys`. Alerts and AI insights are computed on demand, not stored.

## 12. Data flow diagrams
Order and stock:
```mermaid
flowchart LR
  N[New order] --> Q{All variants available?}
  Q -- yes --> R[Reserve everything]
  Q -- no --> X[Open shortage, reserve nothing]
  X -->|restock / replace / partial| R
  X -->|cancel| L[Lost sale]
  R --> C[Confirm, prepare, ready] --> K[Handed to courier: reservation consumed, Main −n]
  K --> V[Delivered]
  K --> B[Return: Return Stock +n] --> QC{Quality control}
  QC -- good --> M[Main +n]
  QC -- bad --> D[Damaged +n]
```
Money:
```mermaid
flowchart LR
  A[Not shipped] --> B[On the way] --> C[Delivered: courier holds cash] --> D[Transfer announced] --> E[Received] --> F[Reconciled]
  D -->|short payment| C
  B -->|refused| Z[Returning: nothing expected]
```

## 13. API
Interactive documentation: `http://localhost:8000/api/docs` while the server runs.

| Endpoint | Purpose |
|---|---|
| `GET /api/auth/status`, `POST signup / login / logout / forgot / reset / password`, `GET google/start`, `GET google/callback`, `GET/POST team` | Accounts |
| `GET /api/state`, `GET /api/version` | Read model |
| `POST /api/commands` | All writes, atomic batch |
| `GET /api/analytics/overview`, `/forecast` | Server-side figures |
| `GET /api/integrations`, `POST …/shopify/{test,sync,public-catalog,opening-stock,check,disconnect}`, `GET …/shopify/connect`, `GET …/shopify/callback` | Shopify |
| `PUT /api/integrations/delivery/{id}`, `POST …/{test,enable,disable,sync,forget}` | Couriers |
| `POST /api/webhooks/shopify` | Signed webhooks |
| `GET/POST/DELETE /api/chat` | Assistant (server-sent events) |
| `GET /api/data/integrity` | Self-check |

Commands: createOrder, setStatus, receiveReturn, retryReservation, fulfillPartially, substitute, addNote, updateDetails, adjustStock (location main or returns), setStockCount (physical count), markDamaged, addReturnStock, transferReturnsToMain, announceTransfer, receiveTransfer, reconcileTransfer, saveProduct, setArchived, deleteProduct, saveExpense, deleteExpense, saveCarrier, updateSettings.

## 14. Shopify integration
- Public catalog import (`/products.json`, no credentials): **[Implemented]**, run on the real store on 29 Nov and 6 Dec 2026: 37 products, 131 variants. On 6 Dec they were imported into the application database.
- Real Admin API credentials were tested on 6 Dec 2026: the token endpoint answered `shop_not_permitted`, because the app is not yet installed on / approved by `ca9263.myshopify.com`. Two supported fixes are built in (client credentials once installed, or the "Connect store" OAuth flow).
- Three ways to get a token, tried in this order: legacy static token → token from the OAuth store connection → client credentials grant.
- Differences check (Settings → Shopify → Check for differences): products and variants missing on either side, active/archived, name and price, Shopify on-hand vs Main Stock, open Shopify orders not imported, orders cancelled in Shopify. It reports only; it never changes data.
- Orders imported before any delivery company exists go to "Not assigned yet" (fee 0), which cannot be handed over: the owner picks the real company first.
- Admin GraphQL 2026-10, client credentials grant (24 h tokens renewed automatically), products, orders, opening stock, webhooks: **[Simulated]**. Written from Shopify's documentation read on 29 Nov 2026 and tested on simulated answers. Two query details could not be confirmed in the pages read and will be verified at first connection: the `quantities(names: ["on_hand"])` argument and the product image path.
- Mapping rules: [API_CREDENTIALS.md](API_CREDENTIALS.md#1-shopify). The mapper is pure (no network, no database) so it can be tested exhaustively.

## 15. Delivery company integrations
**[Simulated]** No courier documentation was available. `GenericRest` is configured in Settings: address, authentication (bearer, header, query, basic), tracking path, JSON field, word-to-status mapping, payout list.

Synchronization, identical for all companies: fetch the status of each parcel in progress → translate → find the shortest legal path in the state machine (never through *cancelled*, never through returns unless the goal is a return) → apply each step through the business layer. Unknown words and illegal transitions become import issues. Payouts are recorded as *announced* only: cash counts when a person confirms it.

**Adding a special connector.** Create `integrations/delivery/<name>.py` with a subclass of `DeliveryConnector` (`test`, `parcel`, `payouts`), register it in `REGISTRY` in `sync.py`. Finance, orders, reports and the assistant need no change, because they read companies from the database.

## 16. Inventory algorithms
Every physical change goes through `core.move()`, which locks the row, checks the source, updates both locations and appends a movement. Therefore, for each variant and location: `balance = Σ entries − Σ exits`. `GET /api/data/integrity` recomputes this and every test ends with it.

**Manual entry (Inventory → Quick entry).** Pick a product, a location (Main Stock or Return Stock) and an action: add, remove, or set the exact counted quantity. Lines from several products are reviewed together and sent as one atomic batch of `adjustStock` / `setStockCount` commands. A count records the difference as one adjustment movement (no movement when nothing changed). Rules enforced by the server: Main Stock can never fall below reserved units; Return Stock units belonging to an identified return (order at the agency, not yet received) can only leave through its reception. Each movement shows its source: manual entry, customer return, order shipped, Shopify import or manual transfer.

**Returns.** Courier reports the return → `return_at_agency`: items enter Return Stock (not sellable). SCAR confirms physical reception (`receiveReturn`, with quality control) → good items move to Main Stock, damaged ones to Damaged; available = main − reserved follows. A second reception is refused, a repeated courier status cannot re-enter the return, and a unique index allows one movement per order, variant and type. Shopify synchronization never changes quantities; its one-time opening-stock import skips every variant that already has a movement.

Restock suggestion: `max(0, ⌈speed × cover − available − return stock⌉)`, `speed` = units ordered over 30 days ÷ 30, including demand lost to shortages.

## 17. Stock reservation algorithm (main contribution) [Implemented]
```
try_reserve(order):                                   # inside one transaction
  need  ← Σ quantity per variant
  rows  ← SELECT … FROM inventory WHERE variant IN need ORDER BY variant FOR UPDATE
  if ∃ v : rows[v].main − rows[v].reserved < need[v]  → open shortage, reserve nothing
  else ∀ v : rows[v].reserved += need[v]; insert reservation
```
- **Availability**: `available = main − reserved`. Return and damaged stock never count.
- **All or nothing**: an order that cannot be completed does not immobilize units others could buy.
- **Concurrency**: `FOR UPDATE` makes the second order wait, then read the new value. Variants and orders are always locked in increasing id, which prevents most deadlocks; remaining ones (`40P01`) are retried up to 4 times. `CHECK (reserved <= main)` is the last barrier.
- **Validation**: no confirmation, preparation or shipping without an active reservation.
- **Cancellation** releases, **handover** consumes; both are protected by the order lock, so a double click acts once.
- **Adjustments** cannot remove reserved units.
- **Resolution**: retry after restock (first come, first served), replace the variant, deliver partially, or cancel.

**Loss measures.** At risk = Σ missing × price (open). Lost = full value of orders cancelled on shortage + value removed by partial delivery. Saved = value of closed shortages − lost. Recovery rate = saved ÷ (saved + lost).

**Measured result** (`tests/test_concurrency.py`, real threads on PostgreSQL):

| 25 simultaneous orders, 10 units | Accepted | Oversold |
|---|---|---|
| Read then write, no lock (control test) | 25 | 15 |
| SCAR FLOW reservation | 10 | 0 |

The control test forces the worst case (all requests read before any writes); it shows what can happen, not how often it does.

## 18. Financial calculations

| Figure | Definition |
|---|---|
| COD | Σ price × quantity + delivery charged + adjustment |
| Net due | COD − courier fee |
| Outstanding | net due − received − accepted gap (delivered orders only) |
| Revenue | Σ COD of orders currently delivered, at delivery date |
| Cash received | Σ received transfers − refunds |
| Cost of items sold | Σ quantity × cost frozen at order time |
| Gross profit | revenue − cost of items sold |
| Net profit | gross − courier fees − return fees − damage − gaps − fixed − variable |
| Cash available | opening + transfers − expenses − return fees − refunds |

Stock purchases reduce cash but not profit: their cost enters profit when the item is sold. Money stages are disjoint: for each order they sum exactly to the net due (or 0 when cancelled or returned), so nothing is counted twice. A return after delivery removes the order from its month's revenue.

Assumptions to confirm with the owner: couriers deduct their fee from the transfer and bill returns separately; revenue is recognized at delivery; reservations are all-or-nothing.

## 19. AI architecture
- **Tools** (`tools.py`) [Implemented]: 14 read-only functions over the business data, with validated inputs. They are the only source of figures. No phone number or address is exposed.
- **Claude engine** [Simulated]: official SDK, streaming, adaptive thinking, up to 10 tool rounds, history replayed unchanged (append-only), stable prompt prefix for caching, explicit handling of refusals, rate limits and authentication errors. Server-side refusal fallback is enabled. Customer text inside tool results is declared as data, not instructions, and the assistant cannot write anything.
- **Built-in engine** [Implemented]: deterministic; recognizes topic, period, company and follow-ups; says so when it does not understand. It is not a language model.
- Conversations are stored in PostgreSQL. Adding a provider = implementing `AiEngine`.

## 20. Forecasting methodology [Implemented]
Daily delivered revenue, last 28 days:
`level(h) = 0.45·MA7 + 0.30·WMA28 + 0.25·trend(h)` (trend frozen after 14 days), multiplied by a weekday index when at least 56 days of history exist. Month end = actual days + projected days. Scenarios: ± 1.28·σ·√n (P10/P90, assuming independent days). Expenses: planned fixed costs + actual variable costs + 60-day variable ratio × remaining revenue.

Reliability is measured: the model is replayed at days 10, 15, 20 and 25 of the last three months using only earlier data; MAPE < 10% = high, < 20% = medium. The weights are a design choice, not fitted. Promotions and annual seasonality are not modelled.

## 21. Security

**Accounts** [Implemented] (`backend/app/auth.py`)
- Sign-up and sign-in with email and password; Argon2id hashes; at least 10 characters mixing letters and other characters.
- The first account is the **owner**. Every later account, email or Google, is **pending** and sees nothing until the owner approves it in Settings → Team. The owner can disable (immediate sign-out) or delete accounts.
- **Google** (OpenID Connect, authorization code + PKCE S256, `state`, `nonce`): the code is exchanged directly with Google over TLS, then `iss`, `aud`, `exp`, `nonce` and `email_verified` are checked. A verified Google email matching an existing account is linked to it. [Implemented and tested with a simulated Google; needs Google keys to work for real.]
- **Forgot password**: single-use token stored hashed, valid 1 hour, identical answer whether the email exists or not, every session closed after the reset. Sent by SMTP, or written in the server console when SMTP is not configured.
- Change password from Settings → My account (closes the other sessions).
- Throttling of sign-in, sign-up, forgot and reset per address.

**Shopify store connection** [Implemented, tested with a simulated Shopify]: OAuth authorization code grant with `state` cookie, HMAC check of the callback, shop restricted to the configured domain, expiring offline token (1 h) refreshed with its refresh token (90 days), both encrypted in `shopify_connection`.

**Other measures.** Random session tokens stored hashed; HttpOnly, SameSite=Lax cookie; mandatory custom header on writes (CSRF); every endpoint requires login except auth, health and signed webhooks (tested). Courier keys encrypted (Fernet, key derived from `APP_SECRET_KEY`), write-only in the API, and bound to their host: changing the address requires entering them again. Courier addresses must be HTTPS and public (SSRF protection; redirects are not followed; DNS rebinding between check and call is not covered). Shopify and AI secrets stay in `.env`. Content-Security-Policy, frame and MIME protections. CSV formula injection neutralized. Server bound to 127.0.0.1. Before any public hosting: HTTPS with `COOKIE_SECURE=true`.

## 22. Testing
`cd backend; .venv\Scripts\python -m pytest` runs 141 tests on a separate PostgreSQL database (`scarflow_test`): accounts (owner and approval, password rules, reset, Google with forged tokens), business rules (stock, manual entry and counts, returns, payments, profit, forecast), concurrency with real threads, Shopify mapping and sync, webhooks, couriers, credentials secrecy, authentication on every route, atomicity and idempotency, AI tools and loops. `test_parity.py` runs the TypeScript and Python calculations on the same data and requires identical figures.

Manual end-to-end verification was done in a browser: account creation, order with shortage, partial delivery, full delivery, transfer, reconciliation, return, chat with follow-up, tooltips, 25 screens at mobile width without overflow, real catalog import.

## 23. Installation
See the [README](../README.md).

## 24. Limitations
- Shopify Admin API, couriers and Claude have not been contacted with real credentials.
- The whole read model is loaded in the browser: comfortable for a few tens of thousands of orders, then pagination is needed.
- Two roles only (owner, member); members see everything once approved.
- Password-reset emails need an SMTP server; without it the link is printed in the server window.
- Parcels are not created in the courier's system; tracking numbers are typed.
- Order items cannot be edited after creation, except through shortage resolution.
- Polling instead of webhooks on a local machine.
- Docker files are provided but could not be run on the development PC (Docker engine failing).
- Local PostgreSQL 12 works but is no longer maintained upstream; 16 is recommended for hosting.

## 25. Future improvements
Roles and permissions, parcel creation through courier APIs, barcode scanning, Arabic and French, barcode labels, promotions in the forecast, supplier purchase orders, hosting with webhooks, server-side pagination.
