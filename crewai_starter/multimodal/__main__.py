"""Operator-only multimodal sync and metadata status."""
import argparse
import os
from pathlib import Path
from dotenv import load_dotenv
from .snapshot import sync,status
from ..settings import ConfigurationError

def main():
    load_dotenv(Path.cwd()/".env",override=False)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["sync","status"])
    args=parser.parse_args()
    try:
        from ..governance.policy import cli_authorize
        with cli_authorize("ingest" if args.command=="sync" else "status_global"):
            if args.command=="sync":
                output=os.getenv("STARTER_MULTIMODAL_SNAPSHOT","").strip()
                if not output:
                    raise ConfigurationError("Set STARTER_MULTIMODAL_SNAPSHOT before synchronization.")
                sync(Path(os.getenv("STARTER_MULTIMODAL_CONFIG","multimodal/config.yaml")),Path(output))
            print(status().model_dump_json())
    except ConfigurationError as exc:
        parser.exit(1,str(exc)+"\n")

if __name__=="__main__":
    main()
