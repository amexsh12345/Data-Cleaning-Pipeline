from utils.cleaning import DataCleaner, check_repeat_ids, match_bad_words, filter_bad_words
import pytest
def test_normalize_text_strips_and_collapses_whitespace():
    cleaner=DataCleaner(
        min_length=1,
        max_length=1024,
        strip_text=True,
        collapse_whitespace=True
    )
    original_text=" asd\nas  d "
    actual=cleaner.normalize_text(original_text)
    expected = "asd as d"
    assert actual==expected

def test_normalize_text_preserves_whitespace_when_disabled():
    cleaner=DataCleaner(
        min_length=1,
        max_length=1024,
        strip_text=False,
        collapse_whitespace=False
    )
    original_text=" asd\nas  d "
    actual=cleaner.normalize_text(original_text)
    expected = original_text
    assert actual==expected

def test_validate_record_accepts_valid_record():
    cleaner=DataCleaner(
        min_length=1,
        max_length=1024,
        strip_text=False,
        collapse_whitespace=False
    )
    record = {"id":"1","text":"fff"}
    actual=cleaner.validate_record(record)
    expected=[]
    assert actual==expected

def test_validate_record_rejects_missing_text():
    cleaner = DataCleaner(
        min_length=1,
        max_length=1024,
        strip_text=False,
        collapse_whitespace=False
    )
    record = {"id": "1", "aeasd": "fff"}
    actual = cleaner.validate_record(record)
    expected = ['Missing or non-string text']
    assert actual == expected

def test_validate_record_accepts_text_at_min_length():
    cleaner = DataCleaner(
        min_length=3,
        max_length=5,
        strip_text=False,
        collapse_whitespace=False
    )
    record={"id": "1","text": "fff"}
    actual = cleaner.validate_record(record)
    expected = []
    assert actual == expected

def test_validate_record_rejects_text_below_min_length():
    cleaner = DataCleaner(
        min_length=3,
        max_length=5,
        strip_text=False,
        collapse_whitespace=False
    )
    record = {"id": "1", "text": "ff"}
    actual = cleaner.validate_record(record)
    expected = ["Text is too short"]
    assert actual == expected


def test_validate_record_accepts_text_at_max_length():
    cleaner = DataCleaner(
        min_length=3,
        max_length=5,
        strip_text=False,
        collapse_whitespace=False
    )
    record = {"id": "1", "text": "fffff"}
    actual = cleaner.validate_record(record)
    expected = []
    assert actual == expected


def test_validate_record_rejects_text_above_max_length():
    cleaner = DataCleaner(
        min_length=3,
        max_length=5,
        strip_text=False,
        collapse_whitespace=False
    )
    record = {"id": "1", "text": "ffffff"}
    actual = cleaner.validate_record(record)
    expected = ["Text is too long"]
    assert actual == expected

def test_check_repeat_ids_reports_duplicate_ids_and_texts():
    records =[{"id": "001", "text": "A"},{"id": "001", "text": "B"},{"id": "002", "text": "A"},{"id": "003", "text": "C"}]
    duplicate_ids, duplicate_texts, cleaned_records,deletion_counts = check_repeat_ids(records)
    expected_ids={"001"}
    expected_texts={"A"}
    expected_records=[{"id": "001", "text": "A"},{"id": "003", "text": "C"}]
    assert duplicate_texts==expected_texts
    assert duplicate_ids==expected_ids
    assert cleaned_records==expected_records
    assert deletion_counts == {"id_only": 1, "text_only": 1, "both": 0}
    assert sum(deletion_counts.values()) == len(records) - len(cleaned_records)

def test_data_cleaner_rejects_negative_min_length():
    with pytest.raises(
            ValueError,
        match="min_length cannot be negative"
    ):
        DataCleaner(
            min_length=-1,
            max_length=5,
            strip_text=False,
            collapse_whitespace=False
        )

def test_deduplication_detects_duplicates_after_normalization():
    cleaner=DataCleaner(
        min_length=1,
        max_length=1024,
        strip_text=True,
        collapse_whitespace=True
    )
    raw_records=[{"id":"001","text":" hello   world "},{"id":"002","text":"hello world"}]
    valid_records, validation_errors=cleaner.validate_records(raw_records)
    duplicate_ids,duplicate_texts,cleaned_records,deletion_counts=check_repeat_ids(valid_records)
    expected_records=[{"id":"001","text":"hello world"}]
    assert cleaned_records==expected_records
    assert validation_errors==[]
    assert duplicate_ids==set()
    assert duplicate_texts=={"hello world"}
    assert deletion_counts == {"id_only": 0, "text_only": 1, "both": 0}
    assert sum(deletion_counts.values()) == len(valid_records) - len(cleaned_records)

def test_text_dedup_keeps_id_conflicts_but_removes_duplicate_text():
    records = [
        {"id": "001", "text": "A"},
        {"id": "001", "text": "B"},
        {"id": "002", "text": "A"},
    ]

    duplicate_ids, duplicate_texts, cleaned_records,deletion_counts = check_repeat_ids(
        records,
        dedup_by="text",
    )

    assert  duplicate_ids=={"001"}
    assert duplicate_texts=={"A"}
    assert cleaned_records==[{"id": "001", "text": "A"},
        {"id": "001", "text": "B"}]
    assert deletion_counts == {"id_only": 0, "text_only": 1, "both": 0}
    assert sum(deletion_counts.values()) == len(records) - len(cleaned_records)
    

def test_dedup_rejects_unsupported_mode():
    with pytest.raises(ValueError,match="unsupported dedup_by"):
        check_repeat_ids([],dedup_by="asd")


@pytest.mark.parametrize(
    "text,bad_words,match_mode,expected",
    [
        ("BAD message", ["bad"], "substring", ["bad"]),
        ("BAD message", ["bad"], "word", ["bad"]),
        ("a badger", ["bad"], "substring", ["bad"]),
        ("a badger", ["bad"], "word", []),
        ("bad!", ["bad"], "word", ["bad"]),
        ("hello", ["bad"], "substring", []),
        ("bad", ["b.d"], "word", []),
        ("b.d!", ["b.d"], "word", ["b.d"]),
    ],
)
def test_match_bad_words_modes(text, bad_words, match_mode, expected):
    assert match_bad_words(text, bad_words, match_mode=match_mode) == expected


def test_match_bad_words_defaults_to_substring_and_preserves_keyword_spelling():
    assert match_bad_words("badger with SPAM", ["BAD", "spam"]) == ["BAD", "spam"]


def test_match_bad_words_rejects_unsupported_mode():
    with pytest.raises(ValueError, match="unsupported match_mode"):
        match_bad_words("hello", [], match_mode="unknown")


def test_filter_bad_words_collects_all_hits_in_one_rejection_per_record():
    records = [
        {"id": "001", "text": "hello"},
        {"id": "002", "text": "BAD spam bad"},
        {"id": "003", "text": "good morning"},
    ]

    kept_records, rejected_records = filter_bad_words(records, ["bad", "spam"])

    assert kept_records == [records[0], records[2]]
    assert rejected_records == [
        {"id": "002", "matched_words": ["bad", "spam"]}
    ]
    assert len(kept_records) + len(rejected_records) == len(records)


@pytest.mark.parametrize("match_mode,should_reject", [("substring", True), ("word", False)])
def test_filter_bad_words_respects_mode_for_badger(match_mode, should_reject):
    records = [{"id": "001", "text": "a badger"}]

    kept_records, rejected_records = filter_bad_words(
        records, ["bad"], match_mode=match_mode
    )

    if should_reject:
        assert kept_records == []
        assert rejected_records == [{"id": "001", "matched_words": ["bad"]}]
    else:
        assert kept_records == records
        assert rejected_records == []


def test_filter_bad_words_keeps_records_when_keyword_list_is_empty():
    records = [{"id": "001", "text": "hello"}]

    assert filter_bad_words(records, []) == (records, [])


def test_filter_bad_words_rejects_unsupported_mode_even_without_records():
    with pytest.raises(ValueError, match="unsupported match_mode"):
        filter_bad_words([], [], match_mode="unknown")
