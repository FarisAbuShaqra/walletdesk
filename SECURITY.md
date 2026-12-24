# Security and privacy

WalletDesk is a Windows desktop companion for Solana mainnet. It has no sandbox network mode. Live payments involve real funds. The project has not been independently audited.

## Trust boundaries

Use a trusted checkout, a private Windows account, a trusted browser and the official Phantom extension. Keep wallet creation, passwords, recovery phrases, private keys, unlocking and signing inside Phantom. Disable automatic approvals. A compromised PC, browser, extension, dependency or RPC provider can mislead you. Separate Chrome folders share one Windows security context.

The web service binds to IPv4 loopback on port 3004. Never expose it through a proxy, tunnel or port forward. It checks the peer, Host and Origin, requires JSON POST requests with a custom header for the API and restricts browser resources with a content security policy. A link can reach the pairing page. Pairing requires the one-time code printed to the launcher console. A code recovery request redisplays it there.

A dashboard bearer token stays in tab memory for up to 12 hours. Each profile handoff has a separate single-use code valid for three minutes. Its scoped session lasts up to ten minutes. The URL fragment identifies the profile and purpose. Verify both before entering the handoff code. End an unexpected handoff from the dashboard. Never share codes, console output or tokens.

## What leaves the computer

| Destination | Data |
| --- | --- |
| Selected Solana RPC, Solana Labs or PublicNode | Public addresses, mint, grouped balance queries, transaction data for simulations and signed submissions, and signature status queries |
| CoinGecko, enabled by default | SOL asset ID and CHEN mint for USD estimates. Disable quotes in Settings. Wallet addresses are excluded. |
| Solscan | Address or signature when you follow an explorer link |
| Chrome, Web Store and Phantom | Profile and extension activity under their own network policies |

Providers can observe IP addresses and timing and can associate batched addresses. Balances may come from different finalized slots. A stale quote, throttled RPC or partial refresh can leave values unavailable. Prices do not guarantee liquidity.

## Local records

- `%LOCALAPPDATA%\WalletDesk\portfolio.sqlite3` holds addresses, labels, profile mappings, settings, cached balances and the transfer journal, including recipients, amounts, costs and public signatures. Removing a wallet retains history. SQLite uses Windows file permissions without additional encryption.
- `%LOCALAPPDATA%\WalletGrid` holds desktop settings and numbered Chrome user data folders. An unused registry number may already have Chrome data. Removing a mapping or reducing the desktop count preserves those folders.
- Desktop previews can reveal any visible content in the selected windows. Hide them with **F8** while the dashboard has focus or close the dashboard. Closing a tab, preview or launcher leaves Phantom’s lock state unchanged. Lock Phantom manually.

## Before approval

A label, saved profile or recent address match cannot establish ownership or guarantee the current account. Compare full addresses in the intended profile. Verify the network, asset, mint, destination, amount, fees and rent independently. Stop on any discrepancy. Simulation cannot guarantee execution. Max SOL can drain the account.

Every recipient needs its own review. The service records a pending attempt before network submission. Timeouts may leave the result unknown. Check History and finality before taking any further action. Never repeat an uncertain payment or edit the database to bypass a pending status.

## Reporting a concern

Do not post exploit details or sensitive information publicly. If GitHub offers **Report a vulnerability** under this repository’s Security tab, use that private form. Otherwise, ask the maintainer for a private contact method in a public issue with no technical details. Wait for a confirmed private channel before sharing a minimal synthetic reproduction, affected version and expected behavior. Never send wallet material, live addresses, logs or screenshots.

For testing, follow the [offline instructions](CONTRIBUTING.md#offline-checks). Use fabricated identifiers and temporary storage. Avoid real profiles, live services and funded accounts.
