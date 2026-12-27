"""Explicit small download for optional adapter tests; never called during ordinary tests."""

import argparse
import json
from pathlib import Path

MODELS = {
    "hf-internal-testing/tiny-random-GPT2LMHeadModel": "af80da83ccf23171bfb7624542c8555a20e5951d",
    "hf-internal-testing/tiny-random-CLIPModel": "703b075aa101387f504f075dca2e0c78c99ee420",
}


def main():
    from huggingface_hub import HfApi, snapshot_download

    parser = argparse.ArgumentParser()
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--max-total-bytes", type=int, default=10_000_000)
    args = parser.parse_args()
    evidence, total = {}, 0
    for name, revision in MODELS.items():
        info = HfApi().model_info(name, revision=revision, files_metadata=True)
        files = [
            f
            for f in info.siblings
            if "/" not in f.rfilename and f.rfilename.endswith((".json", ".txt", ".bin", ".safetensors"))
        ]
        if any(f.size is None for f in files):
            raise ValueError("model download size is unknown")
        size = sum(f.size for f in files)
        total += size
        if total > args.max_total_bytes:
            raise ValueError("smoke-model byte budget exceeded")
        destination = args.destination / name.split("/")[-1]
        snapshot_download(
            name, revision=revision, allow_patterns=[f.rfilename for f in files], local_dir=destination
        )
        evidence[name] = {"revision": revision, "bytes": size, "purpose": "random-weight adapter smoke test"}
    args.destination.mkdir(parents=True, exist_ok=True)
    (args.destination / "download_manifest.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
