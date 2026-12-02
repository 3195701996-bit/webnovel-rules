"""Causal reading records inside a manually selected, authenticated private backup."""

import base64
import json
import os
import re
from hashlib import sha256

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

LIMIT = 8 << 20
HEADER = b"WR-PRIVATE-READING-1\n"
DEVICE = re.compile(r"[0-9a-f]{32}")


class SyncError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def digest(value):
    return sha256(canonical(value)).hexdigest()


def new_secret():
    return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


def secret_key(token):
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise SyncError("请输入本人另一台设备上的完整备份密钥")
    raw = base64.urlsafe_b64decode(token + "=")
    if base64.urlsafe_b64encode(raw).decode().rstrip("=") != token:
        raise SyncError("备份密钥格式无效")
    return raw


def seal(data, token):
    nonce = os.urandom(12)
    body = canonical(data)
    if len(body) > LIMIT:
        raise SyncError("本书的阅读记录超过 8 MiB", 413)
    ciphertext = AESGCM(secret_key(token)).encrypt(nonce, body, HEADER)
    return HEADER.decode() + base64.b64encode(nonce + ciphertext).decode()


def unseal(raw, token):
    if (
        not isinstance(raw, str)
        or len(raw) > 12 << 20
        or not raw.startswith(HEADER.decode())
    ):
        raise SyncError("请选择本人的阅读记录备份文件")
    try:
        data = base64.b64decode(raw[len(HEADER) :], validate=True)
        if not 28 < len(data) <= LIMIT + 28:
            raise ValueError()
        decoded = AESGCM(secret_key(token)).decrypt(data[:12], data[12:], HEADER)
        bundle = json.loads(decoded)
        if (
            not isinstance(bundle["records"], dict)
            or not isinstance(bundle["title"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", bundle["edition"])
        ):
            raise ValueError()
        for entry in bundle["records"].values():
            if (
                set(entry) != {"clock", "value", "device"}
                or not isinstance(entry["device"], str)
                or not 0 < len(entry["device"]) <= 80
                or not entry["device"].isprintable()
                or not isinstance(entry["clock"], dict)
                or not entry["clock"]
                or any(
                    not DEVICE.fullmatch(k)
                    or type(v) is not int
                    or not 1 <= v <= 2**63 - 1
                    for k, v in entry["clock"].items()
                )
            ):
                raise ValueError()
        return bundle
    except (InvalidTag, TypeError, KeyError, ValueError, UnicodeError, RecursionError):
        raise SyncError(
            "无法用本机密钥验证这个文件，请核对本人的密钥和原文件", 409
        ) from None


def version(value, key):
    # A renamed chapter retains its portable cursor.
    if key == "position" and value is not None:
        return value["chapter"], value["value"]
    return value


def observed(ledger, local, identity, device):
    rows = dict(ledger)
    for key in local.keys() | ledger.keys():
        old = ledger.get(key, {})
        if version(local.get(key), key) != version(old.get("value"), key):
            clock = dict(old.get("clock", {}))
            clock[identity] = clock.get(identity, 0) + 1
            rows[key] = {"clock": clock, "value": local.get(key), "device": device}
    return rows


def includes(left, right):
    return all(left.get(k, 0) >= v for k, v in right.items())


def compare(local, incoming):
    actions = {}
    for key, item in incoming.items():
        current = local.get(key, {})
        mine, other = current.get("clock", {}), item["clock"]
        same = version(current.get("value"), key) == version(item["value"], key)
        if includes(mine, other):
            if mine == other and not same:
                raise SyncError("同一设备版本出现不同记录，请核对备份", 409)
            actions[key] = "old"
        elif same:
            actions[key] = "join"
        elif key == "position" or not includes(other, mine):
            actions[key] = "choose"
        else:
            actions[key] = "receive"
    return actions


def resolve(local, incoming, actions, choices, identity, device):
    if not isinstance(choices, dict) or any(
        actions.get(k) != "choose" or v not in ("local", "file")
        for k, v in choices.items()
    ):
        raise SyncError("处理方式与当前预览不符，请重新核对", 409)
    ledger, changes = dict(local), {}
    for key, action in actions.items():
        if action == "old" or action == "choose" and key not in choices:
            continue
        item = incoming[key]
        old = local.get(key, {})
        a, b = old.get("clock", {}), item["clock"]
        clock = {k: max(a.get(k, 0), b.get(k, 0)) for k in a.keys() | b.keys()}
        keep = choices.get(key) == "local"
        if keep or not includes(b, a) and action == "choose":
            clock[identity] = clock.get(identity, 0) + 1
        ledger[key] = {
            "value": old.get("value") if keep else item["value"],
            "clock": clock,
            "device": device if keep else item["device"],
        }
        if not keep and action != "join":
            changes[key] = item["value"]
    return ledger, changes
