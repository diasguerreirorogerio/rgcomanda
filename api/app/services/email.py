"""Envio de e-mail por SMTP (só texto). Sem SMTP configurado, registra no log
e devolve False: em desenvolvimento dá para copiar o link de lá."""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings

log = logging.getLogger(__name__)


def _enviar(msg: EmailMessage) -> None:
    s = get_settings()
    contexto = ssl.create_default_context()
    if s.smtp_ssl:
        cliente: smtplib.SMTP = smtplib.SMTP_SSL(
            s.smtp_host, s.smtp_port, context=contexto, timeout=20
        )
    else:
        cliente = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20)
    with cliente:
        if not s.smtp_ssl:
            cliente.starttls(context=contexto)
        if s.smtp_usuario:
            cliente.login(s.smtp_usuario, s.smtp_senha)
        cliente.send_message(msg)


async def enviar_email(para: str, assunto: str, texto: str) -> bool:
    s = get_settings()
    if not s.smtp_host:
        # O texto (com o link de redefinição) só vai para o log em desenvolvimento.
        if s.is_dev:
            log.info("email_sem_smtp", extra={"para": para, "assunto": assunto, "texto": texto})
        else:
            log.warning("email_sem_smtp", extra={"assunto": assunto})
        return False
    msg = EmailMessage()
    msg["From"] = s.smtp_remetente or s.smtp_usuario
    msg["To"] = para
    msg["Subject"] = assunto
    msg.set_content(texto)
    try:
        await asyncio.to_thread(_enviar, msg)
    except (OSError, smtplib.SMTPException):
        log.exception("email_falhou", extra={"para": para})
        return False
    return True
