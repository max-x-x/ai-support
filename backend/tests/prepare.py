"""Create only the disposable project test DB, on the explicit Compose hostname."""

import os

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

options = conninfo_to_dict(os.environ["MIGRATION_DATABASE_URL"])
assert options["dbname"] == "support_test" and options["host"] == "db"
options["dbname"] = "postgres"
with psycopg.connect(make_conninfo(**options), autocommit=True) as conn:
    if not conn.execute("SELECT 1 FROM pg_database WHERE datname='support_test'").fetchone():
        conn.execute("CREATE DATABASE support_test")
