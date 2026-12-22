"""Usuários (equipe da loja e superadmin da plataforma) e refresh tokens."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class Usuario(IdMixin, TimestampMixin, Base):
    __tablename__ = "usuario"
    __table_args__ = (
        CheckConstraint(
            "perfil IN ('superadmin', 'dono', 'gerente', 'caixa', 'atendente', 'cozinha')",
            name="perfil",
        ),
        # Superadmin é o único perfil sem loja.
        CheckConstraint("(perfil = 'superadmin') = (loja_id IS NULL)", name="superadmin_sem_loja"),
        UniqueConstraint("loja_id", "email"),
        Index(
            "uq_usuario_email_superadmin",
            "email",
            unique=True,
            postgresql_where=text("loja_id IS NULL"),
        ),
    )

    loja_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("loja.id", ondelete="CASCADE")
    )
    nome: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254))
    senha_hash: Mapped[str] = mapped_column(String(255))
    perfil: Mapped[str] = mapped_column(String(12))
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    ultimo_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Login em duas etapas (TOTP, app autenticador). O segredo fica cifrado;
    # os códigos de recuperação, só como hash.
    totp_segredo: Mapped[str | None] = mapped_column(String(500))
    totp_ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    totp_recuperacao: Mapped[list[str] | None] = mapped_column(JSONB)
    # Comissão do garçom sobre o consumo das mesas dele (vazio: usa a da loja).
    comissao_percentual: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))


class RefreshToken(IdMixin, Base):
    """Refresh token rotativo. Guardamos só o hash; tokens da mesma `familia`
    descendem do mesmo login, e o reuso de um token já trocado revoga a família."""

    __tablename__ = "refresh_token"
    __table_args__ = (Index("ix_refresh_token_usuario_id", "usuario_id"),)

    usuario_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="CASCADE")
    )
    familia: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    usado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revogado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Navegador e sistema do login ("Chrome · Android"), para a lista de aparelhos.
    aparelho: Mapped[str | None] = mapped_column(String(60))


class SenhaReset(IdMixin, Base):
    """Pedido de "esqueci minha senha": guardamos só o hash do código enviado
    por e-mail. Vale uma vez e por pouco tempo."""

    __tablename__ = "senha_reset"
    __table_args__ = (Index("ix_senha_reset_usuario_id", "usuario_id"),)

    usuario_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="CASCADE")
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    usado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
