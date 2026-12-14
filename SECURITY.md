# Security Policy

## Reporting a Vulnerability

Please do not open public GitHub issues for security vulnerabilities. Report them privately to the repository maintainers with reproduction steps.

## Security Architecture

- **Passwords**: Hashed with `hashlib.scrypt` (`n=16384, r=8, p=1`) and random 16-byte salts.
- **Sessions**: 36-byte cryptographic tokens stored as SHA-256 hashes in SQLite, delivered via `HttpOnly` cookies (`Secure` on HTTPS, `SameSite=Lax`).
- **Muse Connector**: Authenticated separately via `X-API-Key` (`data/muse.key`, `chmod 600`).
- **SSRF Protection**: `monobot/web_price.py` and `monobot/web_browser.py` block non-HTTP schemes, `localhost`, `.local`, loopback, link-local, and private RFC1918 IP ranges.
- **No Stored Cards / No Auto-Send**: Monobot never stores credit card credentials and never sends emails or executes purchases without explicit user approval inside Muse.
