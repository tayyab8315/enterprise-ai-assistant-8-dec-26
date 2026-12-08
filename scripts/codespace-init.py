"""Initialize only missing local settings; preserve an existing private .env."""
from pathlib import Path
import os
import secrets
import subprocess

from dotenv import dotenv_values, set_key


def run(args, sql):
    subprocess.run(args, input=sql, text=True, check=True)


def main():
    path = Path(".env")
    path.touch(mode=0o600, exist_ok=True)
    os.chmod(path, 0o600)
    values = dotenv_values(path, interpolate=False)

    def missing(key):
        return not values.get(key)

    def save(key, value):
        set_key(str(path), key, value, quote_mode="auto")
        values[key] = value
        os.chmod(path, 0o600)

    if missing("APPLICATION_DATABASE_URL"):
        password = secrets.token_hex(24)
        pg = ["sudo", "-n", "runuser", "-u", "postgres", "--", "psql", "-v", "ON_ERROR_STOP=1"]
        # The identifiers are fixed and generated passwords are hex only.
        # Recover partially created local resources without dropping any data.
        run(pg, "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='assistant_local') THEN CREATE ROLE assistant_local LOGIN; END IF; END $$;\n"
                f"ALTER ROLE assistant_local PASSWORD '{password}';\n")
        run(pg, "SELECT 'CREATE DATABASE assistant_local OWNER assistant_local' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname='assistant_local')\\gexec\n")
        save("APPLICATION_DATABASE_URL", f"postgresql+psycopg://assistant_local:{password}@127.0.0.1:5432/assistant_local")
    if missing("BUSINESS_DB_LOCAL_URL"):
        password = secrets.token_hex(24)
        run(["sudo", "-n", "mariadb"],
            "CREATE DATABASE IF NOT EXISTS business_local;\n"
            "CREATE USER IF NOT EXISTS 'assistant_reader'@'127.0.0.1';\n"
            f"ALTER USER 'assistant_reader'@'127.0.0.1' IDENTIFIED BY '{password}';\n"
            "GRANT SELECT ON business_local.* TO 'assistant_reader'@'127.0.0.1';\n")
        save("BUSINESS_DB_LOCAL_URL", f"mysql+pymysql://assistant_reader:{password}@127.0.0.1:3306/business_local")
    if missing("JWT_SECRET"):
        save("JWT_SECRET", secrets.token_urlsafe(48))
    defaults = {"APP_ENV":"development", "REDIS_URL":"redis://127.0.0.1:6379/0",
                "RATE_LIMIT_ENABLED":"true", "CHAT_API_ENABLED":"true", "ADMIN_API_ENABLED":"true",
                "LLM_PRIMARY_PROVIDER":"openrouter", "LLM_ALLOW_FALLBACK":"false"}
    for key, value in defaults.items():
        if missing(key):
            save(key, value)
    for key in ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "GEMINI_API_KEY", "GEMINI_MODEL"):
        if key not in values:
            save(key, "")
    print("Local configuration initialized. Existing configured values preserved.")


if __name__ == "__main__":
    main()
