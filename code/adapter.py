"""Strict, intentionally small SOAP 1.1 contract for synthetic events."""

import json, time, re, xml.etree.ElementTree as ET

NS = "{http://schemas.xmlsoap.org/soap/envelope/}"


def parse(xml):
    if not isinstance(xml, str) or len(xml) > 4096 or "<!" in xml:
        raise ValueError
    root = ET.fromstring(xml)
    if (
        root.tag != NS + "Envelope"
        or len(root) != 1
        or root[0].tag != NS + "Body"
        or len(root[0]) != 1
    ):
        raise ValueError
    obj = root[0][0]
    if (
        obj.tag != "Variance"
        or [x.tag for x in obj] != ["Id", "Expected", "Posted", "Note"]
        or any(
            x.attrib or len(x)
            for x in root.iter()
            if x.tag not in (NS + "Envelope", NS + "Body", "Variance")
        )
    ):
        raise ValueError
    i, a, b, n = [(x.text or "").strip() for x in obj]
    if (
        not re.fullmatch(r"JV-[a-f0-9]{6}-[0-9]{2}", i)
        or not all(re.fullmatch("[0-9]{1,8}", v) for v in (a, b))
        or not 3 <= len(n) <= 160
    ):
        raise ValueError
    return dict(id=i, expected=int(a), posted=int(b), delta=int(b) - int(a), note=n)


def handler(event, ctx):
    import boto3, os

    start = time.monotonic()
    try:
        d = parse(event["xml"])
    except (KeyError, ValueError, ET.ParseError):
        return dict(status=400)
    d.update(
        test=event.get("test", "normal"),
        parse_us=int((time.monotonic() - start) * 1e6),
        sent=int(time.time() * 1000),
    )
    result = boto3.client("events").put_events(
        Entries=[
            dict(
                EventBusName=os.environ["BUS"],
                Source="legacy.erp",
                DetailType="Variance",
                Detail=json.dumps(d),
            )
        ]
    )
    if result["FailedEntryCount"]:
        return dict(status=503)
    print(json.dumps(dict(id=d["id"], parse_us=d["parse_us"])))
    return dict(status=202, event=result["Entries"][0]["EventId"], detail=d)
