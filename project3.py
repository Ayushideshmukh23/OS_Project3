#!/usr/bin/env python3
"""Create and access fixed-block Project 3 index files."""

from __future__ import annotations

import argparse
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Sequence


BLOCK_SIZE = 512
MAGIC = b"4348PRJ3"
MAX_KEYS = 19
MAX_CHILDREN = 20

HEADER_STRUCT = struct.Struct(">8sQQ")
NODE_STRUCT = struct.Struct(">" + "Q" * (3 + MAX_KEYS + MAX_KEYS + MAX_CHILDREN))


@dataclass(frozen=True)
class BTreeNode:
    """The on-disk fields for one B-tree node."""

    block_id: int
    parent_id: int
    key_count: int
    keys: Sequence[int]
    values: Sequence[int]
    children: Sequence[int]


def _check_uint64(value: int, field_name: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{field_name} must be an integer")
    if not 0 <= value < 1 << 64:
        raise ValueError(f"{field_name} must fit in an unsigned 8-byte integer")


def _check_array(values: Sequence[int], expected: int, field_name: str) -> None:
    if len(values) != expected:
        raise ValueError(f"{field_name} must contain exactly {expected} entries")
    for index, value in enumerate(values):
        _check_uint64(value, f"{field_name}[{index}]")


def encode_node(node: BTreeNode) -> bytes:
    """Encode one node into a padded 512-byte block."""

    _check_uint64(node.block_id, "block_id")
    _check_uint64(node.parent_id, "parent_id")
    _check_uint64(node.key_count, "key_count")
    if node.key_count > MAX_KEYS:
        raise ValueError(f"key_count cannot exceed {MAX_KEYS}")
    _check_array(node.keys, MAX_KEYS, "keys")
    _check_array(node.values, MAX_KEYS, "values")
    _check_array(node.children, MAX_CHILDREN, "children")

    fields = (
        node.block_id,
        node.parent_id,
        node.key_count,
        *node.keys,
        *node.values,
        *node.children,
    )
    encoded = NODE_STRUCT.pack(*fields)
    return encoded.ljust(BLOCK_SIZE, b"\0")


def decode_node(block: bytes) -> BTreeNode:
    """Decode one 512-byte block into a B-tree node."""

    if len(block) != BLOCK_SIZE:
        raise ValueError(f"node block must be exactly {BLOCK_SIZE} bytes")
    fields = NODE_STRUCT.unpack_from(block)
    keys_start = 3
    values_start = keys_start + MAX_KEYS
    children_start = values_start + MAX_KEYS
    return BTreeNode(
        block_id=fields[0],
        parent_id=fields[1],
        key_count=fields[2],
        keys=tuple(fields[keys_start:values_start]),
        values=tuple(fields[values_start:children_start]),
        children=tuple(fields[children_start:]),
    )


def _block_offset(block_id: int) -> int:
    _check_uint64(block_id, "block_id")
    return block_id * BLOCK_SIZE


def read_block(file: BinaryIO, block_id: int) -> bytes:
    """Read exactly one block from an open binary index file."""

    file.seek(_block_offset(block_id))
    block = file.read(BLOCK_SIZE)
    if len(block) != BLOCK_SIZE:
        raise ValueError(f"block {block_id} is missing or incomplete")
    return block


def write_block(file: BinaryIO, block_id: int, block: bytes) -> None:
    """Write exactly one block to an open binary index file."""

    if len(block) != BLOCK_SIZE:
        raise ValueError(f"block must be exactly {BLOCK_SIZE} bytes")
    file.seek(_block_offset(block_id))
    written = file.write(block)
    if written != BLOCK_SIZE:
        raise OSError(f"could not write complete block {block_id}")


def encode_header(root_block_id: int = 0, next_block_id: int = 1) -> bytes:
    """Encode the index header as one padded block."""

    _check_uint64(root_block_id, "root_block_id")
    _check_uint64(next_block_id, "next_block_id")
    return HEADER_STRUCT.pack(MAGIC, root_block_id, next_block_id).ljust(
        BLOCK_SIZE, b"\0"
    )


def create_index(path: os.PathLike[str] | str) -> None:
    """Create a new index without replacing any existing filesystem entry."""

    with open(path, "xb") as index_file:
        write_block(index_file, 0, encode_header())


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="project3.py")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create_parser = subparsers.add_parser("create", help="create a new index file")
    create_parser.add_argument("index_file", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "create":
        try:
            create_index(args.index_file)
        except FileExistsError:
            print(f"error: {args.index_file} already exists", file=sys.stderr)
            return 1
        except OSError as error:
            print(f"error: could not create {args.index_file}: {error}", file=sys.stderr)
            return 1
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
