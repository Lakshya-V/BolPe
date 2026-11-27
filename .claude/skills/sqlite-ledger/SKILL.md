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
| `items` | `unit_price_paise` (nullable), `cost_price_paise` (nullable) |
| `pending_entries` | `idempotency_key` UNIQUE |
| `ledger_entries` | `group_id`, `entry_type` (`credit_sale` \| `payment_received` \| `reversal`), `amount_paise`, `reversal_of_id`, `estimated_cost_paise`, `created_at` |
| `daily_summaries` | |
| `item_stats` | |

## Signed `amount_paise` convention

`ledger_entries.amount_paise` is signed from the shop's view of what the customer owes:

| `entry_type` | Sign | Meaning |
| --- | --- | --- |
| `credit_sale` | `> 0` | Customer owes more |
| `payment_received` | `< 0` | Customer owes less |
| `reversal` | `= -original` | Cancels the row in `reversal_of_id` |

So `customers.balance_paise == SUM(ledger_entries.amount_paise)` for every customer, and a negative balance is an advance. CHECK constraints in the schema enforce the signs. Never store an unsigned payment.

## Consistent seed data

- **Shop:** Lakshmi Kirana & General Store (Owner: Suresh Kumar, PIN: `1234`, UPI: `lakshmikirana@upi`). This is fictional demo data.
- **Items (5 groceries):** cheeni (₹45/kg), atta, toor dal, milk, sunflower oil.
- **Customers (12), including:**
  - Ramesh Gupta: balance ₹1,315, house B-12
  - Ramesh Yadav: balance ₹600, `phone = null`
- **Crucial:** generate `customers.balance_paise` strictly from backdated seed `ledger_entries` spread across the 0–7 day, 8–30 day, and 30+ day buckets. `balance_paise == SUM(ledger_entries)` must pass for every customer on boot.

## Overpayment rule

If `payment_received` exceeds the current `balance_paise`, allow an advance (negative) balance only after flagging this on the confirmation pop-up:

> Advance balance ₹X banega — Confirm karein?

## Labeling

Label profit metrics honestly as **"Margin on Sales"**. Never call it cash profit, since udhaar is unpaid credit.
