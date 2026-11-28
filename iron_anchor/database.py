"""Small query adapter used by the API's routes and services."""

from .supabase_client import get_supabase


class SupabaseDatabase:
    def __init__(self, client):
        self.client = client

    @staticmethod
    def _filters(query, filters):
        for field, expression in (filters or {}).items():
            if field == "or":
                query = query.or_(expression.strip().removeprefix("(").removesuffix(")"))
                continue
            if field == "and":
                clauses = expression.strip().removeprefix("(").removesuffix(")").split(",")
                for clause in clauses:
                    column, operator, value = clause.split(".", 2)
                    query = query.filter(column, operator, value)
                continue
            operator, separator, value = str(expression).partition(".")
            if not separator:
                operator, value = "eq", str(expression)
            if operator == "is":
                query = query.is_(field, value)
            else:
                query = query.filter(field, operator, value)
        return query

    @staticmethod
    def _data(response):
        rows = response.data or []
        if isinstance(rows, list):
            return [{key: value for key, value in row.items() if key != "id"} if isinstance(row, dict) else row for row in rows]
        return rows

    def select(self, table, filters=None, columns="*", limit=20, offset=0, order=None):
        if columns == "*":
            from .registry import TABLES
            spec = TABLES.get(table)
            if spec:
                columns = ",".join(spec.read_columns)
        query = self.client.table(table).select(columns)
        query = self._filters(query, filters)
        if order:
            column, _, direction = order.partition(".")
            query = query.order(column, desc=direction.lower() == "desc")
        start = max(int(offset), 0)
        count = min(max(int(limit), 1), 100)
        return self._data(query.range(start, start + count - 1).execute())

    def count(self, table, filters=None):
        query = self.client.table(table).select("*", count="exact", head=True)
        query = self._filters(query, filters)
        return query.execute().count or 0

    def rpc(self, name, params):
        return self.client.rpc(name, params).execute().data

    def sync_upsert(self, table, pk, insert_columns, update_columns, rows):
        return self.rpc("sync_merge_rows", {
            "_table_name": table,
            "_pk_column": pk,
            "_insert_columns": insert_columns,
            "_update_columns": update_columns,
            "_rows": rows,
        })

    def insert(self, table, rows, conflict=None):
        query = self.client.table(table)
        if conflict:
            query = query.upsert(rows, on_conflict=conflict, ignore_duplicates=True)
        else:
            query = query.insert(rows)
        return self._data(query.execute())

    def update(self, table, filters, body):
        query = self._filters(self.client.table(table).update(body), filters)
        return self._data(query.execute())

    def delete(self, table, filters):
        query = self._filters(self.client.table(table).delete(), filters)
        return self._data(query.execute())


def get_db():
    from flask import current_app

    if current_app.config.get("DB") is not None:
        return current_app.config["DB"]
    return SupabaseDatabase(get_supabase(require_server_key=True))
