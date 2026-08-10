import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.config import settings


def send_verification_email(email: str, code: str):
    if not settings.smtp_user or not settings.smtp_password:
        raise RuntimeError(
            "Не настроена почта SMTP. "
            "Проверь SMTP_USER и SMTP_PASSWORD в server/.env"
        )

    subject = "Код подтверждения ExamAssistant"

    text_body = f"""
Здравствуйте!

Ваш код подтверждения для ExamAssistant:

{code}

Код действует 10 минут.

Если вы не создавали аккаунт ExamAssistant — просто проигнорируйте это письмо.
""".strip()

    html_body = f"""
<html>
<body style="font-family: Arial, sans-serif; background:#f4f4f5; padding:25px;">
    <div style="max-width:520px; margin:auto; background:#ffffff; padding:30px; border-radius:14px;">
        <h2 style="color:#16a34a;">ExamAssistant</h2>

        <p>Здравствуйте!</p>

        <p>Ваш код подтверждения:</p>

        <div style="
            font-size:30px;
            letter-spacing:8px;
            font-weight:bold;
            color:#16a34a;
            padding:16px;
            background:#f0fdf4;
            border-radius:10px;
            text-align:center;
        ">
            {code}
        </div>

        <p style="margin-top:20px;">
            Код действует <b>10 минут</b>.
        </p>

        <p style="color:#71717a; font-size:12px;">
            Если вы не создавали аккаунт ExamAssistant,
            просто проигнорируйте это письмо.
        </p>
    </div>
</body>
</html>
""".strip()

    message = MIMEMultipart("alternative")
    message["Subject"] = subject
    message["From"] = f"{settings.smtp_from_name} <{settings.smtp_user}>"
    message["To"] = email

    message.attach(MIMEText(text_body, "plain", "utf-8"))
    message.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        with smtplib.SMTP(
            settings.smtp_host,
            settings.smtp_port,
            timeout=20,
        ) as server:
            server.starttls()
            server.login(
                settings.smtp_user,
                settings.smtp_password,
            )
            server.sendmail(
                settings.smtp_user,
                [email],
                message.as_string(),
            )

    except Exception as error:
        raise RuntimeError(
            f"Не удалось отправить письмо: {error}"
        )