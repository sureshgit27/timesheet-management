"""Best-effort delivery after commit. Never log messages, credentials or URLs."""
from email.message import EmailMessage
import logging
import os
import secrets
import smtplib
import ssl
from urllib.parse import quote

from app.core.recovery_policy import recovery

logger = logging.getLogger(__name__)


def _deliver(address: str, subject: str, body: str) -> None:
    if recovery.delivery == "disabled":
        return
    message = EmailMessage()
    message["From"] = str(recovery.smtp_sender or "timesheet@localhost")
    message["To"] = address
    message["Subject"] = subject
    message.set_content(body)
    try:
        if recovery.delivery == "local":
            directory = recovery.outbox_directory
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = directory / f"{secrets.token_hex(16)}.eml"
            # Exclusive create; private permissions on POSIX. Windows inherits
            # the current user's home-directory ACLs.
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                stream.write(message.as_bytes())
        else:
            context = ssl.create_default_context()
            if recovery.smtp_port == 465:
                connection = smtplib.SMTP_SSL(recovery.smtp_host, 465, timeout=10, context=context)
            else:
                connection = smtplib.SMTP(recovery.smtp_host, 587, timeout=10)
            with connection as smtp:
                if recovery.smtp_port == 587:
                    smtp.ehlo()
                    smtp.starttls(context=context)
                    smtp.ehlo()
                if recovery.smtp_username:
                    smtp.login(recovery.smtp_username, recovery.smtp_password.get_secret_value())
                smtp.send_message(message)
    except Exception as exc:
        # SMTP exceptions may expose recipient/message content.
        logger.warning("Account email delivery failed (%s)", type(exc).__name__)


def send_reset_email(address: str, token: str) -> None:
    link = f"{recovery.public_origin}/reset-password#token={quote(token, safe='')}"
    _deliver(address, "Reset your Timesheet password",
             f"Open this link to reset your password:\n\n{link}\n\n"
             f"It expires in {recovery.expires_minutes} minutes and can be used once. "
             "If you did not request this, ignore the message.")


def send_password_changed(address: str) -> None:
    _deliver(address, "Your Timesheet password changed",
             "Your password was changed and all previous sessions were revoked. "
             "If you did not make this change, contact your administrator immediately.")
