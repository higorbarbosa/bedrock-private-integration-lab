from pathlib import Path
import boto3, json, sys, time, secrets, re, os
from stack import template

os.umask(0o077)


def client(n):
    return boto3.client(n, region_name="us-east-1")


cf = client("cloudformation")
state = Path(".legacybridge")
act = sys.argv[1]
if act == "deploy":
    if state.exists():
        sys.exit("Existing stack. Check inventory.")
    name = "legacybridge-" + secrets.token_hex(4)
    print("Creating", name, "in us-east-1")
    arn = cf.create_stack(
        StackName=name,
        TemplateBody=json.dumps(template(name)),
        Capabilities=["CAPABILITY_IAM"],
        TimeoutInMinutes=20,
    )["StackId"]
    state.write_text(arn)
    cf.get_waiter("stack_create_complete").wait(
        StackName=arn, WaiterConfig=dict(Delay=6, MaxAttempts=220)
    )
    print("CREATE_COMPLETE")
arn = state.read_text()
if not re.fullmatch(
    r"arn:aws:cloudformation:us-east-1:\d+:stack/legacybridge-[a-f0-9]{8}/[a-f0-9-]+",
    arn,
):
    raise ValueError
name = arn.split("/")[1]
if act == "destroy":
    print("Deleting", name)
    cf.delete_stack(StackName=arn)
    cf.get_waiter("stack_delete_complete").wait(
        StackName=arn, WaiterConfig=dict(Delay=10, MaxAttempts=210)
    )
    state.unlink()
    print("DELETE_COMPLETE")
    sys.exit()
if act == "events":
    for x in cf.describe_stack_events(StackName=arn)["StackEvents"]:
        if "FAILED" in x["ResourceStatus"]:
            print(x["LogicalResourceId"], x.get("ResourceStatusReason", ""))
    sys.exit()
rs = cf.describe_stack_resources(StackName=arn)["StackResources"]
if act in ("deploy", "inventory"):
    for x in rs:
        print(
            "%-16s %-39s %s"
            % (x["LogicalResourceId"], x["ResourceType"], x["ResourceStatus"])
        )
    sys.exit()
