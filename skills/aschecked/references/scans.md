# Scans

Which scanners to suggest under "Scans to run yourself", by stack and platform, and the traps in reading their output. Run a scanner during the review only if it is already installed, where step 6 of SKILL.md says; never install one.

## Suggest by stack and platform

Pick two to four that fit the project, each with one line on what it adds.

| Stack or platform | Scan | What it adds |
|---|---|---|
| Any GitHub repository | GitHub secret scanning and push protection (repository settings, Security) | Finds keys in the whole history and blocks new ones on push |
| Any GitHub repository | Dependabot alerts | Known-vulnerable packages, with a pull request to update |
| Any project with a lock file | `osv-scanner` | Known-vulnerable packages from the OSV database, across npm, PyPI, Go, Rust and others |
| Any project | `gitleaks` with `--redact` | Keys in the files and the history, with values hidden |
| Supabase | Supabase Security Advisor and Performance Advisor (dashboard) | Tables without row level security, risky functions, exposed views |
| Firebase | Rules Playground (Firebase console, Rules tab) | Tries a read or write as a given user against the live rules |
| Lovable | Lovable's Security view: the Quick scan runs on publish; run the Deep scan too | Checks the code and the live database settings; the Deep scan also reviews the app's own permissions logic |
| Electron | `npx @electron/fuses read --app <built app>`; the platform's signature check (`codesign -dv`, Windows file properties) | Shows which fuses are on and whether the build is signed |
| Bolt, Replit, other builders | The platform's own security or deployment check, where it has one | Platform-specific settings the code does not show |
| npm projects | `npm audit --package-lock-only --ignore-scripts` | Known-vulnerable packages; sends the package list to npm |
| Python projects | `pip-audit -r requirements.txt --no-deps --disable-pip` (it stops unless every line is pinned to an exact version) | Known-vulnerable packages; sends the package list to PyPI; without those two flags it resolves packages the way an install does |
| Any project with its own code | Semgrep, `semgrep scan --config auto` | Risky code patterns, such as user text placed into a query or a page; downloads its rules and sends the project's address and usage data to Semgrep |
| GitHub Actions | `zizmor` | Risky workflow patterns: untrusted input in shells, unpinned actions, broad rights |
| Web app in production | Mozilla HTTP Observatory | Security headers and HTTPS settings of the live site |

## Traps

- **Build-only noise:** most `npm audit` findings are in development tools that never reach users. Say which are which instead of passing on a count.
- **Public-by-design keys:** a Supabase anon or publishable key, a Firebase web `apiKey`, a Stripe publishable key are meant to be in the client. Name them as public by design; the question is what the rules let that key do.
- **A clean scan is not a clean bill:** scanners do not read access rules, business logic or claims on screen. Never write that a scan found nothing as a sign the project is fine.
- **Scanners read their settings from the scanned folder:** a project's own `.gitleaks.toml` or `.gitleaksignore` can hide findings. The command in step 6 overrides the first; the second still applies, so say when one is present.
- **Values:** never paste a scanner's raw output that shows a value. gitleaks only with `--redact`.
- **Sending data out:** `npm audit` and an online `osv-scanner` send the package list (not the code) to an outside service; say so in the report.
- **Framework protections count:** a framework's built-in protection (for example form tokens against forged requests, or templates that escape HTML) counts: cite it by its setting. Report it only where it is switched off or worked around, or where it does not cover the case (a link a user supplies, a GET route that changes data, a route that skips the check).
- **Missing basics rank lower:** a missing limit on how often or a missing header ranks below a problem that lets someone take, change or erase data, money or accounts, unless the missing limit is itself how that happens (password guessing on login, or a route that spends money or sends messages).
- **Static analysis is suggested, never run:** Semgrep and tools like it go under "Scans to run yourself" only. Their usual setting downloads rules and sends the project's address and usage data, and a `.semgrepignore` in the project can hide files from them.
- **Live sites are the owner's:** a scan of a live site (headers, the HTTP Observatory, any probe) is run only by the owner, on the owner's own site; the review never sends one.
