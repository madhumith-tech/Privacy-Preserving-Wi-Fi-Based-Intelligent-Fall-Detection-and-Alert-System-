"""Modular SMTP email notification adapter for Wi-FiSense (stdlib only, no secret leaks)."""

from __future__ import annotations

import os
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Callable, Optional


def mask_email(email: Optional[str]) -> str:
    """Mask an email address for logs and viewer-level summaries (e.g., g***@example.com)."""
    raw = (email or "").strip()
    if "@" not in raw:
        return "***" if raw else "none"
    local, domain = raw.split("@", 1)
    prefix = local[:1] if local else "*"
    return f"{prefix}***@{domain}"


def mask_phone(phone: Optional[str]) -> str:
    """Mask a phone number keeping at most the trailing 4 characters."""
    raw = (phone or "").strip()
    if not raw:
        return "none"
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) <= 4:
        return "****"
    return f"***-{digits[-4:]}"


@dataclass(frozen=True)
class SMTPConfig:
    """Environment-sourced SMTP configuration (never serialized with credentials)."""

    enabled: bool = False
    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    from_address: str = ""
    use_tls: bool = True
    use_ssl: bool = False
    timeout_seconds: float = 10.0
    max_retries: int = 2

    @classmethod
    def from_env(cls) -> "SMTPConfig":
        enabled = os.environ.get("WIFISENSE_SMTP_ENABLED", "false").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        use_tls = os.environ.get("WIFISENSE_SMTP_USE_TLS", "true").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        use_ssl = os.environ.get("WIFISENSE_SMTP_USE_SSL", "false").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        raw_port = os.environ.get("WIFISENSE_SMTP_PORT", "587").strip()
        port = int(raw_port) if raw_port.isdigit() else 587
        raw_timeout = os.environ.get("WIFISENSE_SMTP_TIMEOUT_SECONDS", "10").strip()
        try:
            timeout_s = max(1.0, min(60.0, float(raw_timeout)))
        except ValueError:
            timeout_s = 10.0
        return cls(
            enabled=enabled,
            host=os.environ.get("WIFISENSE_SMTP_HOST", "").strip(),
            port=port,
            username=os.environ.get("WIFISENSE_SMTP_USERNAME", "").strip(),
            password=os.environ.get("WIFISENSE_SMTP_PASSWORD", ""),
            from_address=os.environ.get("WIFISENSE_SMTP_FROM", "").strip(),
            use_tls=use_tls,
            use_ssl=use_ssl,
            timeout_seconds=timeout_s,
        )

    @property
    def is_configured(self) -> bool:
        return bool(self.host and self.from_address and self.port > 0)

    def public_status(self) -> dict[str, Any]:
        """Return safe non-secret configuration diagnostics for API and UI."""
        return {
            "channel": "email_smtp",
            "enabled": self.enabled,
            "configured": self.is_configured,
            "host_configured": bool(self.host),
            "port": self.port,
            "auth_configured": bool(self.username and self.password),
            "from_masked": mask_email(self.from_address) if self.from_address else "unset",
            "use_tls": self.use_tls,
            "use_ssl": self.use_ssl,
            "sms_status": "NOT_IMPLEMENTED",
            "telegram_status": "NOT_IMPLEMENTED",
            "whatsapp_status": "NOT_IMPLEMENTED",
            "push_status": "NOT_IMPLEMENTED",
        }


@dataclass(frozen=True)
class DeliveryResult:
    """Outcome of one notification dispatch attempt (never claims 'read' or 'delivered')."""

    status: str  # sent | failed | skipped_unconfigured
    attempts: int
    provider_response: Optional[str] = None
    error_message: Optional[str] = None


class SMTPNotifier:
    """Sends plain-text emergency notifications over SMTP with bounded retries."""

    def __init__(
        self,
        config: Optional[SMTPConfig] = None,
        smtp_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.config = config or SMTPConfig.from_env()
        self._smtp_factory = smtp_factory

    def _connect(self) -> Any:
        if self._smtp_factory is not None:
            return self._smtp_factory(
                self.config.host,
                self.config.port,
                timeout=self.config.timeout_seconds,
            )
        if self.config.use_ssl:
            return smtplib.SMTP_SSL(
                self.config.host,
                self.config.port,
                timeout=self.config.timeout_seconds,
            )
        return smtplib.SMTP(
            self.config.host,
            self.config.port,
            timeout=self.config.timeout_seconds,
        )

    def send_email(
        self,
        *,
        to_email: str,
        subject: str,
        body_text: str,
    ) -> DeliveryResult:
        """Send an email via SMTP; returns 'sent' only when SMTP accepts the message."""
        if not self.config.enabled or not self.config.is_configured:
            return DeliveryResult(
                status="skipped_unconfigured",
                attempts=0,
                error_message="SMTP notifications are disabled or not fully configured in .env.",
            )
        recipient = (to_email or "").strip()
        if "@" not in recipient:
            return DeliveryResult(
                status="failed",
                attempts=0,
                error_message="Guardian email address is missing or invalid.",
            )

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.config.from_address
        msg["To"] = recipient
        msg.set_content(body_text)

        last_error: Optional[str] = None
        max_attempts = max(1, self.config.max_retries + 1)
        for attempt in range(1, max_attempts + 1):
            client: Any = None
            try:
                client = self._connect()
                if not self.config.use_ssl and self.config.use_tls:
                    client.starttls()
                if self.config.username and self.config.password:
                    client.login(self.config.username, self.config.password)
                refused = client.send_message(msg)
                if refused:
                    last_error = "SMTP server refused recipient address."
                    continue
                return DeliveryResult(
                    status="sent",
                    attempts=attempt,
                    provider_response="Accepted by SMTP server (delivery/read not guaranteed).",
                )
            except Exception as exc:  # noqa: BLE001
                # Never echo credentials or full tracebacks into logs or responses.
                err_name = type(exc).__name__
                err_msg = str(exc)
                if self.config.password and self.config.password in err_msg:
                    err_msg = err_msg.replace(self.config.password, "***")
                if self.config.username and self.config.username in err_msg:
                    err_msg = err_msg.replace(self.config.username, "***")
                last_error = f"{err_name}: {err_msg[:180]}"
            finally:
                if client is not None:
                    try:
                        client.quit()
                    except Exception:  # noqa: BLE001
                        pass

        return DeliveryResult(
            status="failed",
            attempts=max_attempts,
            error_message=last_error or "SMTP delivery failed.",
        )


def build_guardian_alert_email(
    *,
    event_id: str,
    participant_id: Optional[str],
    room_name: str,
    source_type: str,
    ai_verification_status: str,
    person_response_status: str,
    created_at_utc: str,
    response_url: str,
    trigger_reason: str,
    include_location: bool = False,
    location_text: Optional[str] = None,
) -> tuple[str, str]:
    """Build honest, clear, non-medical-diagnosis subject and body for guardian alert email.

    Location details are included ONLY when `include_location=True` AND `source_type == 'REAL'`
    (caller must additionally verify explicit consent and authorized guardian recipient).
    """
    person_label = participant_id or "Unassigned monitored individual"
    subject = f"[Wi-FiSense] Safety Check Needed ({person_label})"
    can_share_location = bool(
        include_location and str(source_type).upper() == "REAL" and (location_text or "").strip()
    )
    location_line = (
        f"Consented Location: {location_text.strip()}\n"
        if can_share_location
        else "Consented Location: Not shared (explicit consent not recorded)\n"
    )
    body = (
        "Wi-FiSense Research Prototype Notification\n"
        "------------------------------------------\n"
        f"Possible fall detected, please check on {person_label}.\n"
        "NOTE: Wi-FiSense is NOT a medical or emergency device, cannot determine injury,\n"
        "and does NOT claim or confirm that help or an ambulance was dispatched.\n\n"
        f"Event ID: {event_id}\n"
        f"Monitored Identifier: {person_label}\n"
        f"Data Source: {source_type}\n"
        f"AI Verification Status: {ai_verification_status} (Suspected fall: human check required)\n"
        f"Person Safety Response: {person_response_status}\n"
        f"Trigger Reason: {trigger_reason}\n"
        f"Time (UTC): {created_at_utc}\n"
        f"{location_line}\n"
        "NEXT STEPS:\n"
        "1. Try to check on or contact the person directly.\n"
        "2. Open the secure, expiring guardian response link below to record your decision:\n"
        f"   {response_url}\n"
        "3. If urgent medical help is needed, call your local emergency services directly.\n"
        "   (Wi-FiSense does NOT automatically dispatch ambulances or notify hospitals.)\n"
    )
    return subject, body
