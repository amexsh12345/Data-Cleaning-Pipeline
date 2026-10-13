from utils.json_io import load_jsonl,write_json,write_jsonl
from utils.cleaning import check_repeat_ids,DataCleaner
from utils.statistics import build_profile,count_validation_reasons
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
       parsed_records, parse_errors = load_jsonl(args.input)
       clean_config=config["cleaning"]
       cleaner=DataCleaner(min_length=clean_config["min_length"],max_length=clean_config["max_length"],strip_text=clean_config["strip_text"],collapse_whitespace=clean_config["collapse_whitespace"])
       valid_records, errors = cleaner.validate_records(parsed_records)
       duplicate_ids, duplicate_texts, cleaned_records = check_repeat_ids(valid_records)

       report = {
           "input_path": str(args.input),
           "parsed_record_count": len(parsed_records),
           "parse_error_count": len(parse_errors),
           "validation_error_count": len(errors),
           "valid_record_count": len(valid_records),
           "duplicate_record_count": (
                   len(valid_records) - len(cleaned_records)
           ),
           "duplicate_ids": sorted(duplicate_ids),
           "duplicate_texts": sorted(duplicate_texts),
           "final_record_count": len(cleaned_records),
           "profile": build_profile(cleaned_records),
           "parse_errors": parse_errors,
           "validation_errors": errors,
           "validation_reason_counts": count_validation_reasons(errors)
       }
       if args.dry_run:
           logger.info(
               "Dry run enabled; output files were not written"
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
       return
   except FileNotFoundError as error:
       logger.error("File not found: %s", error)
       return
   except PermissionError as error:
       logger.error("Permission denied: %s", error)
       return

   except UnicodeDecodeError as error:
       logger.error("File encoding error: %s", error)
       return

   except OSError as error:
       logger.error("File system error: %s", error)
       return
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

if __name__ == "__main__":
    main()

