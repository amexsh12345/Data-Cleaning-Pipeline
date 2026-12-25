"""Optional public-model adapters. Local-only loading is the safe offline default."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import math
from pathlib import Path
import sqlite3


class PerplexityScorer:
    """Sliding windows score each predictable token once, with token-weighted NLL."""

    def __init__(
        self,
        model_name=None,
        *,
        model=None,
        tokenizer=None,
        device="cpu",
        window=256,
        stride=128,
        batch_size=8,
        local_files_only=True,
        revision="main",
    ):
        import torch

        if model is None:
            from transformers import AutoModelForCausalLM, AutoTokenizer

            tokenizer = AutoTokenizer.from_pretrained(
                model_name, local_files_only=local_files_only, revision=revision
            )
            model = AutoModelForCausalLM.from_pretrained(
                model_name, local_files_only=local_files_only, revision=revision
            )
        if device.startswith("cuda") and not torch.cuda.is_available():
            raise ValueError("CUDA requested but unavailable")
        self.model, self.tokenizer, self.device = model.to(device).eval(), tokenizer, device
        context = getattr(
            model.config, "max_position_embeddings", getattr(model.config, "n_positions", window)
        )
        self.window = min(window, context)
        if not 1 <= stride < self.window:
            raise ValueError("stride must be smaller than model window")
        self.stride, self.batch_size = stride, batch_size

    def score(self, texts: list[str]) -> list[dict]:
        import torch
        import torch.nn.functional as F

        tasks, totals = [], [[0.0, 0] for _ in texts]
        for index, text in enumerate(texts):
            ids = self.tokenizer(text, add_special_tokens=False)["input_ids"]
            previous_end = 1
            for begin in range(0, max(len(ids) - 1, 0), self.stride):
                end = min(begin + self.window, len(ids))
                labels = list(ids[begin:end])
                context_length = max(previous_end - begin, 1)
                labels[:context_length] = [-100] * min(context_length, len(labels))
                tasks.append((index, ids[begin:end], labels))
                previous_end = end
                if end == len(ids):
                    break
        pad = self.tokenizer.pad_token_id
        if pad is None:
            pad = self.tokenizer.eos_token_id or 0
        for start in range(0, len(tasks), self.batch_size):
            group = tasks[start : start + self.batch_size]
            width = max(len(t[1]) for t in group)
            ids = torch.tensor(
                [tokens + [pad] * (width - len(tokens)) for _, tokens, _ in group], device=self.device
            )
            attention = torch.tensor(
                [[1] * len(tokens) + [0] * (width - len(tokens)) for _, tokens, _ in group],
                device=self.device,
            )
            labels = torch.tensor(
                [labels + [-100] * (width - len(labels)) for _, _, labels in group], device=self.device
            )
            with torch.inference_mode():
                logits = self.model(input_ids=ids, attention_mask=attention).logits
                losses = F.cross_entropy(
                    logits[:, :-1].float().reshape(-1, logits.shape[-1]),
                    labels[:, 1:].reshape(-1),
                    reduction="none",
                    ignore_index=-100,
                )
                losses = losses.reshape(len(group), -1)
                valid = (labels[:, 1:] != -100) & attention[:, 1:].bool() & attention[:, :-1].bool()
                for row, (index, _, _) in enumerate(group):
                    totals[index][0] += float((losses[row] * valid[row]).sum().item())
                    totals[index][1] += int(valid[row].sum().item())
        result = []
        for nll, count in totals:
            mean = nll / count if count else None
            ppl = math.exp(mean) if mean is not None and mean < 700 else None
            result.append(
                {
                    "ppl": ppl,
                    "negative_log_likelihood": nll,
                    "scored_tokens": count,
                    "reason": "ok" if ppl is not None else "insufficient_tokens_or_overflow",
                }
            )
        return result


class CLIPScorer:
    """Public CLIP normalized features, content-keyed SQLite feature cache, bounded RAM."""

    def __init__(
        self,
        model_name,
        device="cpu",
        local_files_only=True,
        revision="main",
        cache=None,
        model=None,
        processor=None,
    ):
        if model is None:
            from transformers import AutoProcessor, CLIPModel

            model = CLIPModel.from_pretrained(
                model_name, local_files_only=local_files_only, revision=revision
            )
            processor = AutoProcessor.from_pretrained(
                model_name, local_files_only=local_files_only, revision=revision
            )
        self.model, self.processor, self.device = model.to(device).eval(), processor, device
        self.namespace = f"{model_name}@{revision}"
        self.memory = OrderedDict()
        self.cache = sqlite3.connect(cache) if cache else None
        if self.cache:
            self.cache.execute("CREATE TABLE IF NOT EXISTS features (key TEXT PRIMARY KEY, vector BLOB)")

    def _key(self, kind, value):
        return hashlib.sha256((self.namespace + kind).encode() + value).hexdigest()

    def _get(self, key):
        import numpy as np

        if key in self.memory:
            self.memory.move_to_end(key)
            return self.memory[key]
        row = (
            self.cache.execute("SELECT vector FROM features WHERE key=?", (key,)).fetchone()
            if self.cache
            else None
        )
        return np.frombuffer(row[0], dtype=np.float32).copy() if row else None

    def _put(self, key, value):
        self.memory[key] = value
        if len(self.memory) > 1024:
            self.memory.popitem(last=False)
        if self.cache:
            with self.cache:
                self.cache.execute("INSERT OR REPLACE INTO features VALUES (?,?)", (key, value.tobytes()))

    @staticmethod
    def _tensor(output):
        import torch

        return output if isinstance(output, torch.Tensor) else output.pooler_output

    def score(self, images: list[str | Path], texts: list[str], batch_size=8) -> list[float]:
        import numpy as np
        import torch
        import torch.nn.functional as F
        from PIL import Image, ImageOps

        if len(images) != len(texts):
            raise ValueError("image and text batch lengths differ")
        image_keys = [self._key("image", Path(p).read_bytes()) for p in images]
        text_keys = [self._key("text", text.encode()) for text in texts]
        for kind, keys in (("image", image_keys), ("text", text_keys)):
            missing = list(dict.fromkeys(i for i, key in enumerate(keys) if self._get(key) is None))
            for start in range(0, len(missing), batch_size):
                indices = missing[start : start + batch_size]
                if kind == "image":
                    values = []
                    for index in indices:
                        with Image.open(images[index]) as image:
                            values.append(ImageOps.exif_transpose(image).convert("RGB"))
                    inputs = self.processor(images=values, return_tensors="pt")
                    with torch.inference_mode():
                        vectors = self._tensor(self.model.get_image_features(**inputs.to(self.device)))
                else:
                    inputs = self.processor(
                        text=[texts[i] for i in indices], padding=True, truncation=True, return_tensors="pt"
                    )
                    with torch.inference_mode():
                        vectors = self._tensor(self.model.get_text_features(**inputs.to(self.device)))
                vectors = F.normalize(vectors.float(), dim=-1).cpu().numpy().astype(np.float32)
                for index, vector in zip(indices, vectors):
                    self._put(keys[index], vector)
        return [float(np.dot(self._get(ik), self._get(tk))) for ik, tk in zip(image_keys, text_keys)]

    def close(self):
        if self.cache:
            self.cache.close()


class ClassifierScorer:
    def __init__(self, model_name, label="LABEL_1", device="cpu", local_files_only=True, revision="main"):
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(
            model_name, local_files_only=local_files_only, revision=revision
        )
        self.model = (
            AutoModelForSequenceClassification.from_pretrained(
                model_name, local_files_only=local_files_only, revision=revision
            )
            .to(device)
            .eval()
        )
        if label not in self.model.config.label2id:
            raise ValueError("classifier label not found in model")
        self.index, self.device = self.model.config.label2id[label], device

    def score(self, texts):
        import torch

        inputs = self.tokenizer(texts, return_tensors="pt", truncation=True, padding=True).to(self.device)
        with torch.inference_mode():
            return self.model(**inputs).logits.softmax(-1)[:, self.index].cpu().tolist()


class ModelQuality:
    def __init__(self, config):
        self.config = config
        q = config["quality"]
        common = {k: q[k] for k in ("device", "local_files_only")}
        common["revision"] = q["model_revision"]
        self.ppl = (
            PerplexityScorer(q["ppl_model"], window=q["ppl_window"], stride=q["ppl_stride"], **common)
            if q["ppl_model"]
            else None
        )
        self.clip = (
            CLIPScorer(q["clip_model"], cache=Path(config["output"]) / "clip_features.sqlite", **common)
            if q["clip_model"]
            else None
        )
        self.classifier = (
            ClassifierScorer(q["classifier_model"], q["classifier_label"], **common)
            if q["classifier_model"]
            else None
        )

    def apply(self, results):
        q = self.config["quality"]
        kept = [r for r in results if r["status"] == "kept"]
        if not kept:
            return
        if self.ppl:
            for result, score in zip(kept, self.ppl.score([r["text"] for r in kept])):
                result["metrics"].update(score)
                if q["max_ppl"] is not None and (score["ppl"] is None or score["ppl"] > q["max_ppl"]):
                    result.update(status="filtered", reasons=["ppl_threshold"])
        if self.classifier:
            for result, score in zip(kept, self.classifier.score([r["text"] for r in kept])):
                result["metrics"]["classifier_score"] = score
                if q["min_classifier"] is not None and score < q["min_classifier"]:
                    result.update(status="filtered", reasons=result["reasons"] + ["classifier_threshold"])
        if self.clip:
            pairs, paths = [], []
            root = Path(self.config["multimodal"]["root"]).resolve()
            from .multimodal import inspect_image, resource_path

            for result in kept:
                try:
                    path = resource_path(root, result["record"]["image"])
                    inspect_image(path)
                    pairs.append(result)
                    paths.append(path)
                except (OSError, ValueError):
                    result.update(
                        status="quarantined", reasons=result["reasons"] + ["invalid_image_resource"]
                    )
            for result, score in zip(pairs, self.clip.score(paths, [r["text"] for r in pairs])):
                result["metrics"]["clip_similarity"] = score
                if q["min_clip"] is not None and score < q["min_clip"]:
                    result.update(status="quarantined", reasons=result["reasons"] + ["clip_threshold"])
