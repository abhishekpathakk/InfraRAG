"""The 5-question limit for visitors, against a small in-memory stand-in for the DynamoDB table."""

import json
import operator
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from src.lambda_handlers import ask, visitor_limit
from src.lambda_handlers.visitor_limit import BLOCK_SECONDS, blocked_seconds

VISITOR, OWNER = "198.51.100.7", "203.0.113.9"


def holds(condition: str, item: dict, values: dict) -> bool:
    """Whether DynamoDB would accept the condition. Knows only the forms that the limit uses."""
    signs = {">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le}
    for part in condition.split(" OR "):
        if missing := re.fullmatch(r"attribute_not_exists\((\w+)\)", part):
            if missing[1] not in item:
                return True
        else:
            name, sign, value = part.split()
            if name in item and signs[sign](int(item[name]["N"]), int(values[value]["N"])):
                return True
    return False


class FakeTable:
    class exceptions:
        class ConditionalCheckFailedException(Exception):
            pass

    def __init__(self):
        self.items = {}

    def update_item(self, Key, ExpressionAttributeValues, UpdateExpression, ConditionExpression=None, **_):
        ip, values = Key["source_ip"]["S"], ExpressionAttributeValues
        if ConditionExpression and not holds(ConditionExpression, self.items.get(ip, {}), values):
            raise self.exceptions.ConditionalCheckFailedException
        item = self.items.setdefault(ip, {**Key, "questions": {"N": "0"}})
        if "ADD" in UpdateExpression:
            item.setdefault("expires_at", values[":until"])
            item["questions"] = {"N": str(int(item["questions"]["N"]) + 1)}
        else:
            item["expires_at"] = values[":until"]
        return {"Attributes": dict(item)}

    def put_item(self, Item, **_):
        self.items[Item["source_ip"]["S"]] = Item


@pytest.fixture
def table(monkeypatch):
    monkeypatch.setenv("VISITOR_LIMIT_TABLE", "t")
    monkeypatch.setenv("UNLIMITED_IPS", f"192.0.2.1, {OWNER}")
    fake = FakeTable()
    monkeypatch.setattr(visitor_limit, "_CLIENT", fake)
    return fake


def _event(ip=VISITOR, **extra):
    return {"rawPath": "/ask", "body": '{"question": "q"}', "requestContext": {"http": {"sourceIp": ip}}, **extra}


def test_sixth_question_blocks_the_visitor_for_24_hours_from_then(table):
    assert [blocked_seconds(_event(), now=t) for t in range(5)] == [0] * 5
    assert blocked_seconds(_event(), now=1000) == BLOCK_SECONDS
    assert blocked_seconds(_event(), now=1000 + BLOCK_SECONDS - 1) == 1
    assert blocked_seconds(_event("198.51.100.8"), now=1000) == 0  # other visitors are not affected
    assert [blocked_seconds(_event(), now=1000 + BLOCK_SECONDS + t) for t in range(6)] == [0] * 5 + [BLOCK_SECONDS]


def test_listed_addresses_are_never_counted_and_a_header_cannot_fake_one(table):
    assert not any(blocked_seconds(_event(OWNER)) for _ in range(20))
    assert OWNER not in table.items
    faked = [blocked_seconds(_event(headers={"x-forwarded-for": OWNER})) for _ in range(6)]
    assert faked[-1] == BLOCK_SECONDS


def test_limit_is_off_without_a_table(monkeypatch):
    monkeypatch.delenv("VISITOR_LIMIT_TABLE", raising=False)
    assert blocked_seconds({}) == 0


def test_blocked_question_gets_429_and_never_reaches_the_search(table):
    table.items[VISITOR] = {"source_ip": {"S": VISITOR}, "questions": {"N": "6"}, "expires_at": {"N": "99999999999"}}
    with patch.object(ask, "get_cached_chain") as chain:
        response = ask.handler(_event(), None)
    assert response["statusCode"] == 429
    assert "5 questions" in json.loads(response["body"])["error"]
    chain.assert_not_called()


def test_question_is_not_answered_when_the_count_fails(table):
    with patch.object(ask, "get_cached_chain") as chain, patch.object(table, "update_item", side_effect=RuntimeError):
        assert ask.handler(_event(), None)["statusCode"] == 500
    chain.assert_not_called()


def test_terraform_and_code_use_the_same_names():
    main_tf = Path("terraform/main.tf").read_text(encoding="utf-8")
    for name in ("VISITOR_LIMIT_TABLE", "UNLIMITED_IPS", '"source_ip"', '"expires_at"', "dynamodb:UpdateItem", "dynamodb:PutItem"):
        assert name in main_tf
