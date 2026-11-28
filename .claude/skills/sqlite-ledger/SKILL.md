---
name: sqlite-ledger
description: SQLite ledger conventions. Read before editing the schema, ledger or customer logic, seed data, or shop metrics.
---

# SQLite ledger

Money, PIN, deletion, tenancy, and connection rules are in `SECURITY.md`.

## Tables

| Table | Required details |
| --- | --- |
| `shops` | |
| `customers` | includes `is_deleted` |
| `items` | `unit_price_paise` (nullable), `cost_price_paise` (nullable), `stock_milli` (nullable, `NULL` = untracked), `low_stock_threshold_milli` (default 5000), `stock_epoch` |
| `pending_entries` | `idempotency_key` UNIQUE |
| `ledger_entries` | `customer_id` (`NULL` only for cash sales and their reversals), `group_id`, `entry_type` (`credit_sale` \| `payment_received` \| `cash_sale` \| `reversal`), `amount_paise`, `reversal_of_id`, `estimated_cost_paise`, `stock_deducted_milli`, `stock_epoch`, `created_at` |
| `daily_summaries` | |
| `item_stats` | |

## Signed `amount_paise` convention

`ledger_entries.amount_paise` is signed from the shop's view of what the customer owes:

| `entry_type` | Sign | Meaning |
| --- | --- | --- |
| `credit_sale` | `> 0` | Customer owes more |
| `payment_received` | `< 0` | Customer owes less |
| `cash_sale` | `> 0` | Paid on the spot; no customer, no balance change |
| `reversal` | `= -original` | Cancels the row in `reversal_of_id` |

So `customers.balance_paise == SUM(ledger_entries.amount_paise)` over each customer's rows, and a negative balance is an advance. CHECK constraints in the schema enforce the signs. Never store an unsigned payment.

## Cash sales

- No customer is required and no balance or aging changes.
- Record them in `daily_summaries.cash_sales_paise` and `item_stats`, so total sales (cash + udhaar), Margin on Sales and top items include them. Udhaar vs. recovery excludes them.
- Ledger feed and CSV queries must `LEFT JOIN customers`, or cash rows disappear.

## Opt-in stock

- `stock_milli IS NULL` means untracked: sales must not touch it.
- At commit, `credit_sale` and `cash_sale` lines with a quantity deduct tracked stock in the same transaction, clamped at 0. Store the amount actually taken in `stock_deducted_milli`.
- Undo restores `stock_deducted_milli`, and only if the item is still tracked with the same `stock_epoch`. Increase the epoch whenever the count is overwritten or tracking is turned off.
- Previews never change stock.

## Migrations

Add columns at startup with `ALTER TABLE`. SQLite cannot alter `NOT NULL` or `CHECK`; rebuild the table in one transaction, keep all rows and ids, and run `PRAGMA foreign_key_check`.

## Fresh Shop Reset

PIN-protected `POST /api/settings/reset-demo` is the only path that hard-deletes ledger rows and customers (all together). It also clears stock tracking and the UPI ID, keeps items, rates, shop name and PIN (names are editable via the PIN-protected `PUT /api/settings/profile`), and must never be voice-triggered or re-seed afterwards.

## Consistent seed data

- **Shop:** Lakshmi Kirana & General Store (Owner: Suresh Kumar, PIN: `1234`, UPI: `lakshmikirana@upi`). This is fictional demo data.
- **Items (6 groceries):** cheeni (₹45/kg), atta, toor dal, milk, sunflower oil (no saved rate), rice (₹60/kg).
- **Opening stock:** cheeni 25 kg, milk 4 L (low), rice 15 kg; atta, toor dal and sunflower oil untracked. Set it after the backdated sales so they do not deduct it.
- **Phones:** only the test series `9190000000NN`. It is not an officially reserved range, so never describe it as guaranteed safe.
- **Customers (12), including:**
  - Ramesh Gupta: balance ₹1,315, house B-12
  - Ramesh Yadav: balance ₹600, `phone = null`
- **Crucial:** generate `customers.balance_paise` strictly from backdated seed `ledger_entries` spread across the 0–7 day, 8–30 day, and 30+ day buckets. `balance_paise == SUM(ledger_entries)` must pass for every customer on boot.

## Overpayment rule

If `payment_received` exceeds the current `balance_paise`, allow an advance (negative) balance only after flagging this on the confirmation pop-up:

> Advance balance ₹X banega — Confirm karein?

## Labeling

Label profit metrics honestly as **"Margin on Sales"**. Never call it cash profit, since udhaar is unpaid credit.
