from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.conversation_store import (
    add_message,
    create_conversation,
    init_db,
    save_message_feedback,
)
from build_lora_dataset_v1 import export_dataset


class StageFiveFeedbackTests(unittest.TestCase):
    def test_export_only_selected_high_rated_pairs_and_does_not_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "test.sqlite3"
            init_db(db)
            conversation = create_conversation(db, username="reviewer", subject="law")
            cid = conversation["conversation_id"]
            add_message(db, cid, "user", "第一问", username="reviewer")
            first = add_message(db, cid, "assistant", "第一条回答足够长，适合人工审核后进入训练样本列表；它还包含完整论证和待核实标记。", username="reviewer")
            save_message_feedback(db, first["message_id"], rating=5, feedback="仅内部审核", training_selected=True)
            add_message(db, cid, "user", "第二问", username="reviewer")
            low = add_message(db, cid, "assistant", "第二条低分回答也足够长，但不应导出到数据集。", username="reviewer")
            save_message_feedback(db, low["message_id"], rating=3, training_selected=True)
            add_message(db, cid, "user", "第三问", username="reviewer")
            unselected = add_message(db, cid, "assistant", "第三条未勾选回答也足够长，但不应导出到数据集。", username="reviewer")
            save_message_feedback(db, unselected["message_id"], rating=5, training_selected=False)
            output = root / "review" / "samples.jsonl"
            self.assertEqual(export_dataset(db, output), 1)
            rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(rows[0]["messages"][0]["content"], "第一问")
            self.assertEqual(rows[0]["meta"]["assistant_message_id"], first["message_id"])
            self.assertNotIn("仅内部审核", output.read_text(encoding="utf-8"))
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                export_dataset(db, output)
