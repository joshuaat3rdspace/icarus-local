"""Encrypted application state isolated to a single live phone pairing."""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import re
import secrets

ID = re.compile(r"[a-f0-9]{10}")
ALIAS = re.compile(r"[a-z][a-z0-9_-]{0,29}")
DAY = 86400
KINDS = {"turn":(24, DAY), "topic":(8, 1800), "reading":(8,900), "note":(16, 0), "report":(12, DAY), "review":(8, 1800),
         "page":(1, 1800), "project":(16, 0), "confirm":(4, 300), "bedrock":(1, 0),
         "profile_grant":(1, 0)}


class Locker:
    def __init__(self, box, pairing):
        self.box, self.session = box, pairing

    @contextmanager
    def transaction(self):
        b = self.box
        with b.lock, b.db:
            if not b.db.in_transaction:
                b.db.execute("BEGIN IMMEDIATE")
            if not self.session or self.session != b.get("pairing") or b.get("mode") != "active":
                raise ValueError("Pairing changed or is inactive")
            yield b.db

    def _aad(self, key, kind, expires):
        return json.dumps([self.session, key, kind, expires]).encode()

    def _read(self, row):
        data = row["data"]
        return json.loads(self.box.cipher.decrypt(data[:12], data[12:],
                          self._aad(row["id"], row["kind"], row["expires"])))

    def rows(self, kind):
        with self.transaction() as db:
            return [(r["id"], self._read(r)) for r in db.execute(
                "SELECT * FROM phone WHERE kind=? AND (expires=0 OR expires>?) ORDER BY rowid DESC",
                (kind, self.box.now()))]

    def put(self, kind, value, *, replace=None):
        limit, ttl = KINDS[kind]
        expires = int(self.box.now()) + ttl if ttl else 0
        key = replace or secrets.token_hex(5)
        raw = json.dumps(value, ensure_ascii=False).encode()
        if len(raw)>196608 or not ID.fullmatch(key):
            raise ValueError("Item too large or identifier invalid")
        nonce = os.urandom(12)
        blob = nonce + self.box.cipher.encrypt(nonce, raw, self._aad(key,kind,expires))
        with self.transaction() as db:
            if replace and db.execute("DELETE FROM phone WHERE id=? AND kind=?",(key,kind)).rowcount != 1:
                raise ValueError("Record not found")
            db.execute("DELETE FROM phone WHERE expires>0 AND expires<=?",(self.box.now(),))
            if kind in ("note","project","review","confirm") and db.execute(
                    "SELECT count(*) FROM phone WHERE kind=?", (kind,)).fetchone()[0]>=limit:
                raise ValueError("Clear an existing item first")
            if db.execute("INSERT OR IGNORE INTO phone VALUES(?,?,?,?)",(key,kind,expires,blob)).rowcount!=1:
                raise ValueError("Identifier collision")
            db.execute("DELETE FROM phone WHERE kind=? AND id NOT IN (SELECT id FROM phone WHERE kind=? ORDER BY rowid DESC LIMIT ?)",
                       (kind,kind,limit))
        return key

    def delete(self, kind, key=None):
        with self.transaction() as db:
            return db.execute("DELETE FROM phone WHERE kind=? AND (? IS NULL OR id=?)",
                              (kind,key,key)).rowcount

    def consume(self, key, expected, kind="review"):
        """Compare and consume the exact reviewed request once, after local authentication."""
        with self.transaction() as db:
            row = db.execute("SELECT * FROM phone WHERE kind=? AND id=? AND expires>?",
                             (kind,key,self.box.now())).fetchone()
            if not row or self._read(row) != expected:
                raise ValueError("Stale or cancelled request")
            db.execute("DELETE FROM phone WHERE id=?", (key,))

    def roots(self):
        return {record["name"]:record for _, record in self.rows("project")}

    def root(self, name):
        data = self.roots().get(name)
        if not data:
            raise ValueError("Register this project locally first")
        path = Path(data["path"])
        if project_identity(name,path)!=data:
            raise ValueError("Registered directory changed")
        return path


def project_identity(name, root):
    if not ALIAS.fullmatch(name) or not root.is_absolute() or root.resolve()!=root:
        raise ValueError("Use a simple name and an absolute path")
    st = root.stat()
    if (root in (Path("/"), Path.home()) or not (root/".git").is_dir()
            or (root/".git").is_symlink() or st.st_uid!=os.getuid() or st.st_mode & 0o022):
        raise ValueError("Expected a private owner-controlled Git checkout")
    return dict(name=name,path=str(root),device=st.st_dev,inode=st.st_ino)
