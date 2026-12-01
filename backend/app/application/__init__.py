"""Database-owning application workflows.

Application functions may query, lock, and mutate ORM rows.  The HTTP or worker
entry point that calls them owns the transaction boundary.
"""
