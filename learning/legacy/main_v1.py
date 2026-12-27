from pathlib import Path

from utils.json_io import load_jsonl, write_json, write_jsonl, load_bad_words, iter_jsonl
from utils.cleaning import check_repeat_ids,DataCleaner,filter_bad_words
from utils.report import build_report
from utils.config_loader import load_config
import logging
from utils.logger import setup_logging
import time
from utils.args import parse_args

logger = logging.getLogger(__name__)
def main():
   args= parse_args()
   start_time = time.perf_counter()
   try:

       config=load_config(args.config)
       logging_config=config["logging"]
       setup_logging(
           level_name=logging_config["level"],
           log_path=logging_config["log_path"]
       )
       logger.info("Pipeline started.")
       parse_errors=[]
       parsed_records= iter_jsonl(args.input,parse_errors)
       clean_config=config["cleaning"]
       cleaner=DataCleaner(min_length=clean_config["min_length"],max_length=clean_config["max_length"],strip_text=clean_config["strip_text"],collapse_whitespace=clean_config["collapse_whitespace"])
       valid_records, errors = cleaner.validate_records(parsed_records)
       duplicate_ids, duplicate_texts, deduped_records, deletion_counts = (
           check_repeat_ids(valid_records, dedup_by=args.dedup_by)
       )
       bad_words = load_bad_words(Path(clean_config["bad_words_path"]))

       cleaned_records, rejected_records = filter_bad_words(
           deduped_records,
           bad_words,
           match_mode=clean_config["match_mode"],
       )
       report = build_report(
           input_path=args.input,
           parsed_record_count=len(valid_records) + len(errors),
           parse_errors=parse_errors,
           valid_records=valid_records,
           validation_errors=errors,
           deduped_records=deduped_records,
           duplicate_ids=duplicate_ids,
           duplicate_texts=duplicate_texts,
           deletion_counts=deletion_counts,
           cleaned_records=cleaned_records,
           rejected_records=rejected_records,
           dedup_by=args.dedup_by,
           match_mode=clean_config["match_mode"],
       )
       if args.dry_run:
           logger.info(
               "Dry run enabled; cleaned data and report files were not written"
           )
       else:
           write_jsonl(cleaned_records, args.output)
           write_json(report, args.report)
           logger.info(
               "Wrote %d cleaned records to %s",
               len(cleaned_records),
               args.output,
           )
           logger.info(
               "Report written to %s",
               args.report,
           )
   except (KeyError, TypeError, ValueError) as error:
       logger.error("Configuration error: %s", error)
       return 1
   except FileNotFoundError as error:
       logger.error("File not found: %s", error)
       return 1
   except PermissionError as error:
       logger.error("Permission denied: %s", error)
       return 1

   except UnicodeDecodeError as error:
       logger.error("File encoding error: %s", error)
       return 1

   except OSError as error:
       logger.error("File system error: %s", error)
       return 1
   if parse_errors:
       logger.warning(
           "Found %d parse errors",
           len(parse_errors),
       )
   if errors:
       logger.warning(
           "Found %d invalid records",
           len(errors),
       )

   elapsed_time = time.perf_counter() - start_time
   logger.info("Pipeline completed successfully")

   logger.info(
       "Pipeline completed in %.3f seconds",
       elapsed_time,
   )
   return 0

if __name__ == "__main__":
    raise SystemExit(main())

