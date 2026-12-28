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
from concurrent.futures import ThreadPoolExecutor

ids = {x["LogicalResourceId"]: x["PhysicalResourceId"] for x in rs}
ec = client("ec2")
lf = client("lambda")
sq = client("sqs")
table = boto3.resource("dynamodb", region_name="us-east-1").Table(ids["Ledger"])
file = Path("run.json")
d = json.loads(file.read_text()) if file.exists() else {}


def save():
    file.write_text(json.dumps(d, indent=2, default=int))


def invoke(f, event):
    r = lf.invoke(FunctionName=ids[f], Payload=json.dumps(event).encode())
    v = json.load(r["Payload"])
    if r.get("FunctionError"):
        raise RuntimeError(v["errorType"], v["errorMessage"][:160])
    return v


def network():
    ep = ec.describe_vpc_endpoints(VpcEndpointIds=[ids["Runtime"]])["VpcEndpoints"][0]
    ip = ec.describe_network_interfaces(NetworkInterfaceIds=ep["NetworkInterfaceIds"])[
        "NetworkInterfaces"
    ][0]["PrivateIpAddress"]
    routes = ec.describe_route_tables(RouteTableIds=[ids["Routes"]])["RouteTables"][0][
        "Routes"
    ]
    assert all(r.get("DestinationCidrBlock") != "0.0.0.0/0" for r in routes)
    d["network"] = dict(
        vpc=ids["Boundary"],
        subnet=ids["Private"],
        interface=ids["Runtime"],
        gateway=ids["Gateway"],
        private_dns=ep["PrivateDnsEnabled"],
        ip=ip,
        routes=[
            r.get("DestinationCidrBlock") or r.get("DestinationPrefixListId")
            for r in routes
        ],
    )
    print(json.dumps(d["network"], indent=2))
    save()
    perm = dict(
        GroupId=ids["EndpointSG"],
        IpPermissions=[
            dict(
                IpProtocol="tcp",
                FromPort=443,
                ToPort=443,
                UserIdGroupPairs=[dict(GroupId=ids["WorkerSG"])],
            )
        ],
    )

    def restore():
        try:
            ec.authorize_security_group_ingress(**perm)
        except ec.exceptions.ClientError as ex:
            if ex.response["Error"]["Code"] != "InvalidPermission.Duplicate":
                raise

    restore()
    for step, expected in [
        ("before", "OPEN"),
        ("blocked", "TIMEOUT"),
        ("restored", "OPEN"),
    ]:
        try:
            if step == "blocked":
                ec.revoke_security_group_ingress(**perm)
            for _ in range(5):
                time.sleep(2)
                result = invoke("Worker", {"probe": True})
                if result["tcp"] == expected:
                    break
            print(step, result["ip"], result["tcp"], result.get("label", "-"))
            d[step] = result
            save()
            assert result["ip"] == ip and result["tcp"] == expected
        finally:
            if step == "blocked":
                restore()


def depth(q):
    a = sq.get_queue_attributes(
        QueueUrl=ids[q],
        AttributeNames=[
            "ApproximateNumberOfMessages",
            "ApproximateNumberOfMessagesNotVisible",
        ],
    )["Attributes"]
    return [
        int(a["ApproximateNumberOfMessages"]),
        int(a["ApproximateNumberOfMessagesNotVisible"]),
    ]


def rows():
    return sorted(
        [
            x
            for x in table.scan(ConsistentRead=True)["Items"]
            if x["id"].startswith("JV-" + d["tag"])
        ],
        key=lambda x: x["id"],
    )


def submit(i):
    tag = d["tag"]
    note = [
        "Invoice was posted twice.",
        "Payment settled after the reporting cutoff.",
        "Unrecognized fee on the invoice.",
    ][i % 3]
    posted = [24000, 0, 12050][i % 3]
    xml = f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><Variance><Id>JV-{tag}-{i:02}</Id><Expected>12000</Expected><Posted>{posted}</Posted><Note>{note}</Note></Variance></s:Body></s:Envelope>'
    result = invoke(
        "Adapter", dict(xml=xml, test={0: "retry", 29: "hold"}.get(i, "normal"))
    )
    assert result["status"] == 202, result
    if i == 0:
        d["xml"] = xml
    return result


def burst():
    if "tag" in d:
        sys.exit("One burst per stack. Continue with recover.")
    d.update(tag=secrets.token_hex(3), started=int(time.time() * 1000), samples=[])
    d["bad"] = invoke("Adapter", dict(xml="<Invalid/>"))
    print("Invalid envelope", d["bad"])
    assert d["bad"]["status"] == 400
    save()
    with ThreadPoolExecutor(10) as pool:
        d["events"] = list(pool.map(submit, range(30)))
    print("Accepted events", len(d["events"]))
    print("First event", json.dumps(d["events"][0], indent=2))
    save()
    print("Seconds    Visible    In flight    Results")
    for _ in range(75):
        count = len(rows())
        point = [round(time.time() - d["started"] / 1000), *depth("Queue"), count]
        d["samples"].append(point)
        print("%7d %10d %12d %10d" % tuple(point))
        save()
        if count >= 29:
            break
        time.sleep(2)
    print("Waiting for DLQ. Run python3 -u lab.py recover")


def recover():
    if not d.get("moved"):
        for j in range(90):
            ready = depth("DLQ")[0]
            if j % 6 == 0 or ready:
                print(
                    "Results",
                    len(rows()),
                    "| Source",
                    depth("Queue"),
                    "| DLQ visible",
                    ready,
                )
            if ready:
                break
            time.sleep(5)
        assert ready == 1 and len(rows()) == 29, "Inspect logs before redrive"
        d["held"] = dict(visible=ready, completed=len(rows()))
        save()
        table.put_item(Item={"id": "repair", "enabled": True})
        src = sq.get_queue_attributes(QueueUrl=ids["DLQ"], AttributeNames=["QueueArn"])[
            "Attributes"
        ]["QueueArn"]
        sq.start_message_move_task(SourceArn=src, MaxNumberOfMessagesPerSecond=1)
        print("Reference restored. Started SQS redrive")
        for _ in range(60):
            r = sq.list_message_move_tasks(SourceArn=src, MaxResults=1)["Results"][0]
            if r["Status"] != "RUNNING":
                break
            time.sleep(2)
        d["moved"] = {
            k: r.get(k) for k in ["Status", "ApproximateNumberOfMessagesMoved"]
        }
        print(d["moved"])
        save()
    for _ in range(60):
        d["rows"] = rows()
        if len(d["rows"]) == 30:
            break
        time.sleep(2)
    save()
    print("Final rows", len(d["rows"]))
    assert len(d["rows"]) == 30
    print("Injected 429 delays (ms)", d["rows"][0]["waits"])
    print("Recovered event", json.dumps(d["rows"][-1], default=int, indent=2))


def audit():
    logs = client("logs").filter_log_events(
        logGroupName="/aws/lambda/" + ids["Worker"], startTime=d["started"]
    )["events"]
    entries = [
        json.loads(x["message"])
        for x in logs
        if x["message"].strip().startswith("{") and '"kind"' in x["message"]
    ]
    d["failures"] = [x for x in entries if x["kind"] == "held"]
    d["logged"] = sum(x["kind"] == "classified" for x in entries)
    print("CloudWatch | classified", d["logged"], "| held", d["failures"])
    traceids = list(
        set(x["trace"][5:] for x in d["rows"] if x["trace"].startswith("Root="))
    )
    xr = client("xray")
    traces = []
    for i in range(0, len(traceids), 5):
        for tr in xr.batch_get_traces(TraceIds=traceids[i : i + 5])["Traces"]:
            seg = [json.loads(x["Document"]) for x in tr["Segments"]]
            traces.append(
                dict(
                    id=tr["Id"],
                    ms=round(tr["Duration"] * 1000),
                    services=[x.get("origin", "Lambda") for x in seg],
                )
            )
    d["traces"] = traces
    print("X-Ray | matching sampled traces", len(traces))
    for tr in traces[:3]:
        print(tr)
    d["queues"] = {k: depth(k) for k in ["Queue", "DLQ"]}
    print("Final queues [visible, in flight]", d["queues"])
    print(
        "Results",
        len(d["rows"]),
        "| classification tokens",
        sum(x["tokens"] for x in d["rows"]),
    )
    save()


{"network": network, "burst": burst, "recover": recover, "audit": audit}[act]()
