"""Analyze Lambda tests that run without AWS.

    python -m unittest backend/tests/test_analyze.py

S3, DynamoDB and SageMaker are replaced by in-memory fakes:
- S3 returns the bytes of a small generated JPEG (or NUTRISCAN_TEST_IMAGE).
- DynamoDB answers from data/foods-v1.json, the file loaded into NutriScan-FoodNutrition.
- SageMaker returns a canned model response, or

REAL MODEL (optional): set NUTRISCAN_MODEL_DIR to an extracted model.tar.gz folder
(model.pt, model-card.json, classes-v1.json). The fake endpoint then runs
ml/inference/inference.py on the image, so one photo goes through the same code
path as production: S3 bytes -> inference.transform_fn -> handler -> nutrition.
Needs torch, torchvision and Pillow. Optionally NUTRISCAN_TEST_IMAGE=<food photo>.

These are not AWS results. They prove the handler and the model contract agree
before anything billable is created.
"""

import io
import json
import os
import struct
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ANALYZE = REPO / "backend" / "analyze"

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-northeast-2")
os.environ["UPLOAD_BUCKET"] = "test-bucket"
os.environ["FOOD_TABLE_NAME"] = "NutriScan-FoodNutrition"
os.environ["MODEL_THRESHOLD"] = "0.35"

sys.path.insert(0, str(ANALYZE))
import handler  # noqa: E402
import nutrition  # noqa: E402
import records_store  # noqa: E402

from botocore.exceptions import ClientError, ReadTimeoutError  # noqa: E402

USER = "user-sub-1234"
KEY = f"uploads/{USER}/abc.jpg"
MODEL_DIR = os.environ.get("NUTRISCAN_MODEL_DIR")
TEST_IMAGE = os.environ.get("NUTRISCAN_TEST_IMAGE")


def tiny_jpeg():
    # Smallest valid JFIF header is enough for the handler's magic-byte check;
    # the real-model test builds a decodable image with Pillow instead.
    return b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9 + b"\xff\xd9"


def event(key=KEY, sub=USER):
    return {
        "requestContext": {"authorizer": {"jwt": {"claims": {"sub": sub}}}},
        "body": json.dumps({"s3_key": key}),
    }


class FakeBody:
    def __init__(self, data):
        self._buf = io.BytesIO(data)

    def read(self, n=-1):
        return self._buf.read(n)


class FakeS3:
    def __init__(self, data, content_type="image/jpeg"):
        self.data, self.content_type = data, content_type

    def get_object(self, Bucket, Key):
        if Key != KEY:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": FakeBody(self.data), "ContentType": self.content_type}


class FakeFoodTable:
    def __init__(self):
        data = json.loads((REPO / "data" / "foods-v1.json").read_text(encoding="utf-8"), parse_float=Decimal)
        self.items = {
            f["food_id"]: {**f, "data_version": data["version"], "nutrition_source": data["nutrition_source"]}
            for f in data["foods"]
        }

    def get_item(self, Key):
        item = self.items.get(Key["food_id"])
        return {"Item": item} if item else {}


def model_result(**overrides):
    result = {
        "status": "accepted",
        "food_id": "bibimbap",
        "confidence": 0.9312,
        "reject_reason": None,
        "top_k": [
            {"food_id": "bibimbap", "confidence": 0.9312},
            {"food_id": "kimchi_fried_rice", "confidence": 0.0281},
            {"food_id": "bulgogi", "confidence": 0.0107},
        ],
        "threshold": 0.35,
        "model_version": "mnv3l-c1-20261204-d7b82b40",
        "classes_version": "v1",
        "inference_ms": 48.3,
    }
    result.update(overrides)
    return result


class FakeSageMaker:
    """Stands in for boto3 sagemaker-runtime. `answer` is a dict, an exception, or a callable."""

    exceptions = handler.sagemaker.exceptions

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def invoke_endpoint(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answer(kwargs) if callable(self.answer) else self.answer
        if isinstance(answer, Exception):
            raise answer
        return {"Body": FakeBody(json.dumps(answer).encode())}


def has_float(value):
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(has_float(v) for v in value.values())
    if isinstance(value, list):
        return any(has_float(v) for v in value)
    return False


class FakeRecordsTable:
    """NutriScan-AnalysisRecords stand-in. Set `fail` to simulate a DynamoDB error."""

    def __init__(self, fail=False):
        self.items, self.fail = [], fail

    def put_item(self, Item, ConditionExpression=None):
        if self.fail:
            raise ClientError({"Error": {"Code": "ProvisionedThroughputExceededException"}}, "PutItem")
        # DynamoDB rejects Python floats; every number must already be Decimal
        assert not has_float(Item), Item
        self.items.append(Item)


class HandlerTestBase(unittest.TestCase):
    image = None

    def run_handler(self, answer, endpoint="nutriscan-food-classifier", ev=None,
                    records=None, food_table=None):
        data = self.image or tiny_jpeg()
        fake_sm = FakeSageMaker(answer)
        with mock.patch.object(handler, "s3", FakeS3(data)), \
             mock.patch.object(handler, "sagemaker", fake_sm), \
             mock.patch.object(nutrition, "table", food_table or FakeFoodTable()), \
             mock.patch.object(records_store, "table", records), \
             mock.patch("builtins.print"), \
             mock.patch.dict(os.environ, {"SAGEMAKER_ENDPOINT_NAME": endpoint}):
            res = handler.lambda_handler(ev or event(), None)
        return res["statusCode"], json.loads(res["body"]), fake_sm


class HandlerMappingTest(HandlerTestBase):

    def test_accepted_returns_nutrition(self):
        status, body, sm = self.run_handler(model_result())
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["nutrition"]["name_ko"], "비빔밥")
        self.assertEqual(body["nutrition"]["kcal"], 142.0)
        self.assertIn("K-FCDB", body["nutrition"]["nutrition_source"])
        # 1인분 = K-FCDB 식품중량 450g → 142 kcal × 4.5
        serving = body["nutrition"]["serving"]
        self.assertEqual(serving["label"], "1인분 450g")
        self.assertEqual(serving["kcal"], 639.0)
        self.assertEqual(serving["carbs_g"], 84.8)
        call = sm.calls[0]
        self.assertEqual(call["ContentType"], "image/jpeg")
        self.assertEqual(call["Accept"], "application/json")
        self.assertEqual(call["CustomAttributes"], "threshold=0.35")

    def test_every_food_class_has_nutrition(self):
        # Each accepted food_id must resolve in FoodNutrition, or users get a 502.
        classes = json.loads((REPO / "data" / "classes-v1.json").read_text(encoding="utf-8"))
        for c in classes["classes"]:
            if not c["is_food"]:
                continue
            with self.subTest(food_id=c["food_id"]):
                top = [{"food_id": c["food_id"], "confidence": 0.9},
                       {"food_id": "not_food", "confidence": 0.05},
                       {"food_id": "mandu", "confidence": 0.01}]
                status, body, _ = self.run_handler(model_result(food_id=c["food_id"], top_k=top))
                self.assertEqual(status, 200, body)
                self.assertEqual(body["nutrition"]["name_ko"], c["name_ko"])
                self.assertIsNotNone(body["nutrition"]["serving"], c["food_id"])

    def test_not_food_is_422(self):
        status, body, _ = self.run_handler(model_result(
            status="rejected", food_id=None, reject_reason="not_food", confidence=0.98,
            top_k=[{"food_id": "not_food", "confidence": 0.98},
                   {"food_id": "mandu", "confidence": 0.01},
                   {"food_id": "kimbap", "confidence": 0.005}]))
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["type"], "NOT_FOOD")
        self.assertNotIn("nutrition", body)

    def test_low_confidence_is_422_with_candidates(self):
        status, body, _ = self.run_handler(model_result(
            status="rejected", food_id=None, reject_reason="low_confidence", confidence=0.31,
            top_k=[{"food_id": "bulgogi", "confidence": 0.31},
                   {"food_id": "jeyuk_bokkeum", "confidence": 0.29},
                   {"food_id": "samgyeopsal", "confidence": 0.09}]))
        self.assertEqual(status, 422)
        self.assertEqual(body["error"]["type"], "LOW_CONFIDENCE")
        self.assertEqual(body["model_result"]["top_k"][0]["food_id"], "bulgogi")
        self.assertNotIn("nutrition", body)

    def test_timeout_is_504(self):
        status, body, _ = self.run_handler(ReadTimeoutError(endpoint_url="https://runtime.sagemaker"))
        self.assertEqual(status, 504)
        self.assertEqual(body["error"]["type"], "MODEL_TIMEOUT")

    def test_bad_model_response_is_502(self):
        for bad in (model_result(classes_version="v2"),
                    model_result(top_k=[]),
                    model_result(threshold=0.6)):
            with self.subTest(bad=bad):
                status, body, _ = self.run_handler(bad)
                self.assertEqual(status, 502)
                self.assertEqual(body["error"]["type"], "MODEL_ERROR")

    def test_unknown_food_is_not_success(self):
        top = [{"food_id": "donkatsu", "confidence": 0.9},
               {"food_id": "mandu", "confidence": 0.05},
               {"food_id": "kimbap", "confidence": 0.01}]
        status, body, _ = self.run_handler(model_result(food_id="donkatsu", top_k=top))
        self.assertEqual(status, 502)
        self.assertEqual(body["error"]["type"], "NUTRITION_NOT_FOUND")

    def test_no_endpoint_keeps_image_validated(self):
        status, body, sm = self.run_handler(model_result(), endpoint="")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "image_validated")
        self.assertEqual(sm.calls, [])

    def test_other_users_image_is_forbidden_before_model(self):
        status, body, sm = self.run_handler(
            model_result(), ev=event(key="uploads/someone-else/abc.jpg"))
        self.assertEqual(status, 403)
        self.assertEqual(sm.calls, [])


class ServingTest(unittest.TestCase):

    def test_unit_mismatch_or_bad_value_gives_none(self):
        base = {"basis": "100g", "kcal": Decimal("100"), "carbs_g": Decimal("1"),
                "protein_g": Decimal("1"), "fat_g": Decimal("1")}
        for raw in ("200ml", "", None, "abc", "0g"):
            with self.subTest(raw=raw):
                self.assertIsNone(nutrition.per_serving({**base, "serving_raw": raw}))

    def test_decimal_amount(self):
        item = {"basis": "100ml", "serving_raw": "136.40ml", "kcal": Decimal("148"),
                "carbs_g": Decimal("13.71"), "protein_g": Decimal("15.4"), "fat_g": Decimal("3.7")}
        s = nutrition.per_serving(item)
        self.assertEqual(s["label"], "1인분 136.4ml")
        self.assertEqual(s["kcal"], 202.0)


    def test_sugars_and_sodium_scaled_when_present(self):
        item = {"basis": "100g", "serving_raw": "450g", "kcal": Decimal("142"), "carbs_g": Decimal("18.84"),
                "protein_g": Decimal("6.86"), "fat_g": Decimal("4.32"),
                "sugars_g": Decimal("2.15"), "sodium_mg": Decimal("301")}
        s = nutrition.per_serving(item)
        self.assertEqual(s["sugars_g"], 9.7)
        self.assertEqual(s["sodium_mg"], 1355.0)
        del item["sugars_g"], item["sodium_mg"]
        s = nutrition.per_serving(item)
        self.assertNotIn("sugars_g", s)
        self.assertNotIn("sodium_mg", s)


class RecordAndLogTest(HandlerTestBase):
    """Analyze saves model results to the records table and logs every request."""

    def test_accepted_is_saved_with_nutrition(self):
        table = FakeRecordsTable()
        status, body, _ = self.run_handler(model_result(), records=table)
        self.assertEqual(status, 200)
        self.assertTrue(body["record_saved"])
        item = table.items[0]
        self.assertEqual(body["record_id"], item["record_id"])
        self.assertEqual(item["user_id"], USER)
        self.assertEqual(item["s3_key"], KEY)
        self.assertEqual(item["request_id"], body["request_id"])
        self.assertEqual(item["status"], "success")
        self.assertEqual(item["food_id"], "bibimbap")
        self.assertEqual(item["nutrition"]["kcal"], Decimal("142.0"))
        self.assertEqual(item["nutrition"]["serving"]["kcal"], Decimal("639.0"))
        self.assertEqual(item["nutrition"]["serving"]["label"], "1인분 450g")
        self.assertIsInstance(item["confidence"], Decimal)
        self.assertEqual(item["model_version"], "mnv3l-c1-20261204-d7b82b40")
        self.assertRegex(item["record_id"], r"^\d{13}-[0-9a-f]{8}$")

    def test_sugars_and_sodium_are_returned_and_saved(self):
        food_table = FakeFoodTable()
        food_table.items["bibimbap"].update({"sugars_g": Decimal("2.15"), "sodium_mg": Decimal("301")})
        table = FakeRecordsTable()
        status, body, _ = self.run_handler(model_result(), records=table, food_table=food_table)
        self.assertEqual(status, 200)
        self.assertEqual(body["nutrition"]["sodium_mg"], 301.0)
        self.assertEqual(body["nutrition"]["serving"]["sodium_mg"], 1355.0)
        saved = table.items[0]["nutrition"]
        self.assertEqual(saved["sugars_g"], Decimal("2.15"))
        self.assertEqual(saved["serving"]["sugars_g"], Decimal("9.7"))

    def test_rejection_is_saved_without_nutrition(self):
        table = FakeRecordsTable()
        status, body, _ = self.run_handler(model_result(
            status="rejected", food_id=None, reject_reason="not_food", confidence=0.98,
            top_k=[{"food_id": "not_food", "confidence": 0.98},
                   {"food_id": "mandu", "confidence": 0.01},
                   {"food_id": "kimbap", "confidence": 0.005}]), records=table)
        self.assertEqual(status, 422)
        self.assertTrue(body["record_saved"])
        item = table.items[0]
        self.assertEqual(item["status"], "not_food")
        self.assertNotIn("nutrition", item)
        self.assertNotIn("food_id", item)

    def test_save_failure_still_returns_result(self):
        status, body, _ = self.run_handler(model_result(), records=FakeRecordsTable(fail=True))
        self.assertEqual(status, 200)
        self.assertEqual(body["nutrition"]["name_ko"], "비빔밥")
        self.assertFalse(body["record_saved"])
        self.assertIsNone(body["record_id"])

    def test_errors_are_not_saved(self):
        table = FakeRecordsTable()
        for answer in (ReadTimeoutError(endpoint_url="https://runtime.sagemaker"),
                       model_result(classes_version="v2")):
            self.run_handler(answer, records=table)
        self.run_handler(model_result(), ev=event(key="uploads/someone-else/abc.jpg"), records=table)
        self.run_handler(model_result(), endpoint="", records=table)
        self.assertEqual(table.items, [])

    def test_every_response_has_request_id_and_latency(self):
        for kwargs in ({"answer": model_result()},
                       {"answer": model_result(), "ev": event(key="uploads/x/abc.jpg")},
                       {"answer": model_result(), "ev": {"requestContext": {}}}):
            with self.subTest(kwargs=kwargs):
                _, body, _ = self.run_handler(**kwargs)
                self.assertRegex(body["request_id"], r"^[0-9a-f-]{36}$")
                self.assertGreaterEqual(body["latency_ms"], 0)

    def test_log_line_has_guide_fields_and_metrics(self):
        with mock.patch.object(handler, "s3", FakeS3(tiny_jpeg())), \
             mock.patch.object(handler, "sagemaker", FakeSageMaker(model_result())), \
             mock.patch.object(nutrition, "table", FakeFoodTable()), \
             mock.patch.object(records_store, "table", None), \
             mock.patch.dict(os.environ, {"SAGEMAKER_ENDPOINT_NAME": "ep"}), \
             mock.patch("builtins.print") as printed:
            handler.lambda_handler(event(key="uploads/other/abc.jpg"), None)
        line = json.loads(printed.call_args[0][0])
        for field in ("request_id", "http_status", "outcome", "error_type", "latency_ms"):
            self.assertIn(field, line)
        self.assertEqual(line["http_status"], 403)
        self.assertEqual(line["error_type"], "FORBIDDEN")
        self.assertEqual(line["ErrorCount"], 1)
        self.assertEqual(line["_aws"]["CloudWatchMetrics"][0]["Namespace"], "NutriScan")


@unittest.skipUnless(MODEL_DIR, "set NUTRISCAN_MODEL_DIR to an extracted model package")
class RealModelEndToEndTest(HandlerTestBase):
    """One image through inference.py (the code SageMaker runs) and the handler."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(REPO / "ml" / "inference"))
        import inference
        cls.inference = inference
        cls.bundle = inference.model_fn(MODEL_DIR)
        if TEST_IMAGE:
            cls.image = Path(TEST_IMAGE).read_bytes()
        else:
            from PIL import Image
            buf = io.BytesIO()
            Image.new("RGB", (640, 480), (200, 120, 60)).save(buf, "JPEG")
            cls.image = buf.getvalue()

    def endpoint(self, kwargs):
        # Same call SageMaker makes: transform_fn with the request's CustomAttributes.
        ca = kwargs.get("CustomAttributes")

        class Ctx:
            status = None

            def get_request_header(self, idx, name):
                return ca if name == self.HEADER else None

            def set_response_status(self, code, phrase):
                self.status = code

        Ctx.HEADER = self.inference.CUSTOM_ATTRIBUTES_HEADER
        ctx = Ctx()
        body, _ = self.inference.transform_fn(
            self.bundle, kwargs["Body"], kwargs["ContentType"], kwargs["Accept"], ctx)
        if ctx.status:
            return handler.sagemaker.exceptions.ModelError(
                {"Error": {"Code": "ModelError"}, "OriginalStatusCode": ctx.status,
                 "OriginalMessage": body}, "InvokeEndpoint")
        return json.loads(body)

    def test_photo_to_response(self):
        status, body, _ = self.run_handler(self.endpoint)
        print("\n[real model] HTTP", status)
        print(json.dumps(body, ensure_ascii=False, indent=2))
        self.assertIn(status, (200, 422), body)
        if status == 200:
            self.assertEqual(body["status"], "success")
            self.assertEqual(body["nutrition"]["food_id"], body["food_id"])
            self.assertEqual(body["model_version"], self.bundle["model_version"])
        else:
            self.assertIn(body["error"]["type"], ("NOT_FOOD", "LOW_CONFIDENCE"))


if __name__ == "__main__":
    unittest.main()
