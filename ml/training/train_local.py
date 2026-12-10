"""train_baseline.ipynb와 같은 설정으로 로컬(CPU 또는 GPU)에서 학습한다.

Colab 없이 밤새 돌리기 위한 스크립트다. 모델·전처리·하이퍼파라미터·선택 기준(검증셋 Macro F1 최고)은
노트북과 같고, 결과 폴더도 같은 형식이라 ml/inference/package_model.py에 그대로 넣을 수 있다.

사용법:
    python ml/training/train_local.py --split data/manifests/split-v2.csv --run-name notfood-v2
    python ml/training/train_local.py ... --max-batches 5     # 속도만 재 보기

결과: ml/models/<run-name>-<YYYYMMDD-HHMMSS>/
    model.pt, summary.json, classes-v1.json, confusion-val.json, train.log
"""
import argparse
import csv
import hashlib
import json
import platform
import random
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torchvision
from PIL import Image, ImageOps
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "ml" / "data" / "raw"
CLASSES = ROOT / "data" / "classes-v1.json"
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]

CONFIG = {  # train_baseline.ipynb와 같은 값
    "model": "mobilenet_v3_large",
    "pretrained": True,
    "image_size": 224,
    "batch_size": 64,
    "head_epochs": 3,
    "head_lr": 1e-3,
    "finetune_epochs": 7,
    "finetune_lr": 1e-4,
    "weight_decay": 1e-4,
    "label_smoothing": 0.1,
    "class_weights": False,
    "seed": 42,
}


def keep_awake():
    """이 프로세스가 도는 동안 Windows가 절전 모드로 들어가지 않게 한다. 프로세스가 끝나면 자동으로 풀린다."""
    if sys.platform == "win32":
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


def load_rgb(path):
    # 추론 코드(docs/ai-inference-contract.md 6절)와 같은 순서
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode == "P" and "transparency" in img.info:
            img = img.convert("RGBA")
        return img.convert("RGB")


class SplitDataset(Dataset):
    def __init__(self, rows, class_ids, transform):
        index = {c: i for i, c in enumerate(class_ids)}
        self.items = [(RAW / r["file"], index[r["class"]]) for r in rows]
        self.targets = [t for _, t in self.items]
        self.transform = transform

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        path, target = self.items[i]
        return self.transform(load_rgb(path)), target


def build_model(num_classes, pretrained):
    weights = models.MobileNet_V3_Large_Weights.IMAGENET1K_V2 if pretrained else None
    model = models.mobilenet_v3_large(weights=weights)
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, num_classes)
    return model


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", type=Path, required=True)
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--max-batches", type=int, default=None, help="에포크마다 이 배치 수만 (속도 측정용)")
    ap.add_argument("--coco-train-limit", type=int, default=None,
                    help="학습셋의 COCO not_food를 이 장수만 쓴다 (검증·시험셋은 그대로)")
    ap.add_argument("--finetune-epochs", type=int, default=None)
    ap.add_argument("--label-smoothing", type=float, default=None)
    args = ap.parse_args()

    keep_awake()
    if args.finetune_epochs is not None:
        CONFIG["finetune_epochs"] = args.finetune_epochs
    if args.label_smoothing is not None:
        CONFIG["label_smoothing"] = args.label_smoothing
    CONFIG["coco_train_limit"] = args.coco_train_limit
    if args.threads:
        torch.set_num_threads(args.threads)
    random.seed(CONFIG["seed"]); np.random.seed(CONFIG["seed"]); torch.manual_seed(CONFIG["seed"])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    run_dir = ROOT / "ml" / "models" / f"{args.run_name}-{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    log_fp = open(run_dir / "train.log", "a", encoding="utf-8")
    def log(msg):
        line = f"[{datetime.now():%H:%M:%S}] {msg}"
        print(line, flush=True)
        log_fp.write(line + "\n"); log_fp.flush()

    spec = json.loads(CLASSES.read_text(encoding="utf-8"))
    class_ids = [c["food_id"] for c in sorted(spec["classes"], key=lambda c: c["index"])]
    split_path = args.split if args.split.is_absolute() else ROOT / args.split
    with open(split_path, encoding="utf-8") as fp:
        rows = list(csv.DictReader(fp))

    size = CONFIG["image_size"]
    train_tf = transforms.Compose([
        transforms.RandomResizedCrop(size, scale=(0.6, 1.0)),
        transforms.RandomHorizontalFlip(),
        transforms.ColorJitter(0.2, 0.2, 0.2),
        transforms.ToTensor(),
        transforms.Normalize(MEAN, STD),
    ])
    eval_tf = transforms.Compose([
        transforms.Resize(int(size * 256 / 224)),
        transforms.CenterCrop(size),
        transforms.ToTensor(),
        transforms.Normalize(MEAN, STD),
    ])
    train_rows = [r for r in rows if r["split"] == "train"]
    if args.coco_train_limit is not None:
        coco = sorted(r["file"] for r in train_rows if r["file"].startswith("not_food/coco_"))
        keep = set(random.Random(CONFIG["seed"]).sample(coco, min(args.coco_train_limit, len(coco))))
        train_rows = [r for r in train_rows if not r["file"].startswith("not_food/coco_") or r["file"] in keep]
        (run_dir / "coco-train-kept.txt").write_text("".join(f + "\n" for f in sorted(keep)), encoding="utf-8")
    train_ds = SplitDataset(train_rows, class_ids, train_tf)
    val_ds = SplitDataset([r for r in rows if r["split"] == "val"], class_ids, eval_tf)
    nf_train = sum(1 for r in train_rows if r["class"] == "not_food")
    log(f"split {split_path.name}: train {len(train_ds)} (not_food {nf_train}), val {len(val_ds)} · device {device} · "
        f"threads {torch.get_num_threads()} · config {CONFIG}")

    g = torch.Generator(); g.manual_seed(CONFIG["seed"])
    kw = dict(batch_size=CONFIG["batch_size"], num_workers=args.workers, persistent_workers=args.workers > 0)
    train_dl = DataLoader(train_ds, shuffle=True, drop_last=True, generator=g, **kw)
    val_dl = DataLoader(val_ds, shuffle=False, **kw)

    model = build_model(len(class_ids), CONFIG["pretrained"]).to(device)
    criterion = nn.CrossEntropyLoss(label_smoothing=CONFIG["label_smoothing"])

    def run_epoch(loader, optimizer=None):
        training = optimizer is not None
        model.train(training)
        total, preds, labels = 0.0, [], []
        with torch.set_grad_enabled(training):
            for b, (x, y) in enumerate(loader):
                if args.max_batches and b >= args.max_batches:
                    break
                x, y = x.to(device), y.to(device)
                logits = model(x)
                loss = criterion(logits, y)
                if training:
                    optimizer.zero_grad(set_to_none=True)
                    loss.backward()
                    optimizer.step()
                total += loss.item() * len(y)
                preds.append(logits.argmax(1).cpu()); labels.append(y.cpu())
        preds, labels = torch.cat(preds).numpy(), torch.cat(labels).numpy()
        return {"loss": total / len(labels), "acc": accuracy_score(labels, preds),
                "macro_f1": f1_score(labels, preds, average="macro"), "preds": preds, "labels": labels}

    history, best = [], {"macro_f1": -1.0}

    def train_stage(stage, epochs, lr, trainable):
        for p in model.parameters():
            p.requires_grad = False
        for p in trainable:
            p.requires_grad = True
        optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],
                                      lr=lr, weight_decay=CONFIG["weight_decay"])
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(epochs, 1))
        for epoch in range(1, epochs + 1):
            start = time.time()
            tr = run_epoch(train_dl, optimizer)
            va = run_epoch(val_dl)
            scheduler.step()
            row = {"stage": stage, "epoch": epoch, "train_loss": tr["loss"], "train_acc": tr["acc"],
                   "val_loss": va["loss"], "val_acc": va["acc"], "val_macro_f1": va["macro_f1"],
                   "seconds": round(time.time() - start, 1)}
            history.append(row)
            mark = ""
            if va["macro_f1"] > best["macro_f1"]:
                best.update(macro_f1=va["macro_f1"], acc=va["acc"], stage=stage, epoch=epoch,
                            preds=va["preds"], labels=va["labels"],
                            state={k: v.detach().cpu().clone() for k, v in model.state_dict().items()})
                mark = "  <- best"
            log(f"[{stage} {epoch}/{epochs}] train loss {tr['loss']:.3f} acc {tr['acc']:.3f} | "
                f"val loss {va['loss']:.3f} acc {va['acc']:.3f} F1 {va['macro_f1']:.3f} | {row['seconds']}s{mark}")

    train_stage("head", CONFIG["head_epochs"], CONFIG["head_lr"], model.classifier.parameters())
    train_stage("finetune", CONFIG["finetune_epochs"], CONFIG["finetune_lr"], model.parameters())
    log(f"best: {best['stage']} epoch {best['epoch']} · val acc {best['acc']:.4f} · macro F1 {best['macro_f1']:.4f}")

    weights_path = run_dir / "model.pt"
    torch.save(best["state"], weights_path)
    sha = sha256_of(weights_path)
    per_class = f1_score(best["labels"], best["preds"], average=None, labels=list(range(len(class_ids))))
    cm = confusion_matrix(best["labels"], best["preds"], labels=list(range(len(class_ids))))
    (run_dir / "confusion-val.json").write_text(
        json.dumps({"classes": class_ids, "matrix": cm.tolist()}, indent=1), encoding="utf-8")
    shutil.copy2(CLASSES, run_dir / "classes-v1.json")
    summary = {
        "run_name": args.run_name,
        "model": CONFIG["model"],
        "weights_file": "model.pt",
        "weights_sha256": sha,
        "classes_version": spec["version"],
        "num_classes": len(class_ids),
        "split_file": split_path.name,
        "preprocess": {"resize": int(size * 256 / 224), "center_crop": size, "mean": MEAN, "std": STD, "color": "RGB"},
        "best": {"stage": best["stage"], "epoch": best["epoch"], "val_acc": best["acc"], "val_macro_f1": best["macro_f1"]},
        "per_class_val_f1": {c: float(f) for c, f in zip(class_ids, per_class)},
        "config": {**CONFIG, "run_name": args.run_name, "num_workers": args.workers},
        "environment": {"python": platform.python_version(), "torch": torch.__version__,
                        "torchvision": torchvision.__version__, "device": str(device),
                        "threads": torch.get_num_threads(), "max_batches": args.max_batches},
        "history": history,
        "note": "test split not evaluated",
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"saved {run_dir} · model.pt sha256 {sha}")


if __name__ == "__main__":
    main()
