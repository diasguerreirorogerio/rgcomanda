"""Helpers de Row Level Security para usar nas migrations.

Toda tabela de negócio nova deve chamar `habilitar_rls(op, "tabela")` na
migration que a cria.
"""

from alembic.operations import Operations

RLS_ROLE = "rgcomanda_rls"
_EXPR_LOJA = "NULLIF(current_setting('app.loja_id', true), '')::uuid"


def criar_papel_rls(op: Operations) -> None:
    """Cria o papel sem login usado pela API em sessões de loja e permite
    que o usuário das migrations assuma esse papel."""
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RLS_ROLE}') THEN
                CREATE ROLE {RLS_ROLE} NOLOGIN NOINHERIT;
            END IF;
        END
        $$;
        """
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            -- PostgreSQL 16: quem cria o papel recebe só ADMIN OPTION; é
            -- preciso conceder SET para poder executar SET ROLE.
            IF NOT pg_has_role(current_user, '{RLS_ROLE}', 'SET') THEN
                EXECUTE format('GRANT {RLS_ROLE} TO %I WITH SET TRUE', current_user);
            END IF;
        END
        $$;
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {RLS_ROLE}")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {RLS_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {RLS_ROLE}"
    )


def habilitar_rls(op: Operations, tabela: str, coluna: str = "loja_id") -> None:
    """Liga RLS na tabela, só deixando ver/gravar linhas da loja corrente."""
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tabela} TO {RLS_ROLE}")
    op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY isolamento_loja ON {tabela} TO {RLS_ROLE} "
        f"USING ({coluna} = {_EXPR_LOJA}) WITH CHECK ({coluna} = {_EXPR_LOJA})"
    )


def desabilitar_rls(op: Operations, tabela: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS isolamento_loja ON {tabela}")
    op.execute(f"ALTER TABLE {tabela} DISABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE ALL ON {tabela} FROM {RLS_ROLE}")
