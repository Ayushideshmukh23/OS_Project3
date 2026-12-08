import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import project3


PROJECT_SCRIPT = Path(__file__).with_name("project3.py")


def run_cli(*arguments):
    return subprocess.run(
        [sys.executable, str(PROJECT_SCRIPT), *map(str, arguments)],
        capture_output=True,
        text=True,
        check=False,
    )


class CreateIndexTests(unittest.TestCase):
    def test_create_writes_exact_header_and_one_block(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "new.idx"

            result = subprocess.run(
                [sys.executable, str(PROJECT_SCRIPT), "create", str(index_path)],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            contents = index_path.read_bytes()
            expected_prefix = (
                b"4348PRJ3" + (0).to_bytes(8, "big") + (1).to_bytes(8, "big")
            )
            self.assertEqual(len(contents), 512)
            self.assertEqual(contents[:24], expected_prefix)
            self.assertEqual(contents[24:], bytes(488))

    def test_create_refuses_to_overwrite_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "existing.idx"
            original = b"keep this data unchanged"
            index_path.write_bytes(original)

            result = subprocess.run(
                [sys.executable, str(PROJECT_SCRIPT), "create", str(index_path)],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("already exists", result.stderr)
            self.assertEqual(index_path.read_bytes(), original)


class BlockTests(unittest.TestCase):
    def test_read_and_write_one_block_by_id(self):
        block = bytes(range(256)) * 2
        with tempfile.TemporaryFile() as index_file:
            project3.write_block(index_file, 2, block)
            self.assertEqual(project3.read_block(index_file, 2), block)
            self.assertEqual(index_file.seek(0, 2), 3 * project3.BLOCK_SIZE)

    def test_rejects_partial_blocks(self):
        with tempfile.TemporaryFile() as index_file:
            with self.assertRaises(ValueError):
                project3.write_block(index_file, 0, b"short")
            with self.assertRaises(ValueError):
                project3.read_block(index_file, 0)


class NodeEncodingTests(unittest.TestCase):
    def test_node_round_trip_and_layout(self):
        node = project3.BTreeNode(
            block_id=7,
            parent_id=3,
            key_count=2,
            keys=(11, 29) + (0,) * 17,
            values=(101, 202) + (0,) * 17,
            children=(4, 5, 6) + (0,) * 17,
        )

        encoded = project3.encode_node(node)

        self.assertEqual(len(encoded), 512)
        expected_fields = (
            (7, 3, 2)
            + tuple(node.keys)
            + tuple(node.values)
            + tuple(node.children)
        )
        expected_prefix = b"".join(value.to_bytes(8, "big") for value in expected_fields)
        self.assertEqual(encoded[:488], expected_prefix)
        self.assertEqual(encoded[488:], bytes(24))
        self.assertEqual(project3.decode_node(encoded), node)


class InsertSearchTests(unittest.TestCase):
    def test_empty_tree_and_missing_key_search(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "index.bin"
            project3.create_index(index_path)

            empty_result = run_cli("search", index_path, 10)
            self.assertEqual(empty_result.returncode, 1)
            self.assertIn("not found", empty_result.stdout)

            project3.insert_index(index_path, 10, 100)
            missing_result = run_cli("search", index_path, 11)
            self.assertEqual(missing_result.returncode, 1)
            self.assertIn("not found", missing_result.stdout)

    def test_root_split_and_promoted_key_search(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "index.bin"
            project3.create_index(index_path)
            for key in range(20):
                project3.insert_index(index_path, key, key + 1000)

            with index_path.open("rb") as index_file:
                root_id, next_id = project3._read_header(index_file)
                root = project3._read_node(index_file, root_id)
                self.assertEqual(root.key_count, 1)
                self.assertEqual(root.keys[0], 9)
                self.assertEqual(next_id, 4)
                left = project3._read_node(index_file, root.children[0])
                right = project3._read_node(index_file, root.children[1])
                self.assertEqual(left.parent_id, root_id)
                self.assertEqual(right.parent_id, root_id)

            self.assertEqual(project3.search_index(index_path, 9), (9, 1009))
            self.assertEqual(project3.search_index(index_path, 19), (19, 1019))

    def test_non_root_internal_split_updates_moved_children(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "index.bin"
            project3.create_index(index_path)
            for key in range(400):
                project3.insert_index(index_path, key, key * 7)

            with index_path.open("rb") as index_file:
                root_id, _ = project3._read_header(index_file)
                root = project3._read_node(index_file, root_id)
                self.assertGreaterEqual(root.key_count, 2)
                promoted_keys = tuple(root.keys[: root.key_count])
                internal_ids = tuple(root.children[: root.key_count + 1])
                del root

                for internal_id in internal_ids:
                    internal = project3._read_node(index_file, internal_id)
                    self.assertNotEqual(internal.children[0], 0)
                    child_ids = tuple(
                        internal.children[: internal.key_count + 1]
                    )
                    del internal
                    for child_id in child_ids:
                        child = project3._read_node(index_file, child_id)
                        self.assertEqual(child.parent_id, internal_id)
                        del child

            for key in promoted_keys:
                self.assertEqual(project3.search_index(index_path, key), (key, key * 7))
            self.assertEqual(project3.search_index(index_path, 399), (399, 2793))

    def test_data_persists_across_cli_invocations(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "index.bin"
            self.assertEqual(run_cli("create", index_path).returncode, 0)
            for key in range(20):
                result = run_cli("insert", index_path, key, key + 500)
                self.assertEqual(result.returncode, 0, result.stderr)

            promoted = run_cli("search", index_path, 9)
            last = run_cli("search", index_path, 19)
            self.assertEqual(promoted.returncode, 0, promoted.stderr)
            self.assertEqual(promoted.stdout.strip(), "9 509")
            self.assertEqual(last.returncode, 0, last.stderr)
            self.assertEqual(last.stdout.strip(), "19 519")

    def test_duplicate_key_is_rejected_without_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "index.bin"
            project3.create_index(index_path)
            project3.insert_index(index_path, 7, 70)
            before = index_path.read_bytes()

            result = run_cli("insert", index_path, 7, 700)

            self.assertEqual(result.returncode, 1)
            self.assertIn("already exists", result.stderr)
            self.assertEqual(index_path.read_bytes(), before)

    def test_unsigned_64_bit_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "index.bin"
            maximum = (1 << 64) - 1
            self.assertEqual(run_cli("create", index_path).returncode, 0)
            self.assertEqual(run_cli("insert", index_path, 0, maximum).returncode, 0)
            self.assertEqual(run_cli("insert", index_path, maximum, 0).returncode, 0)

            low = run_cli("search", index_path, 0)
            high = run_cli("search", index_path, maximum)
            self.assertEqual(low.returncode, 0, low.stderr)
            self.assertEqual(high.returncode, 0, high.stderr)
            self.assertEqual(low.stdout.strip(), f"0 {maximum}")
            self.assertEqual(high.stdout.strip(), f"{maximum} 0")

    def test_invalid_arguments_and_invalid_indexes(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            index_path = directory_path / "index.bin"
            project3.create_index(index_path)

            for arguments in (
                ("insert", index_path, -1, 0),
                ("insert", index_path, 0, 1 << 64),
                ("search", index_path, "not-a-number"),
                ("insert", index_path, 1),
            ):
                result = run_cli(*arguments)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error", result.stderr.lower())

            missing = run_cli("search", directory_path / "missing.bin", 1)
            self.assertEqual(missing.returncode, 1)
            self.assertIn("error", missing.stderr.lower())

            invalid_path = directory_path / "invalid.bin"
            invalid_path.write_bytes(b"not an index")
            invalid = run_cli("insert", invalid_path, 1, 2)
            self.assertEqual(invalid.returncode, 1)
            self.assertIn("invalid index", invalid.stderr.lower())


class LoadPrintExtractTests(unittest.TestCase):
    def test_split_load_print_extract_and_reload_across_cli_invocations(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            index_path = directory_path / "loaded.bin"
            input_path = directory_path / "input.csv"
            output_path = directory_path / "output.csv"
            reloaded_path = directory_path / "reloaded.bin"
            keys = list(range(400))
            out_of_order = keys[::2] + keys[1::2]
            input_path.write_text(
                "".join(f"{key},{key * 11}\n" for key in out_of_order),
                encoding="utf-8",
            )
            expected_lines = [f"{key},{key * 11}" for key in keys]

            self.assertEqual(run_cli("create", index_path).returncode, 0)
            loaded = run_cli("load", index_path, input_path)
            self.assertEqual(loaded.returncode, 0, loaded.stderr)

            printed = run_cli("print", index_path)
            self.assertEqual(printed.returncode, 0, printed.stderr)
            self.assertEqual(printed.stdout.splitlines(), expected_lines)
            with index_path.open("rb") as index_file:
                root_id, _ = project3._read_header(index_file)
                root = project3._read_node(index_file, root_id)
                promoted_keys = tuple(root.keys[: root.key_count])
                self.assertGreaterEqual(root.key_count, 1)
            for key in promoted_keys:
                self.assertEqual(printed.stdout.splitlines().count(f"{key},{key * 11}"), 1)
            promoted = run_cli("search", index_path, 9)
            self.assertEqual(promoted.returncode, 0, promoted.stderr)
            self.assertEqual(promoted.stdout.strip(), "9 99")

            extracted = run_cli("extract", index_path, output_path)
            self.assertEqual(extracted.returncode, 0, extracted.stderr)
            self.assertEqual(output_path.read_text(encoding="utf-8").splitlines(), expected_lines)

            self.assertEqual(run_cli("create", reloaded_path).returncode, 0)
            reloaded = run_cli("load", reloaded_path, output_path)
            self.assertEqual(reloaded.returncode, 0, reloaded.stderr)
            reprinted = run_cli("print", reloaded_path)
            self.assertEqual(reprinted.returncode, 0, reprinted.stderr)
            self.assertEqual(reprinted.stdout.splitlines(), expected_lines)

    def test_empty_tree_and_empty_input(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            index_path = directory_path / "empty.bin"
            input_path = directory_path / "empty-input.csv"
            output_path = directory_path / "empty-output.csv"
            input_path.write_text("", encoding="utf-8")

            self.assertEqual(run_cli("create", index_path).returncode, 0)
            loaded = run_cli("load", index_path, input_path)
            printed = run_cli("print", index_path)
            extracted = run_cli("extract", index_path, output_path)

            self.assertEqual(loaded.returncode, 0, loaded.stderr)
            self.assertEqual(printed.returncode, 0, printed.stderr)
            self.assertEqual(printed.stdout, "")
            self.assertEqual(extracted.returncode, 0, extracted.stderr)
            self.assertEqual(output_path.read_bytes(), b"")

    def test_load_reports_missing_and_malformed_inputs(self):
        malformed_rows = (
            "1\n",
            "1,2,3\n",
            "-1,2\n",
            "1,-2\n",
            "one,2\n",
            f"{1 << 64},2\n",
            f"1,{1 << 64}\n",
            "1,\n",
            '"1,2\n',
        )
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            missing_index = directory_path / "missing-index.bin"
            missing_csv = directory_path / "missing.csv"

            no_index = run_cli("load", missing_index, missing_csv)
            self.assertEqual(no_index.returncode, 1)
            self.assertIn("error", no_index.stderr.lower())

            for case_number, row in enumerate(malformed_rows):
                index_path = directory_path / f"index-{case_number}.bin"
                input_path = directory_path / f"input-{case_number}.csv"
                self.assertEqual(run_cli("create", index_path).returncode, 0)
                input_path.write_text(row, encoding="utf-8")
                result = run_cli("load", index_path, input_path)
                self.assertEqual(result.returncode, 1, row)
                self.assertIn("error", result.stderr.lower())

            valid_index = directory_path / "valid.bin"
            self.assertEqual(run_cli("create", valid_index).returncode, 0)
            missing_input = run_cli("load", valid_index, missing_csv)
            self.assertEqual(missing_input.returncode, 1)
            self.assertIn("error", missing_input.stderr.lower())

            invalid_utf8 = directory_path / "invalid-utf8.csv"
            invalid_utf8.write_bytes(b"1,2\n\xff")
            invalid_encoding = run_cli("load", valid_index, invalid_utf8)
            self.assertEqual(invalid_encoding.returncode, 1)
            self.assertIn("error", invalid_encoding.stderr.lower())

    def test_load_accepts_unsigned_64_bit_boundaries_in_both_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            index_path = directory_path / "index.bin"
            input_path = directory_path / "boundaries.csv"
            maximum = (1 << 64) - 1
            input_path.write_text(f"0,{maximum}\n{maximum},0\n", encoding="utf-8")

            self.assertEqual(run_cli("create", index_path).returncode, 0)
            loaded = run_cli("load", index_path, input_path)
            printed = run_cli("print", index_path)

            self.assertEqual(loaded.returncode, 0, loaded.stderr)
            self.assertEqual(printed.returncode, 0, printed.stderr)
            self.assertEqual(
                printed.stdout.splitlines(), [f"0,{maximum}", f"{maximum},0"]
            )

    def test_load_duplicate_matches_insert_behavior(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            index_path = directory_path / "index.bin"
            input_path = directory_path / "duplicate.csv"
            self.assertEqual(run_cli("create", index_path).returncode, 0)
            self.assertEqual(run_cli("insert", index_path, 5, 50).returncode, 0)
            input_path.write_text("5,500\n", encoding="utf-8")
            before = index_path.read_bytes()

            result = run_cli("load", index_path, input_path)

            self.assertEqual(result.returncode, 1)
            self.assertIn("already exists", result.stderr)
            self.assertEqual(index_path.read_bytes(), before)

    def test_extract_refuses_to_overwrite_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            index_path = directory_path / "index.bin"
            output_path = directory_path / "existing.csv"
            original = b"do not replace\n"
            self.assertEqual(run_cli("create", index_path).returncode, 0)
            self.assertEqual(run_cli("insert", index_path, 1, 10).returncode, 0)
            output_path.write_bytes(original)

            result = run_cli("extract", index_path, output_path)

            self.assertEqual(result.returncode, 1)
            self.assertIn("already exists", result.stderr)
            self.assertEqual(output_path.read_bytes(), original)

    def test_print_and_extract_report_missing_or_invalid_indexes(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            missing_path = directory_path / "missing.bin"
            output_path = directory_path / "should-not-exist.csv"

            printed = run_cli("print", missing_path)
            extracted = run_cli("extract", missing_path, output_path)
            self.assertEqual(printed.returncode, 1)
            self.assertIn("error", printed.stderr.lower())
            self.assertEqual(extracted.returncode, 1)
            self.assertIn("error", extracted.stderr.lower())
            self.assertFalse(output_path.exists())

            invalid_path = directory_path / "invalid.bin"
            invalid_path.write_bytes(b"bad index")
            invalid = run_cli("print", invalid_path)
            self.assertEqual(invalid.returncode, 1)
            self.assertIn("invalid index", invalid.stderr.lower())


if __name__ == "__main__":
    unittest.main()
