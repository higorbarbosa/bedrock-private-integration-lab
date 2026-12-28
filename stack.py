def ref(x):
    return {"Ref": x}


def att(x, k):
    return {"Fn::GetAtt": [x, k]}


def template(name):
    r = {}

    def add(name, kind, **props):
        r[name] = {"Type": "AWS::" + kind, "Properties": props}
        return ref(name)

    v = add(
        "Boundary",
        "EC2::VPC",
        CidrBlock="10.76.0.0/16",
        EnableDnsSupport=True,
        EnableDnsHostnames=True,
    )
    sub = add(
        "Private",
        "EC2::Subnet",
        VpcId=v,
        CidrBlock="10.76.1.0/24",
        MapPublicIpOnLaunch=False,
        AvailabilityZone={"Fn::Select": [0, {"Fn::GetAZs": ""}]},
    )

    def rule(**dest):
        return dict(IpProtocol="tcp", FromPort=443, ToPort=443, **dest)

    sg = add(
        "EndpointSG", "EC2::SecurityGroup", GroupDescription="Bedrock only", VpcId=v
    )
    client = add(
        "WorkerSG", "EC2::SecurityGroup", GroupDescription="Private worker", VpcId=v
    )
    add(
        "TLS",
        "EC2::SecurityGroupIngress",
        GroupId=sg,
        **rule(SourceSecurityGroupId=client)
    )
    rt = add("Routes", "EC2::RouteTable", VpcId=v)
    add("Bind", "EC2::SubnetRouteTableAssociation", SubnetId=sub, RouteTableId=rt)
    ep = add(
        "Runtime",
        "EC2::VPCEndpoint",
        VpcId=v,
        VpcEndpointType="Interface",
        PrivateDnsEnabled=True,
        ServiceName="com.amazonaws.us-east-1.bedrock-runtime",
        SubnetIds=[sub],
        SecurityGroupIds=[sg],
    )
    tab = add(
        "Ledger",
        "DynamoDB::Table",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[dict(AttributeName="id", AttributeType="S")],
        KeySchema=[dict(AttributeName="id", KeyType="HASH")],
    )
    add(
        "Gateway",
        "EC2::VPCEndpoint",
        VpcId=v,
        ServiceName="com.amazonaws.us-east-1.dynamodb",
        RouteTableIds=[rt],
    )
    bus = add("Bus", "Events::EventBus", Name=name)
    dlq = add("DLQ", "SQS::Queue", QueueName=name + "-dlq")
    queue = add(
        "Queue",
        "SQS::Queue",
        QueueName=name,
        VisibilityTimeout=90,
        RedrivePolicy=dict(deadLetterTargetArn=att("DLQ", "Arn"), maxReceiveCount=2),
    )
    add(
        "Route",
        "Events::Rule",
        EventBusName=bus,
        EventPattern={"source": ["legacy.erp"], "detail-type": ["Variance"]},
        Targets=[dict(Id="Buffer", Arn=att("Queue", "Arn"))],
    )

    def allow(action, res, **kw):
        return dict(Effect="Allow", Action=action, Resource=res, **kw)

    def policy(*s):
        return dict(Version="2012-10-17", Statement=list(s))

    add(
        "Delivery",
        "SQS::QueuePolicy",
        Queues=[queue],
        PolicyDocument=policy(
            allow(
                "sqs:SendMessage",
                att("Queue", "Arn"),
                Principal=dict(Service="events.amazonaws.com"),
                Condition={"ArnEquals": {"aws:SourceArn": att("Route", "Arn")}},
            )
        ),
    )
    for f in ["Adapter", "Worker"]:
        worker = f == "Worker"
        fn = name + "-" + f.lower()
        log = add(
            f + "Logs",
            "Logs::LogGroup",
            LogGroupName="/aws/lambda/" + fn,
            RetentionInDays=1,
        )
        grants = [
            allow(
                ["logs:CreateLogStream", "logs:PutLogEvents"], att(f + "Logs", "Arn")
            ),
            allow(["xray:PutTraceSegments", "xray:PutTelemetryRecords"], "*"),
        ]
        if worker:
            grants.extend(
                [
                    allow(
                        [
                            "ec2:" + op
                            for op in "CreateNetworkInterface DescribeNetworkInterfaces DescribeSubnets DeleteNetworkInterface AssignPrivateIpAddresses UnassignPrivateIpAddresses".split()
                        ],
                        "*",
                    ),
                    allow(
                        [
                            "sqs:ReceiveMessage",
                            "sqs:DeleteMessage",
                            "sqs:GetQueueAttributes",
                        ],
                        att("Queue", "Arn"),
                    ),
                    allow(
                        ["dynamodb:GetItem", "dynamodb:PutItem"], att("Ledger", "Arn")
                    ),
                    allow(
                        "bedrock:InvokeModel",
                        "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0",
                        Condition={"StringEquals": {"aws:SourceVpce": ep}},
                    ),
                ]
            )
        else:
            grants.append(allow("events:PutEvents", att("Bus", "Arn")))
        add(
            f + "Role",
            "IAM::Role",
            AssumeRolePolicyDocument=policy(
                dict(
                    Effect="Allow",
                    Action="sts:AssumeRole",
                    Principal=dict(Service="lambda.amazonaws.com"),
                )
            ),
            Policies=[dict(PolicyName="Lab", PolicyDocument=policy(*grants))],
        )
        add(
            f,
            "Lambda::Function",
            FunctionName=fn,
            Runtime="python3.13",
            Handler="index.handler",
            Role=att(f + "Role", "Arn"),
            Timeout=15,
            MemorySize=384,
            TracingConfig=dict(Mode="Active"),
            Environment=dict(Variables=dict(TABLE=tab) if worker else dict(BUS=bus)),
            Code=dict(ZipFile=open("code/" + f.lower() + ".py").read()),
            **(
                dict(VpcConfig=dict(SubnetIds=[sub], SecurityGroupIds=[client]))
                if worker
                else {}
            )
        )
    add(
        "Consumer",
        "Lambda::EventSourceMapping",
        FunctionName=ref("Worker"),
        EventSourceArn=att("Queue", "Arn"),
        BatchSize=1,
        ScalingConfig=dict(MaximumConcurrency=2),
    )
    return dict(Resources=r)
