# WalletDesk

Track SOL and CHEN across multiple Solana addresses on Windows. WalletDesk keeps the portfolio visible while Chrome is closed. Open a dedicated profile when you need Phantom to review a transfer.

![Portfolio overview with Atlas, Iris and Orion holding 16 SOL and 120,000 CHEN, with the last complete refresh and a 50/30/20 split](docs/images/portfolio.svg)

*Illustration with synthetic balances and prices. At $100 per SOL and $0.005 per CHEN, the three wallets total $2,200.*

## Explore a portfolio

- Add public addresses individually or in bulk. Assign labels, search by address or profile, and switch between cards and a table.
- Compare balances, USD estimates and each wallet’s share of CHEN. The dashboard refreshes every 60 seconds by default. Change the interval in Settings or refresh manually.
- Check **Last complete refresh** before relying on a total. A failed read can leave a cached balance visible. A stale or missing reading hides that asset’s total. Incomplete CHEN readings also hide the percentage breakdown.
- Map each address to a numbered Chrome profile. A profile can exist without Phantom installed. Check the full active address in Phantom whenever you connect.

Only native SOL and the configured CHEN mint are covered. Wrapped SOL, stakes, other tokens and DeFi positions are excluded. Prices are indicative. **Partial estimate** includes only fresh holdings with available prices.

## Run on Windows

Use Windows 10 or 11, Git, **Python 3.12 x64** with the Windows `py` launcher and Tk, and **Node.js 24 or 26** with npm. The Python wheel hashes target Windows x64. For profile actions, install Google Chrome and use [official Phantom](https://phantom.com/download) in the intended profile. Public address monitoring needs no wallet connection.

Run in PowerShell as a regular user.

```powershell
git clone https://github.com/FarisAbuShaqra/walletdesk.git
Set-Location walletdesk
.\Start-Web.cmd
```

The launcher installs pinned packages into `.wd-runtime` and `web/node_modules` on first use or after lockfile changes, checks the port before building the frontend, then starts FastAPI. Keep the console open.

1. Open [127.0.0.1:3004](http://127.0.0.1:3004/) manually. If the port is occupied or startup fails, stop and identify the listener before pairing.
2. Enter the latest one-time code from that console in **Pair this tab**. Reloading requires a fresh code. Keep both pairing and profile handoff codes private.
3. Choose **Monitor address** and enter a public address. The selected RPC provider receives it. Use **Settings** to disable optional price requests.
4. Use the lock icon to disconnect the tab. Press **Ctrl+C** in the launcher console to stop the server. Lock Phantom separately.

The web registry and transfer history are created automatically under `%LOCALAPPDATA%\WalletDesk`. The optional desktop fallback, `.\Start.cmd`, displays Windows previews of dedicated Chrome profiles. Close its launcher to exit. It shares the numbered folders under `%LOCALAPPDATA%\WalletGrid` and the profile lock with the web app. Use one launcher at a time. Lowering the profile count preserves the folders. Hide previews before handling sensitive information.

## Review a transfer

**Mainnet only.** Choose **Send**, select SOL or CHEN, and review the full sender, destination, amount, fees and any account creation cost. The example abbreviates identifiers for readability.

![Unsigned review from fictional profile 01 to DEMO2 for 1.25 SOL with a 0.000005 SOL estimated fee](docs/images/transfer-review.svg)

*Synthetic transfer illustration before approval. Nothing was signed or submitted.*

Accepting the plan opens a profile handoff. Match its number and purpose, then enter the separate handoff code in the matching local tab. Check the simulation, review the request in Phantom and verify the account, network, recipient, mint, amount and costs. Submission is a separate step after signing.

## Plan a distribution

Split a total equally or assign amounts to individual registered recipients. Equal CHEN splits can reserve one share for the source. Each recipient requires a separate simulation, approval and submission. A distribution can finish only in part.

![Unsigned CHEN distribution review with three fictional recipients allocated 6,000, 4,000 and 2,000 CHEN](docs/images/distribution.svg)

*Synthetic allocation of 12,000 CHEN. The three estimated fees total 0.000015 SOL, assuming existing token accounts.*

**If submission is uncertain, check History and use Recheck pending signatures.** A timeout can occur after a transfer reaches the network. Avoid repeating a payment until its outcome is known.

## Architecture

```text
Windows PC
  Dashboard (React + TypeScript) ─── loopback ─── FastAPI ─── SQLite
  Profile tab  ◀──── scoped handoff ────────────────┤
      ↕ user approval                              ├── Solana RPC
  Phantom in Chrome                                └── CoinGecko (optional)
```

FastAPI serves the built UI and JSON API on one origin. It reads finalized balances, builds and simulates transactions and submits signed requests. Phantom handles the keys. The configured CHEN mint is `88b1ZAR9286M7EdZsM5excgt42jbw8EArVLnupDyeyww`.

WalletDesk is independent and has not been independently audited. Never enter wallet secrets into it. Local records are unencrypted. Read the [security model and reporting guidance](SECURITY.md) before connecting a wallet.

## Build and test

After installing the dependencies as described in [Contributing](CONTRIBUTING.md), run these commands from the project root. No running server, browser or wallet is needed.

```powershell
npm.cmd --prefix web run build
npm.cmd --prefix web test
.\.wd-runtime\Scripts\python.exe -I -B offline_tests.py
```

The build includes strict TypeScript checks. The offline suites use simulated integrations. See the [dependency versions](CONTRIBUTING.md#dependency-versions) and [third-party notices](THIRD_PARTY_NOTICES.md).
