"""Offline v1 UART codec. No port access or board programming."""
from functools import reduce
from operator import xor
from struct import pack
from typing import Any


def frame(command: int, sequence: int, payload: bytes = b"") -> bytes:
    if len(payload) > 12:
        raise ValueError("Payload exceeds 12 bytes")
    body = bytes([0xa5,1,12,command,sequence]) + payload.ljust(12,b"\0")
    return body + bytes([reduce(xor,body)])


def decode(data: bytes, command: int, sequence: int) -> bytes:
    if len(data) != 18 or data[:5] != bytes([0xa5,1,12,command,sequence]) or reduce(xor,data):
        raise ValueError(f"Invalid or rejected frame {data.hex()}")
    return data[5:17]


def encode_batch(source: dict[str,Any]) -> list[bytes]:
    if source["schema_version"] != 1 or source["signedness"] not in ("signed","unsigned"):
        raise ValueError("Expected schema v1 and declared signedness")
    signed = source["signedness"] == "signed"
    ops = source["operations"]
    if not 1 <= len(ops) <= 16:
        raise ValueError("One batch holds 1 to 16 requests")
    tags: set[int] = set()
    result: list[bytes] = []
    for seq,op in enumerate(ops,1):
        action = ("mac","read","clear").index(op["op"])
        thread,slot,tag = op["thread"],op["acc"],op["tag"]
        if not (0 <= thread < 8 and 0 <= slot < 4 and 0 <= tag <= 65535) or tag in tags:
            raise ValueError("Invalid context or tag")
        tags.add(tag)
        a,b = (op["a"],op["b"]) if not action else (0,0)
        payload = pack("<iiBBH" if signed else "<IIBBH",a,b,thread*4+slot,
                       action | signed << 2,tag)
        result.append(frame(1,seq,payload))
    return result
