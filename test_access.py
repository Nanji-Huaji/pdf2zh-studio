"""Regression coverage for private job paths, including idempotent uploads."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient

import server
from accounts import Accounts


class AccountIsolationTest(unittest.TestCase):
    def test_proxy_origin_and_ssh_cookie(self):
        origin = "https://translate.example.com"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            accounts = Accounts(root)
            accounts.auth_file = root / "accounts"
            accounts.auth_file.write_text("test,example\n")
            with patch.multiple(server, accounts=accounts, TASKS=root / "tasks", jobs={},
                                PUBLIC_ORIGIN=origin, public_url=urlsplit(origin), public_hosts={urlsplit(origin).hostname}), \
                 TestClient(server.app, base_url="http://localhost", headers={"X-Studio-Request":"1"}) as client:
                form = {"username":"test", "password":"example"}
                blocked = client.post("/api/auth/login", data=form, headers={"Origin":"https://other.example.com"})
                self.assertEqual(blocked.status_code, 403)
                proxied = client.post("/api/auth/login", data=form, headers={"Origin":origin})
                proxied.raise_for_status()
                self.assertIn("; Secure", proxied.headers["set-cookie"])
                local = client.post("/api/auth/login", data=form, headers={"Origin":"http://localhost"})
                local.raise_for_status()
                self.assertNotIn("; Secure", local.headers["set-cookie"])

    def test_duplicate_upload_and_artifacts_stay_with_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            accounts = Accounts(root)
            accounts.auth_file = root / "accounts"
            accounts.auth_file.write_text("alice,one\nbob,two\n")
            task_id = str(uuid4())
            job = dict(id=task_id, owner="alice", name="private.pdf", created=0, status="done",
                       options={}, outputs={"mono": 1})
            with patch.multiple(server, accounts=accounts, TASKS=root / "tasks", jobs={task_id:job}), \
                 TestClient(server.app, base_url="http://localhost", headers={"X-Studio-Request":"1"}) as client:
                self.assertEqual(client.get("/api/jobs").status_code, 401)
                client.post("/api/auth/login", data={"username":"alice", "password":"one"}).raise_for_status()
                self.assertEqual(client.get("/api/jobs").json()[0]["id"], task_id)
                client.put("/api/settings", json={"qps":3}).raise_for_status()
                token = client.cookies.get(server.COOKIE)
                client.post("/api/auth/logout").raise_for_status()
                self.assertIsNone(accounts.user(token))
                client.post("/api/auth/login", data={"username":"bob", "password":"two"}).raise_for_status()
                self.assertEqual(client.get("/api/jobs").json(), [])
                self.assertEqual(client.get("/api/settings").json()["values"], {})
                for path in ("settings", "file/source", "file/mono", "preview/mono/1"):
                    self.assertEqual(client.get(f"/api/jobs/{task_id}/{path}").status_code, 404)
                for path in ("cancel", "retry"):
                    self.assertEqual(client.post(f"/api/jobs/{task_id}/{path}").status_code, 404)
                self.assertEqual(client.delete(f"/api/jobs/{task_id}").status_code, 404)
                duplicate = client.post("/api/jobs", data={"request_id":task_id, "options":"{}"},
                                        files={"file":("x.pdf", b"%PDF-", "application/pdf")})
                self.assertEqual(duplicate.status_code, 404)
                self.assertEqual(client.get("/api/jobs", headers={"X-Studio-Account":accounts.digest("alice")}).status_code, 409)
                accounts.auth_file.write_text("bob,new-password\n")
                self.assertEqual(client.get("/api/jobs").status_code, 401)


if __name__ == "__main__":
    unittest.main()
