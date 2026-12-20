"""Inspect an operator-owned structured catalog or execute bounded analytical SQL."""
import argparse
from pydantic import ValidationError
from .structured.contracts import DataRequest
from .structured.service import DataError, get_catalog, query_data
from .governance.policy import cli_authorize, GovernanceError


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--catalog",action="store_true",help="Show metadata only.")
    group.add_argument("--sql",help="Approved DuckDB SELECT (no LLM).")
    group.add_argument("--question",help="Plan a DuckDB SELECT using CrewAI/Groq.")
    parser.add_argument("--table",action="append",help="Restrict available tables; repeat for more.")
    parser.add_argument("--max-rows",type=int,default=100)
    args=parser.parse_args()
    try:
        with cli_authorize("catalog" if args.catalog else "data_query"):
            if args.catalog:
                result=get_catalog()
            else:
                result=query_data(DataRequest(sql=args.sql,question=args.question,tables=args.table,max_rows=args.max_rows))
            print(result.model_dump_json(indent=2))
    except ValidationError:
        parser.exit(2,"Invalid structured data request.\n")
    except GovernanceError as exc:
        parser.exit(2,str(exc)+"\n")
    except DataError as exc:
        parser.exit(2,f"{exc.code}: {exc}\n")


if __name__=="__main__":
    main()
