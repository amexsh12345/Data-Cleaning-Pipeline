import json
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parents[3] / "data" / "raw_data.jsonl"


def load_jsonl(path):
    records=[]
    parse_errors=[]

    with path.open("r",encoding="utf-8") as file:
        for line_number,raw_line in enumerate(file,start=1):
            line = raw_line.strip()

            if not line:
                continue

            try:
                record =json.loads(line)
            except json.JSONDecodeError as error:
                parse_errors.append(
                    {
                        "line_number":line_number,
                        "reason":str(error)
                    }
                )
                continue

            if not isinstance(record,dict):
                parse_errors.append(
                    {
                        "line_number":line_number,
                        "reason":"The JSON value is not an object."
                    }
                )
                continue
            records.append(record)
    return records,parse_errors

def validate_records(records):
    valid_records = []
    validation_errors = []

    for record_index, record in enumerate(records, start=1):
        record_id = record.get("id")
        text = record.get("text")

        if not isinstance(record_id, str) or not record_id.strip():
            validation_errors.append(
                {
                    "record_index": record_index,
                    "reason": "Missing or invalid id",
                }
            )
            continue

        if not isinstance(text, str):
            validation_errors.append(
                {
                    "record_index": record_index,
                    "reason": "Missing or non-string text",
                }
            )
            continue

        if not text.strip():
            validation_errors.append(
                {
                    "record_index": record_index,
                    "reason": "Empty text",
                }
            )
            continue

        valid_records.append(record)

    return valid_records, validation_errors
def  check_repeat_ids(records):
    seen_ids=set()
    seen_texts=set()
    duplicate_ids=set()
    duplicate_texts = set()
    cleaned_records=[]

    for record in records:
        record_id=record["id"]
        record_text = record["text"]
        is_duplicate_id=record_id in seen_ids
        is_duplicate_text = record_text in seen_texts
        if is_duplicate_id:
            duplicate_ids.add(record_id)
        if is_duplicate_text:
            duplicate_texts.add(record_text)
        if is_duplicate_id or is_duplicate_text:
            continue
        seen_ids.add(record_id)
        seen_texts.add(record_text)
        cleaned_records.append(record)
    return duplicate_ids,duplicate_texts,cleaned_records




def main():
    records,parse_errors=load_jsonl(DATA_PATH)
    print(f"Loaded records: {len(records)}")
    print(f"Parse errors: {len(parse_errors)}")
    records,errors=validate_records(records)
    duplicate_ids,duplicate_texts,records=check_repeat_ids(records)
    print(f"重复的是{duplicate_ids},{duplicate_texts}")


if __name__ == "__main__":
    main()
