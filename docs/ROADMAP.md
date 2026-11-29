# Roadmap

The MVP completed Phase 5 and P0 acceptance, including physical Android testing. Later phases are planned work. [Project overview](../README.md)

| Phase | Work | Exit gate |
|---|---|---|
| 0 | Local Git, Docker scaffold, Figma-aligned dashboard shell and independent health probes | clean Compose starts dashboard without external keys, speech or a model download |
| 1 | Alembic schema, idempotent seed, shop/product/customer reads, stock movement and Khata ledger reads | fresh migration, repeat initialization, PostgreSQL constraints, persistence and shop scoping tested |
| 2 | Catalog writes, audited adjustments, atomic transaction posting, drafts and confirmation, history, reversals, Swagger | all five manual transaction types, mandatory scenario, rollback, concurrency, idempotency and same-origin docs tested |
| 3 | Responsive P0 UI, dashboard, inventory, Khata, history, forms | manual end-to-end flows, Figma alignment |
| 4 | Speaches integration, Medium default with a Small override, parser, draft correction and configurable microphone processing | automated regression, real audio and final physical microphone acceptance, two retries, no write before confirm, manual outage fallback |
| 5 | PWA, accessibility, integration tests, clean-start README | P0 acceptance and Android smoke test |
| 6 | P1 in order: context, clarification/fuzzy matching, voice queries, feedback, low-stock, suppliers, CSV, profile enhancements | each feature independently tested; hide unfinished controls |
| 7 | UI polish, freeze, verify clean clone, demo video, deck, submission | all required artifacts checked; user submits |

Phase 7 polish covers the history filter scrollbar, inventory unit labels and voice modal spacing. The pinned speech service has open dependency advisories. [Security and limitations](../README.md#security-and-limitations)
