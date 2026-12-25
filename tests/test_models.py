"""Numerical tests use controlled logits; public-weight tests are explicit opt-in."""

import math
import os
from types import SimpleNamespace

import pytest

from data_pipeline.models import CLIPScorer, PerplexityScorer


class Tokenizer:
    pad_token_id = 0
    eos_token_id = 0

    def __call__(self, text, **kwargs):
        return {"input_ids": [int(x) for x in text.split()]}


def test_ppl_batch_padding_and_sliding_window_count_exact_targets():
    torch = pytest.importorskip("torch")

    class Model:
        config = SimpleNamespace(max_position_embeddings=8)

        def to(self, device):
            return self

        def eval(self):
            return self

        def __call__(self, input_ids, attention_mask):
            logits = torch.zeros((*input_ids.shape, 4), device=input_ids.device)
            # Nonuniform logits ensure loss actually depends on targets, not just sequence length.
            logits[:, :, 1] = 2
            return SimpleNamespace(logits=logits)

    scorer = PerplexityScorer(model=Model(), tokenizer=Tokenizer(), window=8, stride=3, batch_size=3)
    texts = ["1 2 1 3 1 2 3 1 1 2 3 0 1 1 2 3 1", "1 2", "", "1", "0 0 0 1"]
    scores = scorer.score(texts)
    for text, result in zip(texts, scores):
        ids = [int(x) for x in text.split()]
        assert result["scored_tokens"] == max(len(ids) - 1, 0)
        if len(ids) >= 2:
            expected_nll = sum(math.log(math.exp(2) + 3) - (2 if target == 1 else 0) for target in ids[1:])
            assert result["negative_log_likelihood"] == pytest.approx(expected_nll, rel=1e-6)
            assert result["ppl"] == pytest.approx(math.exp(expected_nll / (len(ids) - 1)), rel=1e-6)
            assert result["ppl"] == pytest.approx(scorer.score([text])[0]["ppl"], rel=1e-6)
        else:
            assert result["ppl"] is None


def test_clip_feature_normalization_batch_and_disk_cache(tmp_path):
    torch = pytest.importorskip("torch")
    Image = pytest.importorskip("PIL.Image")

    class Batch(dict):
        def to(self, device):
            return self

    class Processor:
        def __call__(self, images=None, text=None, **kwargs):
            if images is not None:
                return Batch(pixel_values=torch.tensor([[2.0, 0.0] for _ in images]))
            return Batch(input_ids=torch.tensor([[5.0, 0.0] for _ in text]))

    class Model:
        calls = 0

        def to(self, device):
            return self

        def eval(self):
            return self

        def get_image_features(self, pixel_values):
            self.calls += 1
            return pixel_values

        def get_text_features(self, input_ids):
            self.calls += 1
            return SimpleNamespace(pooler_output=input_ids)

    image = tmp_path / "image.png"
    Image.new("RGB", (16, 16)).save(image)
    model = Model()
    scorer = CLIPScorer("injected", cache=tmp_path / "cache.sqlite", model=model, processor=Processor())
    assert scorer.score([image], ["caption"]) == [1.0]
    calls = model.calls
    assert scorer.score([image], ["caption"]) == [1.0]
    assert calls == model.calls
    scorer.close()
    second = CLIPScorer("injected", cache=tmp_path / "cache.sqlite", model=model, processor=Processor())
    assert second.score([image], ["caption"]) == [1.0]
    assert calls == model.calls
    second.close()


@pytest.mark.real_model
def test_downloaded_public_gpt2_batch_matches_individual():
    model = os.environ.get("PIPELINE_TEST_GPT2")
    if not model:
        pytest.skip("set PIPELINE_TEST_GPT2 to an explicitly downloaded public GPT2 model directory")
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    scorer = PerplexityScorer(model, window=32, stride=16, batch_size=3)
    texts = ["A small public model is used to test the scoring adapter.", "Short example.", "long text " * 50]
    scores = scorer.score(texts)
    for text, score in zip(texts, scores):
        tokens = scorer.tokenizer(text, add_special_tokens=False)["input_ids"]
        assert score["scored_tokens"] == len(tokens) - 1
        assert math.isfinite(score["ppl"]) and score["ppl"] > 0
        assert score["ppl"] == pytest.approx(scorer.score([text])[0]["ppl"], rel=1e-5)


@pytest.mark.real_model
def test_downloaded_public_clip_pair_and_feature_cache(tmp_path):
    model = os.environ.get("PIPELINE_TEST_CLIP")
    if not model:
        pytest.skip("set PIPELINE_TEST_CLIP to an explicitly downloaded public CLIP directory")
    Image = pytest.importorskip("PIL.Image")
    image = tmp_path / "image.png"
    Image.new("RGB", (64, 64), "blue").save(image)
    scorer = CLIPScorer(model, cache=tmp_path / "features.sqlite")
    scores = scorer.score([image, image], ["a blue square", "a short caption"])
    assert len(scores) == 2 and all(-1.00001 <= value <= 1.00001 for value in scores)
    assert scorer.score([image], ["a blue square"])[0] == pytest.approx(scores[0], abs=1e-6)
    scorer.close()
