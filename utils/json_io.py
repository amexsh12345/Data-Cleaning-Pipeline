import json
from pathlib import Path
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

def load_json(path):
    with path.open("r",encoding="utf-8") as file:
        records =json.load(file)
    if not isinstance(records,list):
        raise ValueError("JSON顶层结构必须是一个列表")
    return records

def write_jsonl(records,path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w",encoding="utf-8") as file:
        for record in records:
            if not isinstance(record,dict):
                raise TypeError("must be dict")
            json_line=json.dumps(record,ensure_ascii=False)
            file.write(json_line)
            file.write("\n")

def write_json(records,path):
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w",encoding="utf-8") as file:
        json.dump(records,file,ensure_ascii=False,indent=2)