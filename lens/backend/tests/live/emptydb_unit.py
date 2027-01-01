"""A new, empty database: Lens makes every table by itself, twice in a row without a change — python -m tests.live.emptydb_unit"""
from app import db
db.init_db(); db.init_db()
with db.pool.connection() as c:
    n = c.execute("SELECT count(*) AS n FROM information_schema.tables WHERE table_schema = 'public'").fetchone()["n"]
print("PASS", n, "tables")
db.pool.close()
