"""Build a self-contained replay from the exported lab data."""

from pathlib import Path
import json, sys
from html import escape
from collections import Counter

d = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "sample.json").read_text())
nav = []
pages = []


def e(v):
    return escape(str(v))


def card(title, body):
    return f"<section><h3>{e(title)}</h3>{body}</section>"


def facts(title, values):
    return card(
        title,
        "".join(
            f'<div class="fact"><span>{e(k)}</span><b>{e(v)}</b></div>'
            for k, v in values.items()
        ),
    )


def raw(obj):
    return "<pre>" + e(json.dumps(obj, indent=2)) + "</pre>"


def pair(a, b):
    return '<div class="pair"><div>' + a + "</div><div>" + b + "</div></div>"


def table(head, rows):
    return (
        "<table><tr>"
        + "".join("<th>" + x + "</th>" for x in head.split("|"))
        + "</tr>"
        + "".join(
            "<tr>" + "".join(f"<td>{e(v)}</td>" for v in row) + "</tr>" for row in rows
        )
        + "</table>"
    )


def page(label, title, desc, body):
    global group
    n = len(pages) + 1
    if n in groups:
        group = groups[n]
        nav.append(f"<h4>{group}</h4>")
    nav.append(f'<a href="#{n}">{n:02}　{e(label)}</a>')
    pages.append(
        f'<article><small>{group}　/　Run {e(d["tag"])}</small><h1>{e(title)}</h1><p>{e(desc)}</p>{body}</article>'
    )


def bars(rows):
    peak = max(1, max(v for k, v in rows))
    return "".join(
        f'<div style="margin:14px 0">{e(k)}　<b>{v} ms</b><div style="background:#edf2fa"><div style="background:#087976;width:{100*v/peak}%;height:14px;margin-top:6px"></div></div></div>'
        for k, v in rows
    )


groups = {
    1: "Legacy ERP",
    4: "Protocol adapter",
    7: "Private connectivity",
    11: "Queue monitor",
    17: "AI processing",
    22: "Observability",
}
rows = d["rows"]
events = [i["detail"] for i in d["events"]]
x = events[0]
net = d["network"]
from statistics import median


def summary(k):
    v = [r[k] for r in rows]
    return {"Minimum": min(v), "Median": median(v), "Maximum": max(v)}


def ledger(entries):
    return table(
        "Journal|Expected ¢|Posted ¢|Delta ¢|ERP note",
        [
            [r[k] for k in ["id", "expected", "posted", "delta", "note"]]
            for r in entries
        ],
    )


page(
    "Close overview",
    "Month-end reconciliation",
    "A recorded batch of synthetic journal entries, from the ERP to the review desk.",
    pair(
        facts(
            "Batch totals",
            {
                "Accepted": len(events),
                "Before repair": d["held"]["completed"],
                "Recovered": d["moved"]["ApproximateNumberOfMessagesMoved"],
                "Final results": len(rows),
            },
        ),
        facts("Model labels", Counter(r["label"] for r in rows)),
    )
    + ledger(events[:4]),
)
page(
    "Journal entries",
    "Review incoming entries",
    "All amounts use integer cents. A negative delta means the posted amount is below the expected amount.",
    ledger(events[:10]),
)
page(
    "Source document",
    "The original SOAP envelope",
    "This is a synthetic message passed directly to Lambda. Line breaks are added for readability.",
    card("SOAP 1.1", "<pre>" + e(d["xml"].replace("><", ">\n<")) + "</pre>")
    + facts(
        "Delivery", {"Journal ID": x["id"], "EventBridge ID": d["events"][0]["event"]}
    ),
)
page(
    "Field mapping",
    "From XML fields to JSON",
    "The adapter checks the envelope and validates the amount fields before sending an event.",
    pair(
        facts(
            "XML fields",
            dict(
                Id=x["id"], Expected=x["expected"], Posted=x["posted"], Note=x["note"]
            ),
        )
        + card(
            "Amount check",
            f"{x['posted']} − {x['expected']} = <b>{x['delta']} cents</b>",
        ),
        raw(x),
    ),
)
page(
    "Validation",
    "Two outcomes at the adapter",
    "The status is returned in the Lambda payload. No HTTP server runs in this exercise.",
    pair(
        card("Rejected input", "<pre>&lt;Invalid/&gt;</pre>") + raw(d["bad"]),
        card("Accepted input", raw(d["events"][0])),
    ),
)
page(
    "Event matching",
    "Routing a variance",
    "The rule matches the source and event type. The complete EventBridge envelope goes to SQS.",
    pair(
        card(
            "Configured pattern",
            raw({"source": ["legacy.erp"], "detail-type": ["Variance"]}),
        )
        + facts("Destination", {"Target": "Standard SQS queue", "Batch size": 1}),
        card("First event detail", raw(x)),
    ),
)
page(
    "Network inventory",
    "Two private service paths",
    "The worker connects to Bedrock through an interface endpoint and to DynamoDB through a gateway endpoint.",
    facts("VPC inventory", net)
    + card("Runtime hostname", "<pre>bedrock-runtime.us-east-1.amazonaws.com</pre>"),
)
page(
    "DNS resolution",
    "Follow the runtime address",
    "Compare the endpoint network interface with DNS resolution inside Lambda.",
    table(
        "Source|IPv4 address|Observation",
        [["EC2 interface", net["ip"], "Endpoint address"]]
        + [[k, d[k]["ip"], d[k]["tcp"]] for k in ("before", "blocked", "restored")],
    )
    + facts("Subnet routes", dict(enumerate(net["routes"], 1))),
)
page(
    "Blocked connection",
    "A resolved name can still time out",
    "A temporary change to the endpoint security group interrupts new TCP connections on port 443.",
    pair(
        card("Before the change", raw(d["before"])),
        card("Ingress removed", raw(d["blocked"]))
        + card(
            "Diagnostic",
            "The TCP probe stops before sending an inference request when the socket times out.",
        ),
    ),
)
page(
    "Restored connection",
    "Verify the recovery",
    "The final probe makes a fresh connection and invokes Nova Micro after ingress is restored.",
    pair(
        card("Restored", raw(d["restored"])),
        card(
            "Before and after",
            bars([(k, d[k]["model_ms"]) for k in ["before", "restored"]]),
        )
        + card(
            "IAM condition", "<pre>aws:SourceVpce\n" + e(net["interface"]) + "</pre>"
        ),
    ),
)
samples = d["samples"]
page(
    "Batch receipts",
    "From adapter to event bus",
    "Each successful entry has a journal ID and an EventBridge ID. The adapter returns before classification.",
    table(
        "Journal|Receipt|EventBridge ID|Parse µs",
        [
            [r["detail"]["id"], r["status"], r["event"], r["detail"]["parse_us"]]
            for r in d["events"][:10]
        ],
    ),
)
page(
    "Backpressure",
    "Queue depth and progress",
    "Approximate SQS counters and consistent DynamoDB scans were collected sequentially. Times are relative to batch start.",
    table(
        "Elapsed s|Visible|In flight|Completed",
        samples[:9] + ([samples[-1]] if len(samples) > 9 else []),
    )
    + card(
        "Worker settings",
        "Maximum concurrency 2　 ·　 Batch size 1　 ·　 Visibility 90 s",
    ),
)
page(
    "Queue delay",
    "Time before worker entry",
    "Each bar runs from the SQS SentTimestamp to worker entry. Redrive creates a new enqueue timestamp.",
    card("First six journals", bars([(r["id"], r["queue_ms"]) for r in rows[:6]])),
)
page(
    "Throttle test",
    "Two controlled throttles",
    "The worker injects two local ThrottlingException errors. The third attempt reaches Amazon Bedrock.",
    pair(
        facts(
            "Retry policy",
            {
                "Attempt limit": 3,
                "First ceiling": "250 ms",
                "Second ceiling": "500 ms",
                "Jitter": "Uniform random",
            },
        ),
        facts("Actual waits (ms)", dict(enumerate(rows[0]["waits"], 1))),
    )
    + table(
        "Journal|Bedrock request|Model path (ms)",
        [[rows[0]["id"], rows[0]["request"], rows[0]["model_ms"]]],
    ),
)
page(
    "Quarantine",
    "A missing reference mapping",
    "This event fails before inference. The SQS redrive policy isolates it after the receive limit.",
    pair(
        card("Held input", raw(events[-1])),
        facts("Before repair", d["held"])
        + facts(
            "CloudWatch receive counts",
            {str(i + 1): x["receive"] for i, x in enumerate(d["failures"])},
        ),
    ),
)
page(
    "Redrive",
    "Return to the source queue",
    "A repair marker restores the missing mapping for the exercise. SQS moves the event back to its source.",
    pair(
        facts("Move task", d["moved"])
        + facts("Final depth · visible and in flight", d["queues"]),
        card("Recovered result", raw(rows[-1])),
    ),
)
actions = {
    "DUPLICATE": "Compare invoice references before approving a reversal.",
    "TIMING": "Check the settlement date against the reporting cutoff.",
    "OTHER": "Read the note and check the supporting documents.",
    "REVIEW": "Request a manual classification.",
}
for j, r in enumerate(rows[:3]):
    page(
        "Case " + str(j + 1),
        r["id"] + " · " + r["label"],
        "Nova Micro returns a label. A local lookup suggests a review step. The ledger stays unchanged.",
        pair(
            card("ERP note", e(events[j]["note"]))
            + facts(
                "Amounts in cents",
                {k: events[j][k] for k in ["expected", "posted", "delta"]},
            )
            + card("Review step", actions[r["label"]]),
            card("Stored result", raw(r)),
        ),
    )
page(
    "Label mix",
    "Review workload",
    "Counts describe this synthetic batch. No financial decision is automated.",
    table(
        "Label|Count|Next review step",
        [[k, n, actions[k]] for k, n in Counter(r["label"] for r in rows).items()],
    )
    + card(
        "Scope",
        "Only the note is supplied as user content. Amounts and journal IDs stay outside the model prompt.",
    ),
)
page(
    "Token usage",
    "Inference accounting",
    "These totals cover the 30 stored classifications. Network probes and any repeated attempts are outside this view.",
    facts(
        "Total tokens",
        {"Stored rows": len(rows), "Tokens": sum(r["tokens"] for r in rows)},
    )
    + table(
        "Journal|Model request|Tokens",
        [[r["id"], r["request"], r["tokens"]] for r in rows[:6]],
    ),
)
page(
    "Latency",
    "Where did the time go?",
    "The model timer covers a successful Converse call. The full interval includes the time spent waiting for repair.",
    table(
        "Interval|Min|Median|Max",
        [
            [label, *summary(key).values()]
            for key, label in [
                ("parse_us", "Parse (µs)"),
                ("queue_ms", "Queue to worker (ms)"),
                ("model_ms", "Model call (ms)"),
            ]
        ],
    )
    + card(
        "Event to result · first three and recovered",
        bars([(r["id"], r["finish"] - r["sent"]) for r in rows[:3] + rows[-1:]]),
    ),
)
page(
    "CloudWatch",
    "Correlate worker output",
    "Compare the application ID with the Bedrock request ID. Log counts can lag behind the database.",
    facts("Log events", {"Classified": d["logged"], "Held": len(d["failures"])})
    + table(
        "Journal|Model request|Elapsed ms",
        [[r["id"], r["request"], r["finish"] - r["sent"]] for r in rows[:7]],
    ),
)
page(
    "X-Ray",
    "Sampled Lambda traces",
    "Trace sampling varies. Journal IDs correlate asynchronous stages independently of trace sampling.",
    facts(
        "Trace lookup",
        {"Returned traces": len(d["traces"]), "Worker results": len(rows)},
    )
    + table(
        "Trace ID|Duration (ms)|Segment origins",
        [[r["id"], r["ms"], ", ".join(r["services"])] for r in d["traces"][:6]],
    ),
)
page(
    "Reconciliation",
    "Close the batch",
    "Match each submitted journal to a result and inspect the final queue counts before removing resources.",
    facts(
        "Coverage",
        {
            "Accepted": len(events),
            "Unique results": len(set(r["id"] for r in rows)),
            "Missing IDs": len(
                set(r["id"] for r in events) - set(r["id"] for r in rows)
            ),
            "Recovered journal": rows[-1]["id"],
        },
    )
    + facts("Queue snapshot · visible and in flight", d["queues"])
    + card(
        "Next step",
        "Save this offline report and delete the stack from the original CloudShell directory.",
    ),
)
Path("legacybridge.html").write_text(
    Path("viewer.html")
    .read_text()
    .replace("<!--nav-->", "".join(nav))
    .replace("<!--body-->", "".join(pages))
)
