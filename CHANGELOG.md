# Changelog

## Unreleased

- Added recurring expense and income schedules with web and Telegram completion flows.
- Added income, contracts, external invoice tracking, partial payment allocations, and supporting documents.
- Added an optional exact-sender-allowlisted Gmail receipt importer using read-only OAuth.
- Added combined cash-flow, receivables, and due-item reporting while preserving existing expense APIs and exports.
- Raised minimum cryptography to 50 and Pillow to 13 to pick up upstream security fixes.
- Hardened CI: pinned actions to commit SHAs, replaced the deprecated Semgrep action, and added Dependabot cooldowns.
- Made the web app comfortable on phones: bottom navigation, foldable forms, a receipt editor that fits, and taking photos from the upload dialog.
- Added "Install app" to the menu, with proper app icons.
- Receipt photos are now stored exactly as sent. Only images over 4 MB are reduced (to 4000 px, high quality), and HEIC is converted so that browsers can show it. Photos stored earlier stay as they are.
- The extraction prompt now includes the date on which the receipt was sent, to settle ambiguous, incomplete, or missing dates.
- Updated the Codex CLI to 0.178.0 for newer models.

## 0.2.0 — 2026-08-11

- Rebranded public surfaces as Spendloom with a new craft-inspired visual identity.
- Added durable, bounded Telegram conversation state, safe server tools, and expiring confirmations.
- Added categorisation provenance, editable settings records, range analytics, Alembic upgrades, and local install/remove scripts.
- Added open-source release material and CI configuration.

## 0.1.0

- Initial private receipt intake, review, export, and Telegram upload release.
