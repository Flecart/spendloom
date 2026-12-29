# Changelog

## Unreleased

- Added recurring expense and income schedules with web and Telegram completion flows.
- Added income, contracts, external invoice tracking, partial payment allocations, and supporting documents.
- Added an optional exact-sender-allowlisted Gmail receipt importer using read-only OAuth.
- Added combined cash-flow, receivables, and due-item reporting while preserving existing expense APIs and exports.
- Raised minimum cryptography to 50 and Pillow to 13 to pick up upstream security fixes.
- Hardened CI: pinned actions to commit SHAs, replaced the deprecated Semgrep action, and added Dependabot cooldowns.
- Made the web app comfortable on phones: bottom navigation, foldable forms, a receipt editor that fits, and taking photos from the upload dialog.

## 0.2.0 — 2026-08-11

- Rebranded public surfaces as Spendloom with a new craft-inspired visual identity.
- Added durable, bounded Telegram conversation state, safe server tools, and expiring confirmations.
- Added categorisation provenance, editable settings records, range analytics, Alembic upgrades, and local install/remove scripts.
- Added open-source release material and CI configuration.

## 0.1.0

- Initial private receipt intake, review, export, and Telegram upload release.
