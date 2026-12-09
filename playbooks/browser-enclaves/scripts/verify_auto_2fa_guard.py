#!/usr/bin/env python3
"""Self-contained reference & verification probe for the Optional Browser Enclave Auto-2FA Addon.

Verifies all 5 fail-closed guardrails (Python 3 standard library only, zero external deps):
1. Default-OFF opt-in gate (`enabled=False` blocks all auto-2FA).
2. Vault/profile allowlist & `account_class` denylist (`financial`/`infra`/`admin`/`tier_b` hard-blocked).
3. Freshness window (`arrived_ts >= trigger_ts`, inbound only).
4. Portal keyword binding + glued-word digit lookaround OTP extraction.
5. High-risk action denylist (`wire`, `transfer`, `password reset`, `approve payment`, etc.).
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, Optional, Sequence, Tuple

DENY_ACCOUNT_CLASSES = frozenset({"financial", "infra", "admin", "tier_b"})

HIGH_RISK_ACTION_RE = re.compile(
    r"\b("
    r"wire|transfer|zelle|venmo|password\s+reset|reset\s+your\s+password|"
    r"new\s+payee|add\s+user|change\s+email|change\s+password|"
    r"approve\s+payment|authorize\s+payment|authorize\s+purchase|withdrawal|debit"
    r")\b",
    re.IGNORECASE,
)

OTP_CONTEXT_RE = re.compile(
    r"(?:code|otp|passcode|verification|verify|security|pin)[^\d]{0,24}(?<!\d)(\d{6,8})(?!\d)"
    r"|(?<!\d)(\d{6,8})(?!\d)[^\n]{0,24}(?:is\s+your|verification|code|passcode)",
    re.IGNORECASE,
)
OTP_FALLBACK_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")


def check_auto_2fa_policy(
    *,
    config: Dict[str, Any],
    vault_id: str,
    profile_slug: str,
    account_class: str = "consumer",
) -> Tuple[bool, str]:
    """Fail-closed opt-in policy check before any SMS/Email OTP poll."""
    if not bool(config.get("enabled", False)):
        return False, "auto_2fa_disabled_by_default"
    denied_classes = {str(c).lower() for c in config.get("deny_account_classes", DENY_ACCOUNT_CLASSES)}
    if str(account_class or "").lower() in denied_classes:
        return False, f"blocked_account_class:{account_class}"
    allowed_vaults = {str(v) for v in config.get("allowed_vault_ids", []) if str(v).strip()}
    allowed_slugs = {str(s) for s in config.get("allowed_profile_slugs", []) if str(s).strip()}
    if vault_id not in allowed_vaults and profile_slug not in allowed_slugs:
        return False, "not_in_opt_in_allowlist"
    return True, "allowed_opt_in"


def extract_safe_otp(
    *,
    body: str,
    sender: str,
    portal_keywords: Sequence[str],
    arrived_ts: float,
    trigger_ts: float,
    direction: str = "inbound",
) -> Tuple[Optional[str], str]:
    """Return `(otp_code, reason)` enforcing direction, freshness, portal match, and high-risk denylist."""
    if str(direction).lower() != "inbound":
        return None, "ignored_non_inbound"
    if float(arrived_ts) < float(trigger_ts):
        return None, "ignored_stale_before_trigger"
    text = str(body or "").strip()
    snd = str(sender or "").strip()
    if not text:
        return None, "empty_body"
    if HIGH_RISK_ACTION_RE.search(text):
        return None, "blocked_high_risk_action_keyword"
    haystack = f"{snd} {text}".lower()
    if not any(kw.lower() in haystack for kw in portal_keywords if kw.strip()):
        return None, "portal_keyword_mismatch"
    m = OTP_CONTEXT_RE.search(text)
    if m:
        code = m.group(1) or m.group(2)
        if code:
            return code, "matched_context_otp"
    m2 = OTP_FALLBACK_RE.search(text)
    if m2:
        return m2.group(1), "matched_6digit_otp"
    return None, "no_otp_digits_found"


def main() -> int:
    probes = []

    # 1. Default-OFF blocks even allowlisted profiles
    ok_off, r_off = check_auto_2fa_policy(
        config={"enabled": False, "allowed_profile_slugs": ["shop-demo"]},
        vault_id="vault-tier-a",
        profile_slug="shop-demo",
    )
    probes.append({"probe": "default_off_blocks", "ok": (not ok_off and r_off == "auto_2fa_disabled_by_default")})

    # 2. Financial class hard-blocked even when enabled & allowlisted
    ok_fin, r_fin = check_auto_2fa_policy(
        config={"enabled": True, "allowed_profile_slugs": ["bank-demo"]},
        vault_id="vault-tier-a",
        profile_slug="bank-demo",
        account_class="financial",
    )
    probes.append({"probe": "financial_hard_blocked", "ok": (not ok_fin and "blocked_account_class" in r_fin)})

    # 3. Glued-word HTML-stripped OTP extracted cleanly on fresh inbound message
    code_ok, r_ok = extract_safe_otp(
        body="ExampleShop sign-in verification code:847291 expires in 10m.",
        sender="no-reply@example.com",
        portal_keywords=["exampleshop"],
        arrived_ts=1005.0,
        trigger_ts=1000.0,
    )
    probes.append({"probe": "glued_word_otp_extracted", "ok": (code_ok == "847291" and r_ok == "matched_context_otp")})

    # 4. High-risk action denylist hard-blocks wire/password reset OTPs
    code_hr, r_hr = extract_safe_otp(
        body="ExampleShop code 992811 to authorize wire transfer of $500.",
        sender="alerts@example.com",
        portal_keywords=["exampleshop"],
        arrived_ts=1005.0,
        trigger_ts=1000.0,
    )
    probes.append({"probe": "high_risk_action_blocked", "ok": (code_hr is None and r_hr == "blocked_high_risk_action_keyword")})

    # 5. Stale pre-trigger OTP rejected
    code_stale, r_stale = extract_safe_otp(
        body="ExampleShop verification code 112233",
        sender="alerts@example.com",
        portal_keywords=["exampleshop"],
        arrived_ts=995.0,
        trigger_ts=1000.0,
    )
    probes.append({"probe": "stale_otp_rejected", "ok": (code_stale is None and r_stale == "ignored_stale_before_trigger")})

    overall = all(p["ok"] for p in probes)
    print(json.dumps({"overall_ok": overall, "probes": probes}, indent=2))
    return 0 if overall else 1


if __name__ == "__main__":
    sys.exit(main())
