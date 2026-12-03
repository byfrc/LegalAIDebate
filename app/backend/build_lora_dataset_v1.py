"""Export selected law conversations to a JSONL file for human review."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.conversation_store import list_reviewable_training_pairs  # noqa: E402


def export_dataset(db_path: Path, output_path: Path, min_rating: int = 4) -> int:
    if not 1 <= min_rating <= 5:
        raise ValueError("min_rating 必须在 1 到 5 之间")
    if not db_path.is_file():
        raise FileNotFoundError(f"数据库不存在：{db_path}")
    if output_path.exists():
        raise FileExistsError(f"输出文件已存在：{output_path}")
    rows = list_reviewable_training_pairs(db_path, min_rating=min_rating)
    output_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    count = 0
    descriptor = os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            for row in rows:
                question = (row["user_question"] or "").strip()
                answer = (row["assistant_answer"] or "").strip()
                if not question or len(answer) <= 30:
                    continue
                payload = {
                    "messages": [
                        {"role": "user", "content": question},
                        {"role": "assistant", "content": answer},
                    ],
                    "meta": {
                        "rating": row["rating"],
                        "subject": row["subject"],
                        "agent_mode": row["agent_mode"],
                        "conversation_id": row["conversation_id"],
                        "assistant_message_id": row["assistant_message_id"],
                        "model_used": row["model_used"],
                    },
                }
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
                count += 1
    except Exception:
        output_path.unlink(missing_ok=True)
        raise
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="导出已勾选且达标的法学训练样本")
    parser.add_argument("--db", type=Path, required=True, help="SQLite 路径")
    parser.add_argument("--output", type=Path, required=True, help="新的 JSONL 输出路径")
    parser.add_argument("--min-rating", type=int, default=4)
    args = parser.parse_args()
    count = export_dataset(args.db, args.output, args.min_rating)
    print(f"已导出 {count} 条待人工审核样本：{args.output}")


if __name__ == "__main__":
    main()
