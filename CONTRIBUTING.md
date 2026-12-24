# Contributing to WalletDesk

Use a fresh checkout under a disposable Windows account with no wallet profiles. Install Git, CPython 3.12 x64 with Tk and the Python launcher, and Node.js 24 or 26 with npm. Use the commands below for development checks. Neither launcher is needed.

## Isolated setup

```powershell
git clone https://github.com/FarisAbuShaqra/walletdesk.git walletdesk-check
Set-Location walletdesk-check
py.exe -3.12 -I -B -m venv .wd-runtime
.\.wd-runtime\Scripts\python.exe -I -B -m pip install --only-binary=:all: --require-hashes -r requirements.lock
.\.wd-runtime\Scripts\python.exe -I -B -m pip check
npm.cmd --prefix web ci --ignore-scripts --no-fund --no-audit
```

Package installation needs public registry access or a populated cache. The application needs no developer keys or environment file.

## Offline checks

```powershell
npm.cmd --prefix web run build
npm.cmd --prefix web test
.\.wd-runtime\Scripts\python.exe -I -B offline_tests.py
```

Build first because the Python tests check the production assets in `web/dist-3004`. The web build runs `tsc --noEmit` and Vite. The frontend tests use static React rendering, fake providers and a guard against network and subprocess access. The Python runner uses temporary storage, in-process HTTP and mocked Windows and RPC calls. It runs the desktop layout, web, transfer and multi-profile scenario suites. For the desktop unit tests alone, run `py -3 -I -S -B test_grid.py` in the isolated environment.

Keep graphical checks separate. Do not launch `test_windows.py`, the demo, Chrome or either launcher for automated tests. Passing these checks says nothing about a live Phantom session or a real transfer.

## Dependency versions

| Layer | Pinned packages |
| --- | --- |
| Local API | FastAPI 0.168.3, Uvicorn 0.58.0, Pydantic 2.14.4 |
| Network and transactions | HTTPX 0.29.0, solders 0.29.0 |
| Interface | React and React DOM 19.3.1, Lucide React 1.94.0 |
| Wallet integration | Wallet Standard app and features 1.1.1, Solana wallet features 1.5.0 |
| Build | TypeScript 7.1.2, Vite 8.4.5, Tailwind CSS 4.3.5 |

SQLite and Tk come with Python. See [requirements.lock](requirements.lock) and [the npm lockfile](web/package-lock.json) for transitive versions and integrity hashes.

## Changes for review

- Use synthetic fixtures and temporary directories. Never use real addresses, profiles, secrets, signatures, pairing codes, transaction records, screenshots or exports. Never automate unlocking, signing or approval.
- Exercise both success and failure paths with mocks. Preserve numbered profiles and existing storage paths. Keep authentication, origin checks and mainnet validation intact.
- Review new paths before adding them to the explicit allowlist in `.gitignore`. Stage files individually and inspect `git diff --cached` and `git diff --cached --check`.
- Explain the change, tests run and any untested behavior. Keep security-sensitive details out of public issues and pull requests. See [Security](SECURITY.md).
