#!/usr/bin/env python
"""Diagnose TLS trust for the site under test (corporate proxy interception).

    uv run python scripts/tls_check.py                       # uses JIRA_BASE_URL
    uv run python scripts/tls_check.py --url https://your-site.atlassian.net

Answers two questions:

1. Does this machine trust the certificate the site actually presents?
2. If not, who issued it - a public CA (something is misconfigured) or a proxy CA
   (your network is re-signing HTTPS, e.g. Zscaler/Netskope)?

Typical intercepted output:

    FAILED  certificate verification failed: unable to get local issuer certificate
            issuer: C=US, O=Zscaler Inc., CN=Zscaler Intermediate Root CA
    -> Trust that CA:  NODE_EXTRA_CA_CERTS=/path/to/proxy-root.pem uv run pytest -m anon
       Blunt alternative: JIRA_IGNORE_HTTPS_ERRORS=1 (skips verification for the run)
"""

from __future__ import annotations

import argparse
import socket
import ssl
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jira_testkit.config import settings as _settings  # noqa: E402

PUBLIC_ISSUERS = ("digicert", "lets encrypt", "let's encrypt", "sectigo", "globalsign", "amazon", "google trust")


def _connect(host: str, port: int, verify: bool) -> tuple[dict, dict]:
    ctx = ssl.create_default_context() if verify else ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=15) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            cert = tls.getpeercert() or {}
            cipher = tls.cipher()
            version = tls.version()
    return cert, {"tls": version, "cipher": cipher[0] if cipher else "?"}


def _fmt(field: object) -> str:
    if isinstance(field, tuple):
        return ", ".join(f"{k}={v}" for part in field for k, v in part)
    return str(field)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=_settings.base_url, help="site to check (default: JIRA_BASE_URL)")
    args = ap.parse_args()
    if not args.url:
        print("no URL: pass --url or set JIRA_BASE_URL", file=sys.stderr)
        return 2

    host = urlparse(args.url if "//" in args.url else f"https://{args.url}").hostname
    if not host:
        print(f"could not parse a hostname out of {args.url!r}", file=sys.stderr)
        return 2

    print(f"site    : {args.url}")
    print(f"host    : {host}")
    print(f"setting : JIRA_IGNORE_HTTPS_ERRORS={int(_settings.ignore_https_errors)}")

    verified = True
    detail = ""
    try:
        cert, meta = _connect(host, 443, verify=True)
        print(f"verify  : OK - this machine trusts the chain ({meta['tls']}, {meta['cipher']})")
    except ssl.SSLCertVerificationError as exc:
        verified = False
        detail = getattr(exc, "verify_message", "") or str(exc)
        print(f"verify  : FAILED - {detail}")
        cert, meta = _connect(host, 443, verify=False)

    print(f"issuer  : {_fmt(cert.get('issuer', 'unknown'))}")
    print(f"subject : {_fmt(cert.get('subject', 'unknown'))}")
    print(f"expires : {cert.get('notAfter', 'unknown')}")
    print(f"protocol: {meta['tls']}  cipher: {meta['cipher']}")

    if verified:
        print("\nnothing to do: TLS is trusted as-is.")
        return 0

    issuer_text = _fmt(cert.get("issuer", "")).lower()
    public = any(name in issuer_text for name in PUBLIC_ISSUERS)
    print()
    if not public:
        print("VERDICT: this looks like TLS interception - the certificate is not from a public CA,")
        print("          so something on this network is re-signing HTTPS.")
    else:
        print("VERDICT: the chain is from a public CA but unverifiable - the local trust store is")
        print("         likely incomplete (proxy root missing, or a stale CA bundle).")

    print("\nFix, in order of preference:")
    print("  1. Trust the proxy CA (correct fix - verification stays on):")
    print("       macOS: security find-certificate -a -p /Library/Keychains/System.keychain > corp-ca.pem")
    print("       then:  NODE_EXTRA_CA_CERTS=$PWD/corp-ca.pem uv run pytest -m anon -v")
    print("     (Playwright's driver is Node-based, so NODE_EXTRA_CA_CERTS is what it reads.)")
    print("  2. Skip verification for this run only (blunt, quieter failures):")
    print("       JIRA_IGNORE_HTTPS_ERRORS=1 uv run pytest -m anon -v")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
