import os
import psycopg2

def get_conn():
    return psycopg2.connect(os.getenv("POSTGRES_URL", "postgresql://nimbus:nimbus@localhost:5432/nimbus"))
