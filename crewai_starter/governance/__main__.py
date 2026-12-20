"""Local operator validation and authenticated identity/audit inspection."""
import argparse
import json
from .policy import cli_authorize,read_policy,identity,enabled,GovernanceError
from .audit import summary

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["validate","identity","audit"])
    args=parser.parse_args()
    try:
        enabled()
        if args.command=="validate":
            policy,revision=read_policy()
            result={"valid":True,"policy_revision":revision,"tenants":len(policy.tenants),"principals":len(policy.principals)}
        else:
            with cli_authorize("identity" if args.command=="identity" else "audit"):
                result=identity() if args.command=="identity" else summary()
        print(json.dumps(result,indent=2))
    except GovernanceError as exc:
        parser.exit(2,str(exc)+"\n")

if __name__=="__main__":
    main()
