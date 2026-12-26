"""Minimal-content notification email, with failures surfaced to the queue worker."""
from email.message import EmailMessage
import os
from pathlib import Path
import re
import smtplib
import ssl
import tempfile

from app.core.notification_policy import NotificationPolicy


def send_notification_email(address: str, message_key: str, rules: NotificationPolicy) -> None:
    if rules.delivery not in ("local", "smtp"):
        raise RuntimeError("Notification delivery is not enabled")
    if not re.fullmatch(r"[0-9a-f]{32}", message_key):
        raise ValueError("Invalid notification message key")
    sender = str(rules.smtp_sender or "timesheet@localhost")
    message = EmailMessage()
    message["From"] = sender
    message["To"] = address
    message["Subject"] = "A timesheet update is available"
    domain = sender.rsplit("@", 1)[1]
    message["Message-ID"] = f"<{message_key}@{domain}>"
    # No names, hours, projects, rejection reasons, dates or secrets in the email.
    message.set_content(
        f"You have a new timesheet notification. Sign in to view it:\n\n"
        f"{rules.public_origin}/notifications\n\n"
        "If you no longer use this account, contact your administrator."
    )
    if rules.delivery == "local":
        directory = rules.outbox_directory
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        destination = directory / f"{message_key}.eml"
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(dir=directory, prefix=".mail-", delete=False) as stream:
                temp_path = Path(stream.name)
                stream.write(message.as_bytes())
            # Stable key makes local re-delivery overwrite the same message,
            # not produce a second email file. Atomic publication.
            os.replace(temp_path, destination)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        return
    context = ssl.create_default_context()
    if rules.smtp_port == 465:
        connection = smtplib.SMTP_SSL(rules.smtp_host, 465, timeout=10, context=context)
    else:
        connection = smtplib.SMTP(rules.smtp_host, 587, timeout=10)
    with connection as smtp:
        if rules.smtp_port == 587:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
        if rules.smtp_username:
            smtp.login(rules.smtp_username, rules.smtp_password.get_secret_value())
        # Explicit envelope recipients; do not infer multiple recipients from headers.
        refused = smtp.send_message(message, from_addr=sender, to_addrs=[address])
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)
