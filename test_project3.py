import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import project3


PROJECT_SCRIPT = Path(__file__).with_name("project3.py")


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


if __name__ == "__main__":
    unittest.main()
