"""Limits how many questions one IP address can ask, so strangers cannot run up the AWS bill."""

import os
import time
from typing import Any

FREE_QUESTIONS = 5
BLOCK_SECONDS = 24 * 60 * 60

_CLIENT: Any = None


def _dynamodb() -> Any:
    global _CLIENT
    if _CLIENT is None:
        import boto3
        from botocore.config import Config

        _CLIENT = boto3.client("dynamodb", config=Config(connect_timeout=2, read_timeout=2, retries={"total_max_attempts": 2}))
    return _CLIENT


def blocked_seconds(event: dict[str, Any], now: int | None = None) -> int:
    """
    Counts this question and returns how long its sender must wait, or 0 if it may be answered.

    An address gets 5 questions in 24 hours. Asking a sixth blocks it for 24 hours from then.
    Off unless VISITOR_LIMIT_TABLE is set. Addresses in UNLIMITED_IPS are never counted.
    """
    table = os.environ.get("VISITOR_LIMIT_TABLE")
    if not table:
        return 0
    # Set by API Gateway from the connection. X-Forwarded-For is not used: a caller can put anything in it
    ip = event["requestContext"]["http"]["sourceIp"]
    if ip in {allowed.strip() for allowed in os.environ.get("UNLIMITED_IPS", "").split(",")}:
        return 0

    now = int(time.time()) if now is None else now
    until = {"N": str(now + BLOCK_SECONDS)}
    db = _dynamodb()
    key = {"source_ip": {"S": ip}}
    try:
        item = db.update_item(
            TableName=table,
            Key=key,
            UpdateExpression="SET expires_at = if_not_exists(expires_at, :until) ADD questions :one",
            ConditionExpression="attribute_not_exists(source_ip) OR expires_at > :now",
            ExpressionAttributeValues={":until": until, ":one": {"N": "1"}, ":now": {"N": str(now)}},
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except db.exceptions.ConditionalCheckFailedException:  # the 24 hours are over: start again
        db.put_item(TableName=table, Item={**key, "questions": {"N": "1"}, "expires_at": until})
        return 0

    asked = int(item["questions"]["N"])
    if asked <= FREE_QUESTIONS:
        return 0
    if asked == FREE_QUESTIONS + 1:
        db.update_item(
            TableName=table, Key=key, UpdateExpression="SET expires_at = :until",
            ExpressionAttributeValues={":until": until},
        )
        return BLOCK_SECONDS
    return int(item["expires_at"]["N"]) - now
