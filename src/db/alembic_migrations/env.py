# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Alembic Environment
# ==============================================================================
# Fichier: src/db/alembic_migrations/env.py
# Description: Environnement Alembic pour les migrations.
#
# IMPORTANT : les modeles ORM doivent etre importes AVANT de lire
# `Base.metadata`, sinon `--autogenerate` produit une migration vide (ou
# destructrice : elle proposerait de supprimer toutes les tables).
# ==============================================================================

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.ext.asyncio import AsyncEngine

from src.db.database import Base
from src.config.settings import settings

# --- Enregistrement de TOUS les modeles dans Base.metadata --------------------
# `src.persistence.models_orm` importe les modeles core (ProjectModel,
# TaskModel, ExecutionLogModel, SkillRecordModel) et definit les tables
# complementaires (Sprint, TaskResult, Artifact) ainsi que leurs relations.
import src.persistence.models_orm  # noqa: F401,E402

# Convocation explicite des mappers : detecte les relations incoherentes
# avant de generer une migration, plutot qu'au premier acces en production.
from sqlalchemy.orm import configure_mappers  # noqa: E402

configure_mappers()

# This is the Alembic Config object
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set the database URL from settings (surcharge le .ini)
# `Settings` expose `get_database_url()` ; l'attribut `database_url` n'existe pas.
config.set_main_option("sqlalchemy.url", settings.get_database_url())

# Metadata cible pour 'autogenerate'
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Execute les migrations sans connexion (generation de SQL)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    """Applique les migrations sur une connexion synchrone."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Execute les migrations avec une connexion asynchrone."""
    connectable = AsyncEngine(
        engine_from_config(
            config.get_section(config.config_ini_section, {}),
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
            future=True,
        )
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())