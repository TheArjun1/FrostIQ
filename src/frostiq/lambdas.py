"""AWS Lambda entry points. boto3 ships with the Lambda Python runtime."""
import functools
import json
import os

from . import api
from .service import Service
from .store import DynamoStore


@functools.lru_cache(maxsize=1)
def get_service():
    import boto3
    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return Service(DynamoStore(table))


def ingest(event, context):
    """Invoked by the IoT rule. Raising makes Lambda retry, then dead-letter."""
    payload = dict(event)
    topic_device_id = payload.pop("topic_device_id", "")
    cloud_ms = payload.pop("cloud_ms", None)
    result = get_service().ingest(payload, topic_device_id=topic_device_id,
                                  received=cloud_ms / 1000 if cloud_ms else None)
    print(json.dumps({"device": topic_device_id, **result}))
    return result


def tick(event, context):
    """Every minute: offline detection and escalation."""
    service = get_service()
    service.tick()


def notify(event, context):
    """DynamoDB stream consumer: publish pending notifications to SNS."""
    import boto3
    sns = boto3.client("sns")

    def send(subject, message):
        sns.publish(TopicArn=os.environ["TOPIC_ARN"], Subject=subject, Message=message)

    for record in event["Records"]:
        key = record["dynamodb"]["Keys"]["sk"]["S"]
        result = get_service().deliver_notification(key, send)
        if result and result["status"] == "failed":
            raise RuntimeError(f"SNS publish failed for {key}")


def _user(event):
    claims = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims")
    if not claims:
        return None
    # HTTP API renders the groups claim as a string such as "[admin operator]".
    groups = str(claims.get("cognito:groups", "")).strip("[]").replace(",", " ").split()
    known = [g for g in groups if g in api.ROLES]
    if not known:
        return None
    return {"name": claims.get("username") or claims.get("cognito:username") or claims["sub"],
            "role": max(known, key=api.ROLES.get)}


def http(event, context):
    request = event["requestContext"]["http"]
    try:
        body = json.loads(event["body"]) if event.get("body") else None
    except ValueError:
        return {"statusCode": 400, "body": json.dumps({"error": "invalid JSON body"})}
    if request["method"] == "POST" and event["rawPath"] == "/api/readings":
        headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        status, content_type, payload = api.device_readings(
            get_service(), headers.get("x-device-key", ""), body)
        return {"statusCode": status, "headers": {"Content-Type": content_type},
                "body": json.dumps(payload)}
    status, content_type, payload = api.handle(
        get_service(), request["method"], event["rawPath"],
        event.get("queryStringParameters"), body, _user(event))
    return {"statusCode": status, "headers": {"Content-Type": content_type},
            "body": payload if isinstance(payload, str) else json.dumps(payload)}


def seed(event, context):
    """Invoke once after deployment to create demo shipments and devices."""
    get_service().seed()
    return {"seeded": True}
