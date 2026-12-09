# Development Log

## 2026-12-06 16:00:46 CST — Start

Goal: define and test the 512-byte index format, implement `create`, and add block and B-tree node serialization helpers. I will stop before implementing insert or search.

## 2026-12-06 16:02:21 CST — End

Implemented `create`, single-block read/write helpers, and one-node encoding/decoding with unsigned big-endian fields. All five unit tests passed, covering exact header bytes and size, overwrite refusal with unchanged data, block I/O, incomplete-block errors, and node layout/round-tripping; compilation and whitespace checks also passed. Next: design and implement insert and search in a later session, including B-tree split behavior and its tests.

## 2026-12-07 14:46:42 CST — Start

Goal: implement validated `insert` and `search` commands for the degree-10 on-disk B-tree, including root and internal splits, parent-link updates, persistence tests, and the three-node memory limit. I will stop before `load`, `print`, or `extract`.

## 2026-12-07 14:50:34 CST — End

Implemented `insert` and `search` with top-down root, leaf, and non-root internal splits; header allocation and moved-child parent IDs stay synchronized while at most three nodes are live. All 12 unit tests passed, including the five original tests, split structure, separate CLI persistence, errors, and uint64 boundaries; a 1,000-key randomized stress check and compilation/whitespace checks also passed. The assignment files did not specify duplicate handling, so duplicates are rejected without changing the index. No known defects remain in this scope; `load`, `print`, and `extract` are intentionally next-session work.

## 2026-12-08 12:20:11 CST — Start

Goal: finish and test `load`, `print`, and `extract`, sharing a streaming in-order traversal that preserves the three-node limit and includes promoted keys. I will verify all six commands across separate processes and will not create the submission ZIP.

## 2026-12-08 12:24:17 CST — End

Implemented streaming `load`, sorted `print`, and exclusive-create `extract`; print and extract share an in-order traversal that stores only block IDs and positions and releases each node before descent or output. All 19 tests passed across all six CLI commands, including a 400-row split-producing CSV, promoted keys, extract/reload, empty and malformed inputs, duplicates, overwrite refusal, and uint64 limits; compilation and whitespace checks passed. With no instructor `testing.sh` or reference implementation in the repository, exact instructor compatibility remains unverified, so print uses documented `key,value` lines. No submission ZIP was created.

## 2026-12-09 17:47:12 CST — Start

Plan: perform the final submission audit by verifying all six CLI commands, persistence and split structure, exact block encoding, the three-node lifetime limit, tracked-file and Git integrity, and a fresh full-repository ZIP through extraction and retesting. I will fix only confirmed defects and will not submit the archive.

## 2026-12-09 17:49:09 CST — End

The 19-test suite and a separate-process audit of all six commands passed. A 45-node tree retained searchable promoted keys and correct parent IDs; binary sizes and byte order matched the specification; dynamic lifetime tracking measured a three-node insertion peak, one traversal node during reads, and zero nodes live at yields. Source, tests, and devlog are tracked, and `git fsck --full` passed. No defect required a fix. Instructor `testing.sh` and the C reference were unavailable, so exact instructor formatting and compatibility remain unverified; the archive still needs to be built and verified after this entry is committed and pushed.
