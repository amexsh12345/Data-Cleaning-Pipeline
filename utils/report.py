from utils.statistics import build_profile, count_validation_reasons


def build_report(
    input_path,
    parsed_record_count,
    parse_errors,
    valid_records,
    validation_errors,
    deduped_records,
    duplicate_ids,
    duplicate_texts,
    deletion_counts,
    cleaned_records,
    rejected_records,
    dedup_by,
    match_mode,
):
    return {
        "input_path": str(input_path),
        "parsed_record_count": parsed_record_count,
        "parse_error_count": len(parse_errors),
        "validation_error_count": len(validation_errors),
        "valid_record_count": len(valid_records),
        "duplicate_record_count": (
                len(valid_records) - len(deduped_records)
        ),
        "duplicate_ids": sorted(duplicate_ids),
        "duplicate_texts": sorted(duplicate_texts),
        "final_record_count": len(cleaned_records),
        "profile": build_profile(cleaned_records),
        "parse_errors": parse_errors,
        "validation_errors": validation_errors,
        "validation_reason_counts": count_validation_reasons(validation_errors),
        "dedup_by":dedup_by,
        "duplicate_deletion_counts": deletion_counts,
        "match_mode": match_mode,
        "bad_word_record_count": len(rejected_records),
        "bad_word_rejections": rejected_records,
    }