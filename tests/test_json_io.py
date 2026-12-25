from utils.json_io import load_jsonl, load_bad_words, iter_jsonl
from utils.cleaning import DataCleaner

def test_load_jsonl_reads_valid_records(tmp_path):
    # Arrange：创建临时 JSONL 文件
    input_path = tmp_path / "input.jsonl"

    jsonl_content = (
        '{"id": "001", "text": "I like game AI."}\n'
        '{"id": "002", "text": "Python data processing is useful."}\n'
    )

    input_path.write_text(
        jsonl_content,
        encoding="utf-8",
    )

    expected_records = [
        {
            "id": "001",
            "text": "I like game AI.",
        },
        {
            "id": "002",
            "text": "Python data processing is useful.",
        },
    ]

    # Act：读取临时 JSONL 文件
    actual_records, actual_errors = load_jsonl(input_path)

    # Assert：检查读取结果
    assert actual_records == expected_records
    assert actual_errors == []

def test_load_jsonl_skips_invalid_json_and_records_error(tmp_path):
    input_path = tmp_path / "input.jsonl"
    jsonl_content = (
        '{"id": "001", "text": "I like game AI."}\n'
        '{"id": "002", "text": "Python data processing is useful."\n'
        '{"id": "003", "text": "I AI."}\n'
    )
    input_path.write_text(
        jsonl_content,encoding="utf-8"
    )
    expected_records = [
        {
            "id": "001",
            "text": "I like game AI.",
        },
        {
            "id": "003",
            "text": "I AI."
        },
    ]
    actual_records, actual_errors = load_jsonl(input_path)
    assert actual_records==expected_records
    assert len(actual_records)==2
    assert len(actual_errors)==1
    assert actual_errors[0]["line_number"]==2
    assert actual_errors[0]["reason"]


def test_load_bad_words_strips_lines_and_skips_blanks_and_comments(tmp_path):
    input_path = tmp_path / "bad_words.txt"
    input_path.write_text(
        "# example keywords\n\n  bad  \n   # indented comment\n\t\nspam\n敏感词\n",
        encoding="utf-8",
    )

    assert load_bad_words(input_path) == ["bad", "spam", "敏感词"]


def test_load_bad_words_returns_empty_list_for_empty_file(tmp_path):
    input_path = tmp_path / "bad_words.txt"
    input_path.write_text("", encoding="utf-8")

    assert load_bad_words(input_path) == []

def test_iter_jsonl_reads_lazily_and_collects_errors_during_iteration(tmp_path):
    input_path= tmp_path/"input.jsonl"
    jsonl_content=(
        '{"id": "001", "text": "hello"}\n'
        '{broken\n'
        '{"id": "003", "text": "world"}\n'
    )
    input_path.write_text(jsonl_content, encoding="utf-8")
    parse_errors=[]
    records=iter_jsonl(input_path,parse_errors)
    assert parse_errors==[]
    first_record=next(records)
    assert first_record=={"id": "001", "text": "hello"}
    assert parse_errors == []
    remaining_records = list(records)
    assert remaining_records == [
        {"id": "003", "text": "world"}
    ]
    assert len(parse_errors) == 1
    assert parse_errors[0]["line_number"] == 2
    assert parse_errors[0]["reason"]

    # 已经耗尽，再遍历得到空列表
    assert list(records) == []

