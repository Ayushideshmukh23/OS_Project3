#!/usr/bin/env python3
"""Create and access fixed-block Project 3 index files."""

from __future__ import annotations

import argparse
import csv
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator, Sequence, TextIO


BLOCK_SIZE = 512
MAGIC = b"4348PRJ3"
MAX_KEYS = 19
MAX_CHILDREN = 20

HEADER_STRUCT = struct.Struct(">8sQQ")
NODE_STRUCT = struct.Struct(">" + "Q" * (3 + MAX_KEYS + MAX_KEYS + MAX_CHILDREN))


@dataclass
class BTreeNode:
    """The on-disk fields for one B-tree node."""

    block_id: int
    parent_id: int
    key_count: int
    keys: Sequence[int]
    values: Sequence[int]
    children: Sequence[int]


class IndexFormatError(ValueError):
    """Raised when a file is not a valid Project 3 index."""


class DuplicateKeyError(ValueError):
    """Raised when an insertion would duplicate an existing key."""


class CSVInputError(ValueError):
    """Raised when a load input row is malformed."""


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


def _read_header(index_file: BinaryIO) -> tuple[int, int]:
    try:
        block = read_block(index_file, 0)
    except ValueError as error:
        raise IndexFormatError("invalid index: missing or incomplete header") from error
    magic, root_block_id, next_block_id = HEADER_STRUCT.unpack_from(block)
    if magic != MAGIC or any(block[HEADER_STRUCT.size :]):
        raise IndexFormatError("invalid index: bad header")

    index_file.seek(0, os.SEEK_END)
    file_size = index_file.tell()
    if next_block_id < 1 or file_size != next_block_id * BLOCK_SIZE:
        raise IndexFormatError("invalid index: file size and next block ID disagree")
    if root_block_id != 0 and not 1 <= root_block_id < next_block_id:
        raise IndexFormatError("invalid index: root block ID is out of range")
    return root_block_id, next_block_id


def _write_header(index_file: BinaryIO, root_block_id: int, next_block_id: int) -> None:
    write_block(index_file, 0, encode_header(root_block_id, next_block_id))


def _active_pairs(node: BTreeNode) -> list[tuple[int, int]]:
    return list(zip(node.keys[: node.key_count], node.values[: node.key_count]))


def _active_children(node: BTreeNode) -> list[int]:
    if node.children[0] == 0:
        return []
    return list(node.children[: node.key_count + 1])


def _set_node_contents(
    node: BTreeNode,
    pairs: Sequence[tuple[int, int]],
    children: Sequence[int] = (),
) -> None:
    if len(pairs) > MAX_KEYS:
        raise ValueError(f"a node cannot contain more than {MAX_KEYS} keys")
    if children and len(children) != len(pairs) + 1:
        raise ValueError("an internal node must have one more child than key")
    node.key_count = len(pairs)
    node.keys = tuple(key for key, _ in pairs) + (0,) * (MAX_KEYS - len(pairs))
    node.values = tuple(value for _, value in pairs) + (0,) * (
        MAX_KEYS - len(pairs)
    )
    node.children = tuple(children) + (0,) * (MAX_CHILDREN - len(children))


def _new_node(
    block_id: int,
    parent_id: int,
    pairs: Sequence[tuple[int, int]],
    children: Sequence[int] = (),
) -> BTreeNode:
    node = BTreeNode(block_id, parent_id, 0, (), (), ())
    _set_node_contents(node, pairs, children)
    return node


def _read_node(index_file: BinaryIO, block_id: int) -> BTreeNode:
    if block_id == 0:
        raise IndexFormatError("invalid index: node points to the header block")
    try:
        block = read_block(index_file, block_id)
        if any(block[NODE_STRUCT.size :]):
            raise ValueError("nonzero node block padding")
        node = decode_node(block)
    except ValueError as error:
        raise IndexFormatError(f"invalid index: cannot read node {block_id}") from error
    if node.block_id != block_id or node.key_count > MAX_KEYS:
        raise IndexFormatError(f"invalid index: malformed node {block_id}")

    active_keys = tuple(node.keys[: node.key_count])
    if any(left >= right for left, right in zip(active_keys, active_keys[1:])):
        raise IndexFormatError(f"invalid index: unsorted keys in node {block_id}")
    if any(node.keys[node.key_count :]) or any(node.values[node.key_count :]):
        raise IndexFormatError(f"invalid index: nonzero node padding in node {block_id}")

    if node.children[0] == 0:
        if any(node.children):
            raise IndexFormatError(f"invalid index: malformed leaf node {block_id}")
    else:
        child_count = node.key_count + 1
        if any(child == 0 for child in node.children[:child_count]) or any(
            node.children[child_count:]
        ):
            raise IndexFormatError(f"invalid index: malformed children in node {block_id}")
    return node


def _write_node(index_file: BinaryIO, node: BTreeNode) -> None:
    write_block(index_file, node.block_id, encode_node(node))


def _find_position(node: BTreeNode, key: int) -> int:
    position = 0
    while position < node.key_count and node.keys[position] < key:
        position += 1
    return position


def _search_open(
    index_file: BinaryIO, root_block_id: int, key: int
) -> tuple[int, int] | None:
    block_id = root_block_id
    while block_id != 0:
        node = _read_node(index_file, block_id)
        position = _find_position(node, key)
        if position < node.key_count and node.keys[position] == key:
            return node.keys[position], node.values[position]
        if node.children[0] == 0:
            return None
        block_id = node.children[position]
        del node
    return None


def search_index(path: os.PathLike[str] | str, key: int) -> tuple[int, int] | None:
    """Find a key while loading only one node at a time."""

    _check_uint64(key, "key")
    with open(path, "rb") as index_file:
        root_block_id, _ = _read_header(index_file)
        return _search_open(index_file, root_block_id, key)


def _split_child(
    index_file: BinaryIO,
    parent: BTreeNode,
    child: BTreeNode,
    child_position: int,
    sibling_block_id: int,
) -> tuple[int, int]:
    """Split a full child while keeping no more than three nodes live."""

    if parent.key_count >= MAX_KEYS or child.key_count != MAX_KEYS:
        raise ValueError("split requires a non-full parent and full child")
    if parent.children[child_position] != child.block_id:
        raise IndexFormatError("invalid index: parent/child link mismatch")

    child_pairs = _active_pairs(child)
    child_children = _active_children(child)
    promoted_key, promoted_value = child_pairs[9]
    left_children = child_children[:10] if child_children else ()
    right_children = child_children[10:] if child_children else ()

    _set_node_contents(child, child_pairs[:9], left_children)
    sibling = _new_node(
        sibling_block_id, parent.block_id, child_pairs[10:], right_children
    )
    child.parent_id = parent.block_id

    parent_pairs = _active_pairs(parent)
    parent_children = _active_children(parent)
    parent_pairs.insert(child_position, (promoted_key, promoted_value))
    parent_children.insert(child_position + 1, sibling_block_id)
    _set_node_contents(parent, parent_pairs, parent_children)

    _write_node(index_file, child)
    _write_node(index_file, sibling)
    del sibling

    # Parent and left child remain live; each moved child is the third node.
    for moved_child_id in right_children:
        moved_child = _read_node(index_file, moved_child_id)
        moved_child.parent_id = sibling_block_id
        _write_node(index_file, moved_child)
        del moved_child

    _write_node(index_file, parent)
    return promoted_key, sibling_block_id


def insert_index(path: os.PathLike[str] | str, key: int, value: int) -> None:
    """Insert a unique key/value pair using top-down degree-10 B-tree splits."""

    _check_uint64(key, "key")
    _check_uint64(value, "value")
    with open(path, "r+b") as index_file:
        root_block_id, next_block_id = _read_header(index_file)

        # Assumption: duplicate keys are errors, and leave the index unchanged.
        if _search_open(index_file, root_block_id, key) is not None:
            raise DuplicateKeyError(f"key {key} already exists")

        if root_block_id == 0:
            root = _new_node(next_block_id, 0, [(key, value)])
            _write_node(index_file, root)
            _write_header(index_file, root.block_id, next_block_id + 1)
            return

        current = _read_node(index_file, root_block_id)
        if current.key_count == MAX_KEYS:
            new_root = _new_node(next_block_id, 0, [], [current.block_id])
            next_block_id += 1
            _, sibling_block_id = _split_child(
                index_file, new_root, current, 0, next_block_id
            )
            next_block_id += 1
            root_block_id = new_root.block_id
            _write_header(index_file, root_block_id, next_block_id)

            position = _find_position(new_root, key)
            if position == 1:
                next_node = _read_node(index_file, sibling_block_id)
            else:
                next_node = current
            if next_node is not current:
                del current
            del new_root
            current = next_node

        while current.children[0] != 0:
            position = _find_position(current, key)
            child = _read_node(index_file, current.children[position])
            if child.key_count == MAX_KEYS:
                promoted_key, sibling_block_id = _split_child(
                    index_file, current, child, position, next_block_id
                )
                next_block_id += 1
                _write_header(index_file, root_block_id, next_block_id)
                if key > promoted_key:
                    next_node = _read_node(index_file, sibling_block_id)
                    del child
                else:
                    next_node = child
            else:
                next_node = child
            del current
            current = next_node

        leaf_pairs = _active_pairs(current)
        leaf_pairs.insert(_find_position(current, key), (key, value))
        _set_node_contents(current, leaf_pairs)
        _write_node(index_file, current)


def _iter_pairs_open(
    index_file: BinaryIO, root_block_id: int
) -> Iterator[tuple[int, int]]:
    """Traverse in order using block ID/position frames instead of live ancestors."""

    if root_block_id == 0:
        return
    stack = [(root_block_id, 0)]
    while stack:
        block_id, position = stack.pop()
        node = _read_node(index_file, block_id)
        if node.children[0] == 0:
            if position >= node.key_count:
                del node
                continue
            pair = (node.keys[position], node.values[position])
            if position + 1 < node.key_count:
                stack.append((block_id, position + 1))
            del node
            yield pair
            continue

        # Internal-node positions alternate child, key, child, key, ... child.
        key_position, is_key = divmod(position, 2)
        if is_key:
            pair = (node.keys[key_position], node.values[key_position])
            stack.append((block_id, position + 1))
            del node
            yield pair
        else:
            child_block_id = node.children[key_position]
            if key_position < node.key_count:
                stack.append((block_id, position + 1))
            stack.append((child_block_id, 0))
            del node


def iter_index_pairs(path: os.PathLike[str] | str) -> Iterator[tuple[int, int]]:
    """Yield all stored pairs in ascending key order without caching nodes."""

    with open(path, "rb") as index_file:
        root_block_id, _ = _read_header(index_file)
        yield from _iter_pairs_open(index_file, root_block_id)


def print_index(path: os.PathLike[str] | str, output: TextIO = sys.stdout) -> None:
    """Print pairs as comma-separated key,value lines in ascending order."""

    for key, value in iter_index_pairs(path):
        print(f"{key},{value}", file=output)


def extract_index(
    index_path: os.PathLike[str] | str, output_path: os.PathLike[str] | str
) -> None:
    """Stream sorted pairs to a new headerless CSV file."""

    with open(index_path, "rb") as index_file:
        root_block_id, _ = _read_header(index_file)
        with open(output_path, "x", encoding="utf-8", newline="") as output_file:
            writer = csv.writer(output_file, lineterminator="\n")
            for pair in _iter_pairs_open(index_file, root_block_id):
                writer.writerow(pair)


def _parse_csv_uint64(text: str, row_number: int, field_name: str) -> int:
    if not text or any(character < "0" or character > "9" for character in text):
        raise CSVInputError(
            f"row {row_number}: {field_name} must be an unsigned base-10 integer"
        )
    value = int(text, 10)
    if value >= 1 << 64:
        raise CSVInputError(
            f"row {row_number}: {field_name} exceeds the unsigned 64-bit maximum"
        )
    return value


def load_index(
    index_path: os.PathLike[str] | str, input_path: os.PathLike[str] | str
) -> None:
    """Read and insert one validated key,value CSV row at a time."""

    # Validate even when the CSV is empty, then reuse insert_index for each row.
    with open(index_path, "rb") as index_file:
        _read_header(index_file)

    with open(input_path, "r", encoding="utf-8", newline="") as input_file:
        reader = csv.reader(input_file, strict=True)
        try:
            for row_number, row in enumerate(reader, start=1):
                if len(row) != 2:
                    raise CSVInputError(
                        f"row {row_number}: expected exactly two CSV fields"
                    )
                key = _parse_csv_uint64(row[0].strip(), row_number, "key")
                value = _parse_csv_uint64(row[1].strip(), row_number, "value")
                try:
                    insert_index(index_path, key, value)
                except DuplicateKeyError as error:
                    raise DuplicateKeyError(f"row {row_number}: {error}") from error
        except csv.Error as error:
            raise CSVInputError(f"malformed CSV near row {reader.line_num}: {error}") from error


def _uint64_argument(text: str) -> int:
    try:
        value = int(text, 10)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a base-10 integer") from error
    if not 0 <= value < 1 << 64:
        raise argparse.ArgumentTypeError("must be between 0 and 18446744073709551615")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="project3.py")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create_parser = subparsers.add_parser("create", help="create a new index file")
    create_parser.add_argument("index_file", type=Path)
    insert_parser = subparsers.add_parser("insert", help="insert a key/value pair")
    insert_parser.add_argument("index_file", type=Path)
    insert_parser.add_argument("key", type=_uint64_argument)
    insert_parser.add_argument("value", type=_uint64_argument)
    search_parser = subparsers.add_parser("search", help="search for a key")
    search_parser.add_argument("index_file", type=Path)
    search_parser.add_argument("key", type=_uint64_argument)
    load_parser = subparsers.add_parser("load", help="load key,value CSV rows")
    load_parser.add_argument("index_file", type=Path)
    load_parser.add_argument("input_csv", type=Path)
    print_parser = subparsers.add_parser("print", help="print all key,value pairs")
    print_parser.add_argument("index_file", type=Path)
    extract_parser = subparsers.add_parser(
        "extract", help="extract all pairs to a new CSV file"
    )
    extract_parser.add_argument("index_file", type=Path)
    extract_parser.add_argument("output_csv", type=Path)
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
    if args.command == "insert":
        try:
            insert_index(args.index_file, args.key, args.value)
        except (DuplicateKeyError, IndexFormatError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        return 0
    if args.command == "search":
        try:
            result = search_index(args.index_file, args.key)
        except (IndexFormatError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if result is None:
            print(f"key {args.key} not found")
            return 1
        print(f"{result[0]} {result[1]}")
        return 0
    if args.command == "load":
        try:
            load_index(args.index_file, args.input_csv)
        except (
            CSVInputError,
            DuplicateKeyError,
            IndexFormatError,
            OSError,
            UnicodeError,
        ) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        return 0
    if args.command == "print":
        try:
            print_index(args.index_file)
        except (IndexFormatError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        return 0
    if args.command == "extract":
        try:
            extract_index(args.index_file, args.output_csv)
        except FileExistsError:
            print(f"error: {args.output_csv} already exists", file=sys.stderr)
            return 1
        except (IndexFormatError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
