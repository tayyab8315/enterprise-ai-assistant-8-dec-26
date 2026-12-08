from alembic import context

from enterprise_assistant.database import application_engine
from enterprise_assistant.identity import Base
from enterprise_assistant import telemetry
from enterprise_assistant import document_models  # register document metadata
from enterprise_assistant import memory_models  # register conversation metadata
from enterprise_assistant import business_models  # register policy metadata
from enterprise_assistant.settings import Settings

engine = application_engine(Settings())
if engine is None:
    raise RuntimeError("APPLICATION_DATABASE_URL is required for migrations")

try:
    if context.is_offline_mode():
        context.configure(url=engine.url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
    else:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
finally:
    engine.dispose()
