# AKMVV — Product requirements
Version 1.0 | 28 November 2026

Ayush's Kirana Management Via Voice helps Indian kirana merchants record sales, purchases, expenses and credit without typing every field. Target small shopkeepers, vendors and retailers. Prototype demonstrates workflow, not validated market impact. No invented adoption metrics.

## P0 (mandatory)
| ID | Feature | Acceptance |
|---|---|---|
| P0-01 | Voice transactions | Record/transcribe/parse sale, purchase, expense, credit and repayment; show editable draft |
| P0-02 | Manual entry | All five transaction types work with speech stopped |
| P0-03 | Inventory | Create/edit/search products, units, prices and stock; movements auditable |
| P0-04 | Sales | Multi-item cash/UPI/credit; correct totals and stock |
| P0-05 | Digital Khata | Customer list, ledger, standalone credit, partial/full repayment |
| P0-06 | Expenses | Category, amount, description, date; reflected in history/dashboard |
| P0-07 | Purchases | Multiple products, costs, optional supplier name, stock increases |
| P0-08 | History | Filter/search, details, safe reversal |
| P0-09 | Dashboard | Sales, expenses, estimated profit, outstanding dues, recent records |
| P0-10 | Validation | Explicit review and confirmation; no duplicate or partial writes |
| P0-11 | Languages | English, Hindi and Hinglish voice with the configured local Whisper model. English UI. |
| P0-12 | PWA | Manifest, icons, installable on supported Android browser; online business writes |
| P0-13 | Correction | Field-specific retries max two, manual fallback, preserve other fields |
| P0-14 | Audio feedback | Silence/low volume/clipping checks, suspected noise, service error, retry/manual |

Shop profile is included in prototype; no login. Default demo shop, persistent fictional data. Demo reset is deferred until essential P0 features are stable. P1 after stable P0: contextual follow-ups, advanced clarification, voice queries, fuzzy matching, enhanced conversational feedback, low-stock alerts, suppliers, CSV export, enhanced shop profile. Authentication deferred, not a P1 gate. P2 Bengali, OCR, barcode, GST invoices, WhatsApp, forecasting, advanced AI, multi-shop, employee roles, payment integration, offline sync, native app.

## Rules and acceptance journeys
- Mandatory P0 acceptance scenario: confirm Ramesh's ₹180 credit sale of 2 kg rice and 1 kg sugar, verify both stock reductions and a ₹180 receivable increase, then record a ₹100 repayment and verify the remaining ₹80 from this scenario with no further stock change. Cash/UPI sales do not increase receivables. Standalone credit is a non-sale ledger adjustment. Purchases increase stock, and expenses leave stock and dues unchanged.
- Stock adjustments require review and create audit records. Reversals require a reason and preserve original and compensating records. The app records inventory and ledger effects and does not transfer funds.
- Wrong ₹1500 vs ₹150: reject, choose amount, retry twice if needed, type ₹150, reconfirm. No intermediate writes. Ambiguous product/customer must be selected or clarified, never silently guessed.
- Audio failure or unavailable Speaches: show actionable message, allow manual transaction. Browser TTS optional, visible text mandatory. Noise classification heuristic; no accuracy guarantees.
- Dashboard uses sales revenue (including credit), not collections; estimated profit = revenue minus recorded COGS minus expenses. Purchases are not automatically expenses. Label missing cost data; no fabricated profit.
- No login screens; main screen starts without external keys. Responsive, accessible, 48px touch targets, INR, clear empty/loading/error states. See DESIGN.md.

## Submission constraints (from prior planning; verify official rules)
Deadline Nov 30 11:59 PM, timezone not independently verified. Public GitHub repository, docker-compose.yml, main screen starts without secret keys, approximately 300+ original lines written during hackathon, one submission, public/unlisted YouTube demo <=3 minutes, pitch deck PDF covering problem/solution, users and rough count with basis, dependencies/fallback and launch plan. Optional live link. Do not claim completion or originality without evidence.
