import hashlib
import re
def  check_repeat_ids(records,dedup_by="id_or_text"):
    if dedup_by not in ("id","text","id_or_text"):
        raise ValueError("unsupported dedup_by")
    seen_ids=set()
    seen_texts_hashes=set()
    duplicate_ids=set()
    duplicate_texts = set()
    duplicate_texts_hashes = set()
    cleaned_records=[]
    deletion_counts = {
        "id_only": 0,
        "text_only": 0,
        "both": 0,
    }
    for record in records:

        record_id=record["id"]
        record_text = record["text"]
        record_text_hashes=hashlib.sha256(
            record_text.encode("utf-8")
        ).hexdigest()
        is_duplicate_id=record_id in seen_ids
        is_duplicate_text = record_text_hashes in seen_texts_hashes
        if is_duplicate_id:
            duplicate_ids.add(record_id)
        if is_duplicate_text:
            duplicate_texts.add(record_text)
            duplicate_texts_hashes.add(record_text_hashes)
        # if is_duplicate_id or is_duplicate_text:
        #     continue
        if dedup_by =="id":
            should_drop= is_duplicate_id
        elif dedup_by=="text":
            should_drop=is_duplicate_text
        else:
            should_drop=is_duplicate_text or is_duplicate_id
        if should_drop:
            if is_duplicate_id and is_duplicate_text:
                deletion_counts["both"] += 1
            elif is_duplicate_id:
                deletion_counts["id_only"] += 1
            else:
                deletion_counts["text_only"] += 1

            continue
        seen_ids.add(record_id)
        seen_texts_hashes.add(record_text_hashes)
        cleaned_records.append(record)
    return duplicate_ids,duplicate_texts,cleaned_records,deletion_counts

def match_bad_words(text, bad_words, match_mode="substring"):
    bad = []
    if match_mode not in ("substring", "word"):
        raise ValueError("unsupported match_mode")
    if match_mode == "substring":
        lowered_text = text.lower()
        for word in bad_words:
            if word.lower() in lowered_text:
                bad.append(word)
    elif match_mode == "word":
        for word in bad_words:
            pattern = r"\b" + re.escape(word) + r"\b"
            if re.search(pattern, text, flags=re.IGNORECASE):
                bad.append(word)
    return bad

def filter_bad_words(records, bad_words, match_mode="substring"):
    if match_mode not in ("substring", "word"):
        raise ValueError("unsupported match_mode")

    kept_records = []
    rejected_records = []

    for record in records:
        matched_words = match_bad_words(
            record["text"], bad_words, match_mode=match_mode
        )
        if matched_words:
            rejected_records.append(
                {"id": record["id"], "matched_words": matched_words}
            )
        else:
            kept_records.append(record)

    return kept_records, rejected_records
class DataCleaner:
    def __init__(self,min_length,max_length,strip_text,collapse_whitespace):
        if type(min_length) is not int:
            raise TypeError("min_length must be an integer")

        if type(max_length) is not int:
            raise TypeError("max_length must be an integer")

        if min_length < 0:
            raise ValueError("min_length cannot be negative")

        if max_length < min_length:
            raise ValueError(
                "max_length cannot be smaller than min_length"
            )

        if type(strip_text) is not bool:
            raise TypeError("strip_text must be a boolean")

        if type(collapse_whitespace) is not bool:
            raise TypeError(
                "collapse_whitespace must be a boolean"
            )
        self.min_length= min_length
        self.max_length = max_length
        self.strip_text=strip_text
        self.collapse_whitespace=collapse_whitespace

    def normalize_text(self,text):
        if self.strip_text:
            text=text.strip()
        if self.collapse_whitespace:
            text=" ".join(text.split())
        return text

    def normalize_record(self,record):
        if not isinstance(record,dict):
            return record
        record_copy=record.copy()
        if isinstance(record_copy.get("id"),str):
            record_copy["id"]=record_copy["id"].strip()
        if isinstance(record_copy.get("text"), str):
            record_copy["text"]=self.normalize_text(record_copy["text"])
        return record_copy
    def show_config(self):
        return {
            "min_length":self.min_length,
            "max_length": self.max_length
        }

    def validate_record(self, record):
        reasons = []

        if not isinstance(record, dict):
            return ["Record is not an object"]

        record_id = record.get("id")
        text = record.get("text")

        if not isinstance(record_id, str) or not record_id.strip():
            reasons.append("Missing or invalid id")

        if not isinstance(text, str):
            reasons.append("Missing or non-string text")
        elif not text.strip():
            reasons.append("Empty text")
        else:
            text_length = len(text)

            if text_length < self.min_length:
                reasons.append("Text is too short")

            if text_length > self.max_length:
                reasons.append("Text is too long")

        return reasons

    def validate_records(self, records):
        valid_records = []
        validation_errors = []

        for record_index, record in enumerate(records, start=1):
            normalized_record=self.normalize_record(record)
            reasons = self.validate_record(normalized_record)

            if reasons:
                validation_errors.append(
                    {
                        "record_index": record_index,
                        "reasons": reasons,
                    }
                )
            else:
                valid_records.append(normalized_record)

        return valid_records, validation_errors
