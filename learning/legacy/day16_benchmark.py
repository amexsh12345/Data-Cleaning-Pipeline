import json
from pathlib import Path
import time
from utils.json_io import load_jsonl
def generate_data(path, count=100_000):
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as file:
        for index in range(count):
            record = {
                "id": str(index),
                "text": f"Sample {index}. " + "Training data example. " * 10,
            }
            file.write(json.dumps(record) + "\n")

def measure_batch_time(path):
    start=time.perf_counter()
    records,errors = load_jsonl(path)
    elapsed=time.perf_counter()-start
    assert len(records) == 100_000
    assert errors == []

    return elapsed

if __name__ == "__main__":
    data_path = Path("data/day16_benchmark.jsonl")
    elapsed = measure_batch_time(data_path)
    print(f"批量读取耗时：{elapsed:.6f} 秒")