# AKMVV --- DESIGN.md

**Ayush's Kirana Management Via Voice**\
Version 1.0 \| Figma design brief and implementation handover \| 28 November 2026

## 1. Product direction

AKMVV is a mobile-first, voice-first business management PWA for Indian kirana merchants. The prototype opens directly to a single demo shop dashboard, with persistent fictional business data, no login or registration, and a multi-tenant-ready backend. Voice-first, never voice-only. Never silently accept uncertain information; never commit a voice transaction without explicit confirmation.

Design P0 first, then P1 only after P0 acceptance. The linked Figma file contains the P0 screen and prototype references. Sample figures are fictional.

## 2. Visual identity

Indian Commerce: warm cream, soft maroon and muted rose. Modern fintech clarity without excessive decoration. Use flat surfaces, subtle borders, restrained shadows, generous spacing, readable labels and familiar retail terminology.

  Token             Hex       Usage
  ----------------- --------- ------------------------------------------------
  primary           #984B58   Primary actions, microphone, active navigation
  primary-pressed   #783642   Pressed states, emphasis
  accent            #C98D97   Decorative accents and charts, not small text
  primary-tint      #F4E3E5   Selected states, icon backgrounds
  background        #FFF9F5   App canvas
  surface           #FFFFFF   Cards, forms
  text              #38272B   Primary text
  text-secondary    #79656A   Secondary text
  border            #E6D8D6   Decorative dividers
  success           #166534   Success and positive status
  warning           #92400E   Audio warnings and caution
  danger            #B91C1C   Errors and destructive actions
  focus             #783642   Visible keyboard focus

Proposed typography: Inter for Latin, Noto Sans Devanagari for Hindi, with system sans-serif fallback. Use tabular numerals for money and quantities. Type scale: 12 caption, 14 secondary, 16 body/input, 20 section title, 24 page title, 32 dashboard metric (px). Line height 1.4--1.6 for body. Use 4px spacing grid (4, 8, 12, 16, 24, 32). Card radius 16px; input/button radius 12px; microphone circular. Use Lucide-style consistent outline icons with text labels. Ensure WCAG AA contrast (4.5:1 normal text, 3:1 large text and meaningful controls); validate final combinations in Figma. Never rely on colour alone.

## 3. Responsive layout and navigation

-   Mobile reference frame: 390 × 844; also test 360px width. Desktop: 1440 × 900; test tablet and intermediate widths. Use auto layout, flexible widths, safe-area padding and scrolling content. Minimum touch targets 48 × 48px.
-   Mobile bottom navigation: Home, Inventory, Khata, History, More. Global microphone above navigation, positioned so it does not obscure content. Desktop left sidebar with same destinations and persistent voice action. Voice overlay: mobile bottom sheet/full-screen when necessary; desktop side panel or modal. Keep keyboard, focus, close/cancel and back behaviour accessible.
-   Home is the launch screen. Quick actions: Sale, Purchase, Expense, Khata. More links to purchases, expenses, shop profile, settings; P1 suppliers and reports when implemented. No login, registration, OTP or account-switching screens. Do not show dead P1 controls in P0.

## 4. P0 screen inventory (14 primary screens)

  --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
  Screen                              Content and actions
  ----------------------------------- --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
  Home dashboard                      Shop name, today's sales, expenses, estimated profit, outstanding credit, sales overview, recent transactions, quick actions, global mic. Distinguish sales from cash received; profit is revenue minus cost of goods sold and relevant expenses, not revenue minus purchases.

  Inventory listing                   Search, category filter, product name, unit, available stock, selling price, add product.

  Product details                     Stock, unit, cost/selling price, relevant stock movements, edit action.

  Add/edit product                    Name, category, unit, initial stock on creation, cost price, selling price; validation. Stock changes after creation use recorded adjustments/purchases rather than silently overwriting history.

  Digital Khata                       Total outstanding dues, searchable customers, individual balances, add customer.

  Customer ledger                     Customer details, balance, credit and repayment history, add credit, record repayment.

  Add/edit customer                   Name, optional phone and address; validation.

  Transaction history                 All/sales/purchases/expenses/credit/repayment filters, date range, search, amount and status.

  Transaction details                 Line items, payment method, timestamp, linked customer, status, controlled cancellation/reversal with confirmation.

  Purchase management                 Purchase history, new purchase, details, stock replenishment. Optional supplier name in P0.

  Expense management                  Expense history, category, amount, date, new expense.

  More                                Links to purchases, expenses, shop profile and settings.

  Shop profile                        Editable demo shop name and optional business contact details; no account authentication.

  Settings                            Voice language preferences, audio feedback toggle, manual fallback help. Demo reset is deferred until essential P0 features are stable.
  --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

## 5. P0 transaction forms (5 reusable interfaces)

  ------------------------------------------------------------------------------------------------------------------------------------------
  Form                                Fields
  ----------------------------------- ------------------------------------------------------------------------------------------------------
  New sale                            Product rows, quantity/unit, unit price, total, cash/UPI/credit, customer required for credit, date.

  New purchase                        Product rows, quantity/unit, purchase cost, total, date, optional supplier name.

  New expense                         Category, amount, description, date.

  Add credit                          Customer, amount, description; standalone credit must not duplicate a credit sale.

  Record repayment                    Customer, amount, payment method, outstanding balance preview.
  ------------------------------------------------------------------------------------------------------------------------------------------

Use shared components for voice correction and manual entry. Allow decimal quantities where appropriate, positive amounts, INR formatting, clear inline errors, cancel and review/confirm. Never imply success before backend acknowledgement. Prevent duplicate submissions. Reversal must preserve an audit trail and correctly reverse related inventory/ledger effects; block or explain inconsistent reversals.

## 6. Voice assistant --- 10 P0 states

  -----------------------------------------------------------------------------------------------------------------------------------------
  State                               Design requirement
  ----------------------------------- -----------------------------------------------------------------------------------------------------
  Idle                                Large mic, sample commands, language selector, manual entry.

  Listening                           Live audio level/waveform, recording indicator, stop/cancel.

  Processing                          Clear progress status, prevent duplicate requests, cancel/recover where supported.

  Poor audio                          Specific warning where detectable, retry counter, manual entry.

  Transcription review                Editable recognised text; continue to structured review.

  Clarification                       Ask only for missing or ambiguous field, preserve known fields.

  Confirmation                        Transaction type, customer, products, quantities, amount, payment method; confirm, correct, cancel.

  Correction/manual fallback          Highlight field being corrected, speak again or type, retain other fields, return to confirmation.

  Success                             Actual saved result and relevant stock/Khata update; Done.

  Failure                             Explain service/network/validation failure, preserve draft where possible, retry or manual entry.
  -----------------------------------------------------------------------------------------------------------------------------------------

P0 uses an English UI with English, Hindi and Hinglish voice input and Hindi script support. Bengali is deferred. TTS depends on browser and device voices. All feedback must also be visible. Settings expose the recognition language and the browser processing or raw microphone preference. See ARCHITECTURE.md for the selected local model.

### Correction and audio feedback rules

-   The initial command creates a pending draft. Posting requires activating **Confirm and save** by click, tap or keyboard after reviewing the latest version. Spoken replies leave the draft pending.
-   Maximum two voice correction attempts per incorrect field; after two unsuccessful attempts recommend manual entry. Manual input is available from the first attempt. For poor audio, allow two retries then manual fallback. Preserve recognised fields. Reconfirm after any correction. Cancel discards pending transaction.
-   Example: merchant says Ramesh owes ₹150; transcript gives ₹1,500. Show amount and ask confirmation. On rejection ask for corrected amount only. After two failed voice retries, show numeric keyboard input. Review corrected ₹150 before save.
-   Audio feedback copy: "I couldn't hear you. Please speak again." / "Your voice is too low. Please speak closer to the microphone." / "Your voice wasn't clear. Please repeat your command." / "There may be too much background noise." / "I understood the customer, but couldn't identify the amount." / "Please enter the details manually." / "Voice services are temporarily unavailable. You can continue by typing."
-   Basic silence, volume and clipping checks plus browser noise suppression, echo cancellation, gain control and speech detection. Noise/interruption diagnosis is heuristic, not guaranteed; do not claim certainty. Calibrate during real-device testing. Do not record while TTS is speaking unless echo handling is verified.

## 7. User journeys to prototype in Figma

1.  Voice credit sale: Home → mic → listening → processing → review → confirm → success → inventory and Khata reflect sale.
2.  Wrong amount: review → reject → field correction → retry 1 → retry 2 if needed → manual input → review → confirm.
3.  Poor audio: listening → warning → retry or manual entry → validation → confirm.
4.  Manual sale: Home quick action → product rows → payment type → review → save.
5.  Repayment: Khata → customer ledger → repayment → confirm → updated balance.
6.  Purchase: quick action/More → purchase form → confirm → increased stock.
7.  Expense: quick action/More → expense form → confirm → dashboard/history updated.
8.  Service unavailable: voice error → manual entry → complete transaction without speech service.

## 8. P1 design backlog --- only after stable P0

-   Advanced contextual follow-ups (e.g., "Usne abhi 100 rupaye diye" resolves previous customer only when unambiguous).
-   Phase 6.1 shows **Continue by voice** on eligible voice credit-sale receipts. The existing voice dialog identifies the selected customer and offers a way to clear the context. The standard repayment editor handles clarification and explicit confirmation.
-   Voice clarification uses explicit product and customer choices with a manual fallback in the existing dialog and editor. Current stock and outstanding balance answers stay in the voice dialog. Acknowledged receipts and query results show localized summaries with optional speech.
-   Low-stock alerts use the existing inventory badge, filters and dashboard links. Product forms show the threshold in the product's inventory unit. History keeps its filters and includes an **Export CSV** action with progress and error feedback.
-   Supplier management and enhanced shop profiles are deferred until after submission.
-   Five additional design deliverables: voice query results, advanced contextual conversation, low-stock alerts, supplier listing/details, reports/export. Authentication remains deferred. P2 includes Bengali, OCR, barcode, advanced AI, multi-shop/employee accounts and other future extensions.

## 9. Figma organisation and component system

Suggested pages: 00 Cover & Brief; 01 Foundations; 02 Components; 03 P0 Mobile; 04 P0 Voice States; 05 P0 Desktop; 06 User Flows; 07 P1 Backlog; 08 Handoff. Use semantic variables for colour, spacing and typography; auto layout and constraints; component variants for default/hover/pressed/focus/disabled/loading/error/success as applicable. Use clear names such as Button/Primary, Navigation/Bottom, Voice/Confirmation, Form/Amount, Card/Metric, Ledger/Row. Components: buttons, icon buttons, inputs, numeric inputs, selects, search, chips, tabs, cards, product rows, transaction rows, customer rows, dialogs, bottom sheets, microphone, waveform, retry indicator, toast, empty/loading/error states, charts and navigation. Include empty data, long names, large values, offline/service errors and small-screen layouts. Avoid implying offline database writes; PWA installability does not guarantee offline business operations.

## 10. Handoff and acceptance

-   29 P0 screen/component-state deliverables (14 primary, 5 forms, 10 voice states), plus 5 P1 deliverables. Responsive variants and component states may increase frame count. Prioritise core journeys over decorative frames.
-   Prototype links for key journeys, annotated interactions, semantic tokens, component variants, responsive rules, accessibility checks, fictional sample data, and exportable icons/assets where needed.
-   Use the Figma file and handoff references below.
-   Codex implementation target: React + TypeScript + Vite + Tailwind, installable PWA, FastAPI + SQLAlchemy + PostgreSQL, Speaches, rule-based intent engine and FSM, Docker Compose. Figma is visual specification, not business logic. Use shared components and actual backend data; do not hardcode sample metrics as real data.
-   Main screen must launch without external secrets; speech failure must not block manual operation. Demo data only if publicly accessible; no authentication means no protection against other visitors. Production authentication and data isolation deferred.
-   Final review: navigation, touch targets, contrast, keyboard focus, confirmation/correction, two-retry fallback, all P0 forms, responsive layout, accurate money labels, empty/error states and no dead P1 controls.

## 11. Decisions and open items

The Figma file establishes the palette, typography, spacing and visual references. Minimum hit areas are 48 × 48 px, including icon-only actions. English UI and English/Hindi/Hinglish voice remain the P0 targets. Final microphone behavior and browser TTS availability depend on the device.

-   Use “Edit product” on the edit screen. Keep stock read-only there and use shared form and review components for audited stock adjustments.
-   Use a shared transaction-aware draft editor for voice and manual entry. Preserve recognized fields, show candidate selections and keep the draft pending until the merchant explicitly confirms the latest reviewed version.
-   Show save success after backend acknowledgement. Preserve the draft on an uncertain outcome and reuse the same idempotency key when checking or retrying that save.
-   Require a reversal reason and describe the recorded inventory and ledger effects. The product has no payment transfer capability. Defer the demo reset control until essential P0 features are stable.

## Final Figma Design Reference

Figma file: https://www.figma.com/design/f9LYuHKti1Kpg8rVlb2TXi/Untitled?node-id=0-1

File key: f9LYuHKti1Kpg8rVlb2TXi

Design foundations node: 2:113

Key handoff nodes: components (2:156), mobile Home (2:185), desktop Home and voice (2:4795), credit-sale confirmation (2:82), and resilience states (2:4934).

Use the Figma MCP integration to inspect the complete page, individual screens, reusable components, design tokens, layouts and interaction states.

Treat Figma as the visual source of truth and the technical Markdown documentation as the functional and architectural source of truth.

Implement the design using React, TypeScript and Tailwind CSS. Do not introduce unnecessary visual or architectural changes.
