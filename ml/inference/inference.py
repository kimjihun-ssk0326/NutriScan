"""NutriScan food classifier: SageMaker PyTorch inference handler.

Contract: docs/ai-inference-contract.md

SageMaker entry points
    model_fn(model_dir)                                          -> loaded model bundle
    transform_fn(model, body, content_type, accept[, context])   -> (json body, "application/json")

transform_fn is used instead of input_fn/predict_fn/output_fn so that an
unreadable image can be answered with a JSON error body and its own HTTP
status, without the toolkit appending a stack trace to the response.

Local check (same code path, no SageMaker):
    python ml/inference/inference.py <model_dir> <image> [--threshold 0.60]
"""

import hashlib
import io
import json
import re
import time
import warnings
from pathlib import Path

import torch
import torch.nn as nn
from PIL import Image, ImageOps
from torchvision import models, transforms

MAX_BODY_BYTES = 2 * 1024 * 1024        # 2 MiB, same limit as the presigned upload
MAX_PIXELS = 40_000_000                 # decompression-bomb guard
SUPPORTED_TYPES = {"image/jpeg": "JPEG", "image/png": "PNG"}
THRESHOLD_MIN, THRESHOLD_MAX = 0.30, 0.95
THRESHOLD_PATTERN = re.compile(r"^\d(\.\d{1,2})?$")
TOP_K = 3
CUSTOM_ATTRIBUTES_HEADER = "X-Amzn-SageMaker-Custom-Attributes"

# Never let Pillow fall back to its own bomb limit or accept truncated files.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
# Pillow warns between 1x and 2x that limit; decode_image() rejects those itself.
warnings.filterwarnings("ignore", category=Image.DecompressionBombWarning)
torch.set_grad_enabled(False)


class InferenceError(Exception):
    """An input the model cannot judge. Maps to the error table in the contract (section 4)."""

    def __init__(self, status, error_type, message):
        super().__init__(message)
        self.status = status
        self.error_type = error_type
        self.message = message

    def to_body(self):
        return json.dumps({"error": {"type": self.error_type, "message": self.message}})


# ---------------------------------------------------------------- loading


def build_model(num_classes):
    # Same head replacement as build_model() in ml/training/train_baseline.ipynb.
    model = models.mobilenet_v3_large(weights=None)
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, num_classes)
    return model


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def model_fn(model_dir):
    model_dir = Path(model_dir)
    card = json.loads((model_dir / "model-card.json").read_text(encoding="utf-8"))
    classes_spec = json.loads((model_dir / "classes-v1.json").read_text(encoding="utf-8"))

    class_ids = [c["food_id"] for c in sorted(classes_spec["classes"], key=lambda c: c["index"])]
    if sorted(c["index"] for c in classes_spec["classes"]) != list(range(len(class_ids))):
        raise RuntimeError("classes-v1.json indexes are not 0..N-1")
    if len(class_ids) != card["num_classes"] or classes_spec["version"] != card["classes_version"]:
        raise RuntimeError("model-card.json and classes-v1.json disagree")

    weights_path = model_dir / card["weights_file"]
    if sha256_of(weights_path) != card["weights_sha256"]:
        raise RuntimeError(f"{weights_path.name} SHA-256 does not match model-card.json")

    model = build_model(len(class_ids))
    model.load_state_dict(torch.load(weights_path, map_location="cpu", weights_only=True))
    model.eval()

    pre = card["preprocess"]
    transform = transforms.Compose([
        transforms.Resize(pre["resize"]),
        transforms.CenterCrop(pre["center_crop"]),
        transforms.ToTensor(),
        transforms.Normalize(pre["mean"], pre["std"]),
    ])
    return {
        "model": model,
        "transform": transform,
        "class_ids": class_ids,
        "reject_food_id": classes_spec["reject_food_id"],
        "default_threshold": card["default_threshold"],
        "model_version": card["model_version"],
        "classes_version": classes_spec["version"],
    }


# ---------------------------------------------------------------- request parsing


def parse_content_type(content_type):
    media_type = (content_type or "").split(";")[0].strip().lower()
    if media_type not in SUPPORTED_TYPES:
        raise InferenceError(415, "UNSUPPORTED_MEDIA_TYPE", f"content type must be image/jpeg or image/png, got {media_type or 'none'}")
    return media_type


def parse_threshold(custom_attributes, default):
    """Read `threshold=0.70` from CustomAttributes. Other keys are ignored."""
    if not custom_attributes:
        return default
    value = None
    for part in re.split(r"[;,]", custom_attributes):
        key, sep, raw = part.partition("=")
        if sep and key.strip().lower() == "threshold":
            value = raw.strip()
    if value is None:
        return default
    if not THRESHOLD_PATTERN.match(value):
        raise InferenceError(400, "INVALID_THRESHOLD", "threshold must be a number with at most 2 decimals")
    threshold = float(value)
    if not THRESHOLD_MIN <= threshold <= THRESHOLD_MAX:
        raise InferenceError(400, "INVALID_THRESHOLD", f"threshold must be between {THRESHOLD_MIN} and {THRESHOLD_MAX}")
    return threshold


def to_bytes(body):
    if isinstance(body, (bytes, bytearray)):
        return bytes(body)
    if hasattr(body, "read"):
        return body.read()
    raise InferenceError(400, "INVALID_IMAGE", "request body must be raw image bytes")


def decode_image(body, media_type):
    """Contract section 6, steps 1-3: decode, apply EXIF rotation, convert to RGB."""
    if not body:
        raise InferenceError(400, "INVALID_IMAGE", "empty body")
    if len(body) > MAX_BODY_BYTES:
        raise InferenceError(400, "IMAGE_TOO_LARGE", f"body is {len(body)} bytes, limit is {MAX_BODY_BYTES}")
    try:
        with Image.open(io.BytesIO(body), formats=[SUPPORTED_TYPES[media_type]]) as img:
            width, height = img.size  # header only; checked before decoding pixels
            if width * height > MAX_PIXELS:
                raise InferenceError(400, "IMAGE_TOO_LARGE", f"{width}x{height} exceeds {MAX_PIXELS} pixels")
            img.load()
            img = ImageOps.exif_transpose(img)
            if img.mode == "P" and "transparency" in img.info:
                img = img.convert("RGBA")
            return img.convert("RGB")
    except InferenceError:
        raise
    except Image.DecompressionBombError as exc:
        raise InferenceError(400, "IMAGE_TOO_LARGE", str(exc)) from exc
    except Exception as exc:  # Pillow raises several types for corrupt or truncated files
        raise InferenceError(400, "INVALID_IMAGE", "image could not be decoded") from exc


# ---------------------------------------------------------------- prediction


def decide(probs, class_ids, reject_food_id, threshold):
    """Contract section 3 rejection rules, in order. `probs` is a 1-D tensor of softmax output."""
    values, indexes = torch.topk(probs, k=min(TOP_K, len(class_ids)))
    top_k = [{"food_id": class_ids[i], "confidence": round(float(v), 4)} for v, i in zip(values.tolist(), indexes.tolist())]
    best_id, confidence = top_k[0]["food_id"], top_k[0]["confidence"]

    if best_id == reject_food_id:
        status, food_id, reason = "rejected", None, "not_food"
    elif float(values[0]) < threshold:
        status, food_id, reason = "rejected", None, "low_confidence"
    else:
        status, food_id, reason = "accepted", best_id, None
    return {
        "status": status,
        "food_id": food_id,
        "confidence": confidence,
        "reject_reason": reason,
        "top_k": top_k,
        "threshold": threshold,
    }


def predict(bundle, body, content_type, custom_attributes=None):
    """Full request -> response dict. Raises InferenceError for inputs it cannot judge."""
    media_type = parse_content_type(content_type)
    threshold = parse_threshold(custom_attributes, bundle["default_threshold"])
    body = to_bytes(body)

    start = time.perf_counter()
    image = decode_image(body, media_type)
    batch = bundle["transform"](image).unsqueeze(0)
    probs = torch.softmax(bundle["model"](batch), dim=1)[0]
    result = decide(probs, bundle["class_ids"], bundle["reject_food_id"], threshold)
    result["model_version"] = bundle["model_version"]
    result["classes_version"] = bundle["classes_version"]
    result["inference_ms"] = round((time.perf_counter() - start) * 1000, 1)
    return result


# ---------------------------------------------------------------- SageMaker glue


def _custom_attributes(context):
    if context is None:
        return None
    try:
        return context.get_request_header(0, CUSTOM_ATTRIBUTES_HEADER)
    except Exception:
        return None


def transform_fn(model, request_body, content_type, accept, context=None):
    try:
        body = json.dumps(predict(model, request_body, content_type, _custom_attributes(context)))
        return body, "application/json"
    except InferenceError as exc:
        error = exc
    except Exception as exc:
        error = InferenceError(500, "INFERENCE_FAILED", f"{type(exc).__name__}: {exc}")

    if context is not None and hasattr(context, "set_response_status"):
        context.set_response_status(code=error.status, phrase=error.error_type)
        return error.to_body(), "application/json"
    # Toolkit without request context: let it set the status from the exception.
    from sagemaker_inference import errors
    raise errors.GenericInferenceToolkitError(error.status, error.to_body(), error.error_type)


# ---------------------------------------------------------------- local CLI


def _main():
    import argparse
    import mimetypes

    parser = argparse.ArgumentParser(description="Run the NutriScan model on one image, as the endpoint would.")
    parser.add_argument("model_dir", help="folder with model.pt, model-card.json, classes-v1.json")
    parser.add_argument("image")
    parser.add_argument("--threshold", help="sent as CustomAttributes threshold=<value>")
    args = parser.parse_args()

    bundle = model_fn(args.model_dir)
    content_type = mimetypes.guess_type(args.image)[0] or "application/octet-stream"
    attributes = f"threshold={args.threshold}" if args.threshold else None
    try:
        result = predict(bundle, Path(args.image).read_bytes(), content_type, attributes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except InferenceError as exc:
        print(exc.status, exc.to_body())
        raise SystemExit(1)


if __name__ == "__main__":
    _main()
