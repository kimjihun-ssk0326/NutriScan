"""Records Lambda tests that run without AWS.

    python -m unittest backend/tests/test_records.py

DynamoDB and S3 are in-memory fakes that behave like the real calls the
handler makes (query by user_id, newest first, Limit / ExclusiveStartKey,
conditional delete).
"""

import importlib.util
import json
import os
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from botocore.exceptions import ClientError

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-northeast-2")
os.environ["RECORDS_TABLE_NAME"] = "NutriScan-AnalysisRecords"
os.environ["UPLOAD_BUCKET"] = "test-bucket"

# backend/analyze also has a handler.py, so load this one under its own name.
spec = importlib.util.spec_from_file_location("records_handler", REPO / "backend" / "records" / "handler.py")
records = importlib.util.module_from_spec(spec)
sys.modules["records_handler"] = records
spec.loader.exec_module(records)

ME = "user-sub-me"
OTHER = "user-sub-other"


def make_item(user, n, status="success"):
    item = {
        "user_id": user,
        "record_id": f"{1765190000000 + n:013d}-{n:08x}",
        "created_at": f"2026-12-08T10:{n:02d}:00Z",
        "request_id": f"req-{n}",
        "s3_key": f"uploads/{user}/{n}.jpg",
        "status": status,
        "confidence": Decimal("0.9037"),
        "top_k": [{"food_id": "bibimbap", "confidence": Decimal("0.9037")}],
        "threshold": Decimal("0.35"),
        "model_version": "mnv3l-c1-20261204-d7b82b40",
        "classes_version": "v1",
    }
    if status == "success":
        item.update({"food_id": "bibimbap", "name_ko": "비빔밥",
                     "nutrition": {"basis": "100g", "kcal": Decimal("142"), "carbs_g": Decimal("18.84"),
                                   "protein_g": Decimal("6.86"), "fat_g": Decimal("4.32")}})
    return item


class FakeTable:
    def __init__(self, items):
        self.items = {(i["user_id"], i["record_id"]): i for i in items}

    def query(self, KeyConditionExpression, ScanIndexForward, Limit, ExclusiveStartKey=None):
        user = KeyConditionExpression.get_expression()["values"][1]
        rows = sorted((i for (u, _), i in self.items.items() if u == user),
                      key=lambda i: i["record_id"], reverse=not ScanIndexForward)
        if ExclusiveStartKey:
            assert ExclusiveStartKey["user_id"] == user
            rows = [r for r in rows if r["record_id"] < ExclusiveStartKey["record_id"]]
        page = rows[:Limit]
        out = {"Items": page}
        if len(rows) > Limit:
            out["LastEvaluatedKey"] = {"user_id": user, "record_id": page[-1]["record_id"]}
        return out

    def delete_item(self, Key, ConditionExpression, ReturnValues):
        k = (Key["user_id"], Key["record_id"])
        if k not in self.items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "DeleteItem")
        return {"Attributes": self.items.pop(k)}


class FakeS3:
    def __init__(self):
        self.deleted = []

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)

    def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
        assert ClientMethod == "get_object" and Params["Bucket"] == "test-bucket"
        return f"https://test-bucket.s3.ap-northeast-2.amazonaws.com/{Params['Key']}?X-Amz-Expires={ExpiresIn}"


def ev(route, sub=ME, query=None, record_id=None):
    e = {"routeKey": route, "requestContext": {"authorizer": {"jwt": {"claims": {"sub": sub}}}}}
    if query is not None:
        e["queryStringParameters"] = query
    if record_id is not None:
        e["pathParameters"] = {"record_id": record_id}
    if sub is None:
        e["requestContext"] = {}
    return e


class RecordsTest(unittest.TestCase):

    def setUp(self):
        self.mine = [make_item(ME, n) for n in range(5)] + [make_item(ME, 5, "not_food")]
        self.table = FakeTable(self.mine + [make_item(OTHER, 9)])
        self.s3 = FakeS3()
        patches = [mock.patch.object(records, "table", self.table),
                   mock.patch.object(records, "s3", self.s3)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def call(self, event):
        res = records.lambda_handler(event, None)
        return res["statusCode"], json.loads(res["body"])

    def test_list_newest_first_without_private_fields(self):
        status, body = self.call(ev("GET /records"))
        self.assertEqual(status, 200)
        ids = [r["record_id"] for r in body["records"]]
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertEqual(len(ids), 6)
        self.assertEqual(body["records"][0]["status"], "not_food")
        first_success = body["records"][1]
        self.assertEqual(first_success["nutrition"]["kcal"], 142)
        self.assertEqual(first_success["nutrition"]["carbs_g"], 18.84)
        self.assertNotIn("user_id", first_success)
        self.assertNotIn("s3_key", first_success)
        self.assertIsNone(body["next_cursor"])

    def test_image_url_only_for_my_photo_path(self):
        _, body = self.call(ev("GET /records"))
        url = body["records"][1]["image_url"]
        self.assertIn(f"/uploads/{ME}/", url)
        self.assertIn("X-Amz-Expires=900", url)

        # 경로가 내 폴더가 아니면 링크를 만들지 않는다.
        self.table.items[(ME, self.mine[0]["record_id"])]["s3_key"] = f"uploads/{OTHER}/9.jpg"
        _, body = self.call(ev("GET /records"))
        by_id = {r["record_id"]: r for r in body["records"]}
        self.assertNotIn("image_url", by_id[self.mine[0]["record_id"]])
        self.assertNotIn("s3_key", by_id[self.mine[0]["record_id"]])

    def test_real_presigned_url_is_regional(self):
        import boto3
        from botocore.config import Config
        real = boto3.client("s3", region_name="ap-northeast-2", aws_access_key_id="x", aws_secret_access_key="y",
                            config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
        link = real.generate_presigned_url("get_object", Params={"Bucket": "nutriscan-uploads-test", "Key": f"uploads/{ME}/1.jpg"}, ExpiresIn=900)
        self.assertTrue(link.startswith("https://nutriscan-uploads-test.s3.ap-northeast-2.amazonaws.com/uploads/"), link)

    def test_only_my_records(self):
        _, body = self.call(ev("GET /records"))
        self.assertNotIn("req-9", [r["request_id"] for r in body["records"]])

    def test_pagination(self):
        status, page1 = self.call(ev("GET /records", query={"limit": "4"}))
        self.assertEqual(status, 200)
        self.assertEqual(len(page1["records"]), 4)
        self.assertTrue(page1["next_cursor"])
        _, page2 = self.call(ev("GET /records", query={"limit": "4", "cursor": page1["next_cursor"]}))
        self.assertEqual(len(page2["records"]), 2)
        self.assertIsNone(page2["next_cursor"])

    def test_bad_limit_and_cursor(self):
        for query in ({"limit": "0"}, {"limit": "51"}, {"limit": "abc"}, {"cursor": "!!!"},
                      {"cursor": "bm90LWEtcmVjb3JkLWlk"}):
            with self.subTest(query=query):
                status, body = self.call(ev("GET /records", query=query))
                self.assertEqual(status, 400)
                self.assertEqual(body["error"]["type"], "INVALID_REQUEST")

    def test_delete_mine_also_deletes_photo(self):
        target = self.mine[2]
        status, body = self.call(ev("DELETE /records/{record_id}", record_id=target["record_id"]))
        self.assertEqual(status, 200)
        self.assertTrue(body["image_deleted"])
        self.assertEqual(self.s3.deleted, [target["s3_key"]])
        self.assertNotIn((ME, target["record_id"]), self.table.items)

    def test_cannot_delete_other_users_record(self):
        other_id = make_item(OTHER, 9)["record_id"]
        status, body = self.call(ev("DELETE /records/{record_id}", record_id=other_id))
        self.assertEqual(status, 404)
        self.assertIn((OTHER, other_id), self.table.items)
        self.assertEqual(self.s3.deleted, [])

    def test_delete_bad_id(self):
        for rid in ("", "abc", "../x", "1765190000000-ZZZZZZZZ"):
            with self.subTest(rid=rid):
                status, _ = self.call(ev("DELETE /records/{record_id}", record_id=rid))
                self.assertEqual(status, 400)

    def test_requires_login(self):
        status, body = self.call(ev("GET /records", sub=None))
        self.assertEqual(status, 401)

    def test_storage_error_is_502(self):
        with mock.patch.object(self.table, "query", side_effect=ClientError({"Error": {"Code": "InternalServerError"}}, "Query")):
            status, body = self.call(ev("GET /records"))
        self.assertEqual(status, 502)
        self.assertEqual(body["error"]["type"], "STORAGE_ERROR")


if __name__ == "__main__":
    unittest.main()
