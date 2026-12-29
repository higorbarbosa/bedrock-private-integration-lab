# Hands-on | Private integration with Amazon Bedrock, AWS PrivateLink and Amazon SQS

[Português (Brasil)](README.pt-BR.md) · **LegacyBridge** · AIP-C01 · Task 2.3 · Skill 2.3.1

An enterprise application can be a good candidate for generative AI even when its interface has barely changed in years. Before picking a model, decide where to translate the existing messages, how long the caller should wait and which network paths the consumer can use.

## Meet LegacyBridge

LegacyBridge helps the finance team investigate month-end discrepancies without changing its ERP. The application reads the existing XML export, calculates the difference between expected and posted amounts and uses Nova Micro to classify the accompanying note.

Does a zero posting mean the customer never paid? The payment might have cleared after cutoff. The note helps the team decide what to investigate. The application leaves the ledger untouched.

We’ll simulate the ERP in CloudShell and send 30 records. After interrupting and restoring the private connection, you’ll recover just the failed record. A local dashboard lets you review the recorded results.

![The offline dashboard opens on the recorded run.](images/shot1.png)

*The offline dashboard opens on the recorded run.*

## Architecture deployed by CloudFormation

![Follow a variance from the ERP to the review table.](architecture/flow-en.png)

*Follow a variance from the ERP to the review table.*

1. CloudShell simulates the ERP. The SDK invokes a Lambda adapter with a SOAP 1.1 envelope. This is a constrained XML example, without an HTTP server or WSDL.
2. The adapter calculates the delta in cents and publishes a Variance event to EventBridge.
3. A rule matches both `legacy.erp` and `Variance` and targets a standard SQS queue.
4. Repeated processing failures send a message to the dead-letter queue (DLQ).
5. Lambda polls SQS outside the function. The mapping delivers one record per invocation with at most two concurrent invocations.
6. Inside an isolated subnet, private DNS resolves Bedrock Runtime to an interface endpoint. Its security group allows HTTPS from the worker group.
7. The worker calls Nova Micro. Its IAM permission requires the lab endpoint via `aws:SourceVpce`.
8. A DynamoDB gateway endpoint carries reads and conditional writes. No NAT gateway is needed.
9. CloudWatch Logs records outcomes. X-Ray samples invocations.

<details><summary>Mermaid</summary>

```mermaid
flowchart LR
 ERP --> Adapter --> EventBridge --> SQS
 SQS --> DLQ
 SQS --> Worker --> PrivateLink --> Bedrock
 Worker --> Gateway --> DynamoDB
 Worker --> CloudWatch
```

</details>

## Extending the design to a private data center

![Design exercise only. No Direct Connect circuit or hybrid infrastructure is provisioned.](architecture/hybrid-en.png)

*Design exercise only. No Direct Connect circuit or hybrid infrastructure is provisioned.*

1. The ERP sends SOAP over TLS across Direct Connect.
2. A transit virtual interface and Direct Connect gateway connect to Transit Gateway.
3. Routes in both directions connect the VPC attachment to the execute-api endpoint.
4. Restrict the private REST API by endpoint and authenticate the caller.
5. Map the HTTP body to the adapter and map its receipt back to HTTP.
6. The worker uses a separate Bedrock Runtime endpoint.
7. Keep model permissions scoped to that path.
8. Configure conditional DNS forwarding to Route 53 Resolver inbound endpoints before testing step 1. Plan redundant paths and endpoints across AZs.

## Prerequisites

- An AWS sandbox in **us-east-1** with access to Amazon Nova Micro (direct regional invocation), CloudShell, Python 3, Boto3, Git and jq.
- Permission to create and remove the resources in [stack.py](stack.py), including VPC endpoints, IAM roles and role passing. The operator also needs Lambda invocation, EC2 security group changes, DynamoDB access, SQS redrive, CloudWatch Logs and X-Ray reads.
- Allow 45–60 minutes plus network cleanup. Budget roughly US$1 for one short run. Interface endpoint hours are rounded up per AZ. Leaving the stack running costs money.

#### Explore the project

📂 **bedrock-private-integration-lab/**<br>
├─ 📄 [`stack.py`](stack.py) — defines private networking<br>
├─ 📄 [`code/adapter.py`](code/adapter.py) — adapts ERP events<br>
└─ 📄 [`code/worker.py`](code/worker.py) — processes queued work

☁️ **What will we create on AWS?**

Deployment starts with `lab.py deploy`. EventBridge routes events to SQS. Lambda processes them through private endpoints in a VPC. DynamoDB stores results and a DLQ isolates failed messages.

**Offline option** · Clone locally and run `python3 dashboard.py`. Open `legacybridge.html` in a browser. The screenshots below use this local replay of [sample.json](sample.json) alongside live CloudShell output. No AWS credentials are needed for replay.

## Hands-on

### 1. Deploy in Northern Virginia

Select Northern Virginia in the AWS console and open CloudShell from the top bar. Use a fresh directory for each run. Keep the hidden stack pointer until cleanup.

```bash
git clone https://github.com/higorbarbosa/bedrock-private-integration-lab.git lb231
cd lb231
ls -1
```

Check that the listing includes `stack.py`. If it’s missing, check your directory with `pwd` before continuing.

```bash
python3 -u lab.py deploy
python3 lab.py inventory
```

![CloudShell downloads the project and starts deployment.](images/aws1.png)

*CloudShell downloads the project and starts deployment.*

![Check CREATE_COMPLETE for the worker, endpoints and mapping.](images/aws11.png)

*Check CREATE_COMPLETE for the worker, endpoints and mapping.*

Wait for completion. The network interface can take several minutes. If deployment fails, run `python3 lab.py events`, check quotas and permissions, then follow cleanup.

### 2. Test the private path

```bash
python3 -u lab.py network
```

The script checks the endpoint address and subnet routes, probes port 443 and calls Converse. It temporarily revokes the lab ingress rule and restores it in a finally block. Let it finish before sending the batch.

![Private DNS stays enabled throughout the test.](images/aws5.png)

*Private DNS stays enabled throughout the test.*

![Look for the local route and the DynamoDB prefix list.](images/shot7.png)

*Look for the local route and the DynamoDB prefix list.*

![The Lambda lookup matches the private interface address.](images/shot8.png)

*The Lambda lookup matches the private interface address.*

![DNS still works when the TCP connection times out.](images/shot9.png)

*DNS still works when the TCP connection times out.*

![Compare both successful model requests with the blocked probe.](images/aws9.png)

*Compare both successful model requests with the blocked probe.*

![Require OPEN and a model response after restoring the rule.](images/shot10.png)

*Require OPEN and a model response after restoring the rule.*

### 3. Translate the ERP batch

```bash
python3 -u lab.py burst
```

Ten client threads submit 30 fictitious entries after one invalid test. Run this once. Start the next command as soon as the terminal returns so you can follow the failed message.

```bash
python3 -u lab.py recover
```

![Compare the expected 12,000 cents with each posting.](images/shot2.png)

*Compare the expected 12,000 cents with each posting.*

![Read the first note inside the SOAP body.](images/shot3.png)

*Read the first note inside the SOAP body.*

![Posted minus expected gives a positive 12,000-cent delta.](images/shot4.png)

*Posted minus expected gives a positive 12,000-cent delta.*

![The journal ID links the original XML to the adapter receipt.](images/aws12.png)

*The journal ID links the original XML to the adapter receipt.*

![400 and 202 are Lambda payload fields. A 202 means the bus accepted the entry.](images/shot5.png)

*400 and 202 are Lambda payload fields. A 202 means the bus accepted the entry.*

![A different event type would miss this rule even if accepted by the bus.](images/shot6.png)

*A different event type would miss this rule even if accepted by the bus.*

![Keep both IDs for troubleshooting.](images/shot11.png)

*Keep both IDs for troubleshooting.*

### 4. Read the backlog

![After 16 seconds, 29 results were already visible in DynamoDB.](images/aws8.png)

*After 16 seconds, 29 results were already visible in DynamoDB.*

![SQS counters are approximate. Samples can lag behind writes.](images/shot12.png)

*SQS counters are approximate. Samples can lag behind writes.*

With batch size one, the two concurrent invocations cap simultaneous work. Throughput still depends on invocation time. Compare queue delay with the time inside the model call before you raise concurrency.

![Redrive resets the enqueue timestamp. This chart omits the earlier wait for the recovered entry.](images/shot13.png)

*Redrive resets the enqueue timestamp. This chart omits the earlier wait for the recovered entry.*

![Entry 00 injects two local 429 errors before a real request. Random delays spread retries.](images/shot14.png)

*Entry 00 injects two local 429 errors before a real request. Random delays spread retries.*

### 5. Recover the missing entry

![29 results remain stable while one message is in flight.](images/aws10.png)

*29 results remain stable while one message is in flight.*

Entry 29 needs a reference deliberately withheld by the lab. With a 15-second function timeout, the 90-second visibility timeout gives Lambda time to retry. After two unsuccessful deliveries, SQS isolates the message. Allow several minutes.

![Both failures happen before inference.](images/shot15.png)

*Both failures happen before inference.*

![The receive counts identify two deliveries of the same journal.](images/aws15.png)

*The receive counts identify two deliveries of the same journal.*

The recovery script checks for one visible DLQ message and 29 results. It writes a repair marker to DynamoDB and starts a real SQS move task back to the source at one message per second. In production, diagnose and correct the dependency first.

![Check the move task and the application ID together.](images/shot16.png)

*Check the move task and the application ID together.*

![The recovered record still carries the original journal ID.](images/aws13.png)

*The recovered record still carries the original journal ID.*

### 6. Review the classifications

![Duplicate posting. Compare invoice references.](images/shot17.png)

*Duplicate posting. Compare invoice references.*

![Settlement after cutoff. Check the date.](images/shot18.png)

*Settlement after cutoff. Check the date.*

![Unknown fee. Inspect the supporting document.](images/shot19.png)

*Unknown fee. Inspect the supporting document.*

![The labels suggest where to start a review.](images/shot20.png)

*The labels suggest where to start a review.*

**Delivery and quality are separate metrics.** All 30 entries reached the table. Using the generator’s three intended categories as a reference, 20 of 30 matched. All ten late settlements received `OTHER` instead of `TIMING`. Try defining each class in the prompt and evaluating new phrasings before relying on the suggestions. This batch repeats just three sentences.

![The 30 saved classifications used 1,110 tokens, excluding network probes.](images/shot21.png)

*The 30 saved classifications used 1,110 tokens, excluding network probes.*

![Compare model time with elapsed time including the repair.](images/shot22.png)

*Compare model time with elapsed time including the repair.*

For entry 00, the worker waited 44 and 79 ms before a 424 ms Converse call. The 3,092 ms between enqueue and worker entry had a larger impact. A conditional write protects the result, but concurrent duplicate deliveries can still incur inference charges.

### 7. Reconcile logs, traces and results

```bash
python3 lab.py audit
```

![Our first read still showed one visible DLQ message despite 30 results.](images/aws14.png)

*Our first read still showed one visible DLQ message despite 30 results.*

![Look up the held ID in the worker log group under CloudWatch Logs.](images/shot23.png)

*Look up the held ID in the worker log group under CloudWatch Logs.*

![X-Ray returned 30 matching traces in this run. Sampling varies.](images/shot24.png)

*X-Ray returned 30 matching traces in this run. Sampling varies.*

Repeat audit after the counters settle. Count unique journal IDs in the table because the worker logs classification before the conditional write. Export the report before deleting the stack.

```bash
python3 lab.py audit
python3 verify.py run.json
realpath run.json
```

![The next read showed zero visible and in-flight messages in both queues.](images/aws16.png)

*The next read showed zero visible and in-flight messages in both queues.*

In CloudShell choose **Actions → Download file** and paste the absolute path. In your local clone, run `python3 dashboard.py /path/to/run.json` and open legacybridge.html. Use the left menu to revisit each stage.

![Match every submitted ID to one stored result.](images/shot25.png)

*Match every submitted ID to one stored result.*

### 8. Remove the stack

```bash
python3 -u lab.py destroy
```

Run this in the original CloudShell directory, even after a failed test. Wait for DELETE_COMPLETE before removing the folder. Lambda network interfaces can delay deletion. If interrupted, check CloudFormation for the exact legacybridge stack and inspect Events for failures. Metrics and traces follow AWS retention.

![While Lambda is being deleted, dependent resources wait for network cleanup.](images/aws17.png)

*While Lambda is being deleted, dependent resources wait for network cleanup.*

## Exam tips

- **Connectivity** · A private IP proves name resolution. Check TCP, endpoint policy and IAM separately.
- **Backpressure** · Limit concurrency at the event source. Use jitter for brief throttles and a DLQ for repeated failures.
- **Delivery** · EventBridge target delivery and SQS consumer retries are separate failure domains. This DLQ covers the latter.

## Summary

The ERP kept its XML contract. We tested the private path independently of message delivery and reconciled all 30 entries by recovering just one.

## References

[Bedrock PrivateLink](https://docs.aws.amazon.com/bedrock/latest/userguide/vpc-interface-endpoints.html) · [Lambda + SQS](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html) · [Redrive](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-configure-dead-letter-queue-redrive.html) · [PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/) · [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/)
