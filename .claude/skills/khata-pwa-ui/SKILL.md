---
name: khata-pwa-ui
description: Khata PWA UI conventions. Read before editing anything in the frontend.
---

# Khata PWA UI

## Mobile khata design (390x844 px)

| Token | Value |
| --- | --- |
| Warm paper | `#F3EEDF` |
| Ledger green | `#344B38` |
| Dark ink | `#30382B` |
| Cream cards | `#FFFEFA` |
| Border | `#D9D1BD` |

- Font: Noto Sans (Hindi, Tamil, English)
- Mic chimes at recording start and end
- 15-second maximum recording timer
- 3 tappable prompt chips
- Text input fallback

## Four tabs

**Home, Customers, Analytics, Settings**

- Analytics shows "Margin on Sales". It never shows API cost or accuracy telemetry.
- Show the PIN modal before protected Settings, delete, and export actions. The server verifies the PIN too (see `SECURITY.md`).

## WhatsApp links

Format strictly as `https://wa.me/<digits_only_no_plus>?text=...`, with a URL-encoded message. Example number: `919876543210`.
