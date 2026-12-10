"""Tests for ml/inference/inference.py against docs/ai-inference-contract.md.

    python -m unittest ml/inference/test_inference.py -v

End-to-end tests load an extracted model package. Point NUTRISCAN_MODEL_DIR at a
folder with model.pt, model-card.json and classes-v1.json; without it they are skipped.
"""

import io
import json
import os
import sys
import unittest
from pathlib import Path

import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inference as inf  # noqa: E402

CLASS_IDS = ["bibimbap", "bulgogi", "jeyuk_bokkeum", "not_food"]
MODEL_DIR = os.environ.get("NUTRISCAN_MODEL_DIR")


def image_bytes(fmt="JPEG", size=(320, 240), color=(200, 120, 40), **save_kw):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt, **save_kw)
    return buf.getvalue()


def probs(*values):
    return torch.tensor(values, dtype=torch.float)


class DecideTest(unittest.TestCase):
    def test_accepts_top1_above_threshold(self):
        r = inf.decide(probs(0.90, 0.05, 0.03, 0.02), CLASS_IDS, "not_food", 0.6)
        self.assertEqual((r["status"], r["food_id"], r["reject_reason"]), ("accepted", "bibimbap", None))
        self.assertEqual([t["food_id"] for t in r["top_k"]], ["bibimbap", "bulgogi", "jeyuk_bokkeum"])

    def test_not_food_wins_over_threshold(self):
        # Rule 1 is checked first: a confident not_food is "not_food", not "accepted".
        r = inf.decide(probs(0.01, 0.01, 0.01, 0.97), CLASS_IDS, "not_food", 0.6)
        self.assertEqual((r["status"], r["food_id"], r["reject_reason"]), ("rejected", None, "not_food"))
        self.assertEqual(r["confidence"], 0.97)

    def test_low_not_food_is_still_not_food(self):
        r = inf.decide(probs(0.30, 0.10, 0.20, 0.40), CLASS_IDS, "not_food", 0.6)
        self.assertEqual(r["reject_reason"], "not_food")

    def test_low_confidence(self):
        r = inf.decide(probs(0.05, 0.45, 0.42, 0.08), CLASS_IDS, "not_food", 0.6)
        self.assertEqual((r["status"], r["food_id"], r["reject_reason"]), ("rejected", None, "low_confidence"))
        self.assertEqual(r["top_k"][0]["food_id"], "bulgogi")

    def test_threshold_boundary_is_accepted(self):
        r = inf.decide(probs(0.60, 0.20, 0.15, 0.05), CLASS_IDS, "not_food", 0.6)
        self.assertEqual(r["status"], "accepted")

    def test_confidence_rounded_to_4_places(self):
        r = inf.decide(probs(0.912345, 0.05, 0.03, 0.007655), CLASS_IDS, "not_food", 0.6)
        self.assertEqual(r["confidence"], 0.9123)


class ThresholdTest(unittest.TestCase):
    def test_default_when_missing(self):
        self.assertEqual(inf.parse_threshold(None, 0.6), 0.6)
        self.assertEqual(inf.parse_threshold("trace=abc", 0.6), 0.6)

    def test_valid_values(self):
        self.assertEqual(inf.parse_threshold("threshold=0.70", 0.6), 0.70)
        self.assertEqual(inf.parse_threshold("trace=x; threshold=0.3", 0.6), 0.30)
        self.assertEqual(inf.parse_threshold("threshold=0.95", 0.6), 0.95)

    def test_invalid_values(self):
        for raw in ["threshold=0.29", "threshold=0.96", "threshold=1", "threshold=abc",
                    "threshold=0.705", "threshold=", "threshold=-0.5", "threshold=nan"]:
            with self.subTest(raw=raw), self.assertRaises(inf.InferenceError) as cm:
                inf.parse_threshold(raw, 0.6)
            self.assertEqual((cm.exception.status, cm.exception.error_type), (400, "INVALID_THRESHOLD"))


class DecodeTest(unittest.TestCase):
    def assert_error(self, status, error_type, fn, *args):
        with self.assertRaises(inf.InferenceError) as cm:
            fn(*args)
        self.assertEqual((cm.exception.status, cm.exception.error_type), (status, error_type))

    def test_content_types(self):
        self.assertEqual(inf.parse_content_type("image/jpeg"), "image/jpeg")
        self.assertEqual(inf.parse_content_type("Image/PNG; charset=binary"), "image/png")
        for bad in ["image/gif", "application/json", "", None]:
            with self.subTest(bad=bad):
                self.assert_error(415, "UNSUPPORTED_MEDIA_TYPE", inf.parse_content_type, bad)

    def test_empty_and_garbage(self):
        self.assert_error(400, "INVALID_IMAGE", inf.decode_image, b"", "image/jpeg")
        self.assert_error(400, "INVALID_IMAGE", inf.decode_image, b"not an image at all", "image/jpeg")

    def test_truncated_jpeg(self):
        data = image_bytes(size=(640, 480))
        self.assert_error(400, "INVALID_IMAGE", inf.decode_image, data[: len(data) // 2], "image/jpeg")

    def test_format_must_match_content_type(self):
        self.assert_error(400, "INVALID_IMAGE", inf.decode_image, image_bytes("PNG"), "image/jpeg")
        self.assert_error(400, "INVALID_IMAGE", inf.decode_image, image_bytes("GIF"), "image/png")

    def test_body_over_2mib(self):
        self.assert_error(400, "IMAGE_TOO_LARGE", inf.decode_image, b"\xff" * (inf.MAX_BODY_BYTES + 1), "image/jpeg")

    def test_too_many_pixels(self):
        # 8000x6000 = 48M pixels, compresses to a few hundred KB.
        data = image_bytes(size=(8000, 6000), quality=10)
        self.assertLess(len(data), inf.MAX_BODY_BYTES)
        self.assert_error(400, "IMAGE_TOO_LARGE", inf.decode_image, data, "image/jpeg")

    def test_exif_rotation_applied(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # orientation: rotate 90° clockwise
        img = inf.decode_image(image_bytes(size=(400, 200), exif=exif.tobytes()), "image/jpeg")
        self.assertEqual(img.size, (200, 400))

    def test_palette_png_with_transparency(self):
        buf = io.BytesIO()
        pal = Image.new("P", (64, 64), 0)
        pal.putpalette([255, 0, 0, 0, 255, 0] + [0] * 762)
        pal.save(buf, format="PNG", transparency=0)
        img = inf.decode_image(buf.getvalue(), "image/png")
        self.assertEqual(img.mode, "RGB")

    def test_rgba_and_grayscale_become_rgb(self):
        for mode in ["RGBA", "L"]:
            buf = io.BytesIO()
            Image.new(mode, (50, 50)).save(buf, format="PNG")
            self.assertEqual(inf.decode_image(buf.getvalue(), "image/png").mode, "RGB")


class FakeContext:
    def __init__(self, attributes=None):
        self.attributes = attributes
        self.status = None

    def get_request_header(self, idx, name):
        return self.attributes if name == inf.CUSTOM_ATTRIBUTES_HEADER else None

    def set_response_status(self, code, phrase):
        self.status = (code, phrase)


@unittest.skipUnless(MODEL_DIR, "set NUTRISCAN_MODEL_DIR to an extracted model package")
class EndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = inf.model_fn(MODEL_DIR)

    def test_response_fields(self):
        body, content_type = inf.transform_fn(self.bundle, image_bytes(), "image/jpeg", "application/json", FakeContext())
        r = json.loads(body)
        self.assertEqual(content_type, "application/json")
        self.assertEqual(set(r), {"status", "food_id", "confidence", "reject_reason", "top_k", "threshold",
                                  "model_version", "classes_version", "inference_ms"})
        self.assertEqual(len(r["top_k"]), 3)
        self.assertEqual(r["confidence"], r["top_k"][0]["confidence"])
        self.assertEqual(r["classes_version"], "v1")
        self.assertEqual(r["threshold"], self.bundle["default_threshold"])
        self.assertIn(r["status"], {"accepted", "rejected"})
        self.assertEqual(r["food_id"] is None, r["status"] == "rejected")

    def test_threshold_from_custom_attributes(self):
        body, _ = inf.transform_fn(self.bundle, image_bytes(), "image/jpeg", "application/json", FakeContext("threshold=0.95"))
        self.assertEqual(json.loads(body)["threshold"], 0.95)

    def test_error_sets_status_and_json_body(self):
        ctx = FakeContext()
        body, _ = inf.transform_fn(self.bundle, b"garbage", "image/jpeg", "application/json", ctx)
        self.assertEqual(ctx.status, (400, "INVALID_IMAGE"))
        self.assertEqual(json.loads(body)["error"]["type"], "INVALID_IMAGE")

        ctx = FakeContext("threshold=2")
        body, _ = inf.transform_fn(self.bundle, image_bytes(), "image/jpeg", "application/json", ctx)
        self.assertEqual(ctx.status, (400, "INVALID_THRESHOLD"))

        ctx = FakeContext()
        inf.transform_fn(self.bundle, image_bytes(), "image/webp", "application/json", ctx)
        self.assertEqual(ctx.status, (415, "UNSUPPORTED_MEDIA_TYPE"))

    def test_samples_match_expected(self):
        # samples/<name>.<ext> + samples/<name>.expected.json, written when the package was handed off.
        samples = Path(MODEL_DIR).parent / "samples"
        if not samples.is_dir():
            self.skipTest("no samples folder next to the model package")
        for expected_path in sorted(samples.glob("*.expected.json")):
            name = expected_path.name.removesuffix(".expected.json")
            image = next(p for p in samples.iterdir() if p.stem == name and p.suffix in {".jpg", ".png"})
            expected = json.loads(expected_path.read_text(encoding="utf-8"))
            ctype = "image/png" if image.suffix == ".png" else "image/jpeg"
            attrs = f"threshold={expected['threshold']}"
            r = inf.predict(self.bundle, image.read_bytes(), ctype, attrs)
            with self.subTest(sample=name):
                for key in ["status", "food_id", "reject_reason", "model_version"]:
                    self.assertEqual(r[key], expected[key])
                self.assertAlmostEqual(r["confidence"], expected["confidence"], delta=0.002)


if __name__ == "__main__":
    unittest.main()
