"""Storage adapters. Both expose the same small key/value API over one table.

Every document is stored as JSON with an integer version used for optimistic
concurrency, so SQLite (local) and DynamoDB (cloud) behave the same way.
"""
import json
import sqlite3
import threading


class Conflict(Exception):
    """Raised when a versioned write loses a race or a key already exists."""


class SqliteStore:
    def __init__(self, path=":memory:"):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS items (pk TEXT, sk TEXT, version INTEGER,"
            " data TEXT, PRIMARY KEY (pk, sk))")
        self._db.commit()

    def get(self, pk, sk):
        """Return (document, version) or (None, 0)."""
        with self._lock:
            row = self._db.execute(
                "SELECT data, version FROM items WHERE pk=? AND sk=?", (pk, sk)).fetchone()
        return (json.loads(row[0]), row[1]) if row else (None, 0)

    def create(self, pk, sk, doc):
        """Insert only if absent. Returns False if the key already exists."""
        with self._lock:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO items VALUES (?,?,1,?)", (pk, sk, json.dumps(doc)))
            self._db.commit()
            return cur.rowcount == 1

    def put(self, pk, sk, doc, version):
        """Replace a document only if its version still equals `version`."""
        if version == 0:
            if not self.create(pk, sk, doc):
                raise Conflict(f"{pk}/{sk} already exists")
            return
        with self._lock:
            cur = self._db.execute(
                "UPDATE items SET data=?, version=version+1 WHERE pk=? AND sk=? AND version=?",
                (json.dumps(doc), pk, sk, version))
            self._db.commit()
            if cur.rowcount != 1:
                raise Conflict(f"{pk}/{sk} changed concurrently")

    def query(self, pk, limit=None, newest_first=False, before=None):
        sql, args = "SELECT data FROM items WHERE pk=?", [pk]
        if before:
            sql += " AND sk<?"
            args.append(before)
        sql += " ORDER BY sk " + ("DESC" if newest_first else "ASC")
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [json.loads(r[0]) for r in rows]


class DynamoStore:
    """Same API on a DynamoDB table with keys pk (S) and sk (S)."""

    def __init__(self, table):
        self.table = table

    @staticmethod
    def _is_condition_failure(error):
        code = getattr(error, "response", {}).get("Error", {}).get("Code")
        return code == "ConditionalCheckFailedException"

    def get(self, pk, sk):
        item = self.table.get_item(Key={"pk": pk, "sk": sk}, ConsistentRead=True).get("Item")
        return (json.loads(item["data"]), int(item["version"])) if item else (None, 0)

    def create(self, pk, sk, doc):
        try:
            self.table.put_item(
                Item={"pk": pk, "sk": sk, "version": 1, "data": json.dumps(doc)},
                ConditionExpression="attribute_not_exists(pk)")
            return True
        except Exception as error:
            if self._is_condition_failure(error):
                return False
            raise

    def put(self, pk, sk, doc, version):
        if version == 0:
            if not self.create(pk, sk, doc):
                raise Conflict(f"{pk}/{sk} already exists")
            return
        try:
            self.table.put_item(
                Item={"pk": pk, "sk": sk, "version": version + 1, "data": json.dumps(doc)},
                ConditionExpression="#v = :v",
                ExpressionAttributeNames={"#v": "version"},
                ExpressionAttributeValues={":v": version})
        except Exception as error:
            if self._is_condition_failure(error):
                raise Conflict(f"{pk}/{sk} changed concurrently") from error
            raise

    def query(self, pk, limit=None, newest_first=False, before=None):
        values = {":pk": pk}
        condition = "pk = :pk"
        if before:
            condition += " AND sk < :before"
            values[":before"] = before
        kwargs = {"KeyConditionExpression": condition, "ExpressionAttributeValues": values,
                  "ScanIndexForward": not newest_first}
        out = []
        while True:
            if limit:
                kwargs["Limit"] = limit - len(out)
            page = self.table.query(**kwargs)
            out.extend(json.loads(i["data"]) for i in page.get("Items", []))
            last = page.get("LastEvaluatedKey")
            if not last or (limit and len(out) >= limit):
                return out
            kwargs["ExclusiveStartKey"] = last
