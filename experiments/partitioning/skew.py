"""Create the 90/10 layout once in a fresh, isolated 10K lab volume."""

import json
from pathlib import Path

import pyarrow.parquet as pq

from chess_lakehouse.optimized.storage import (
    FRAME_SCHEMA,
    atomic_json,
    file_lock,
    verify_file,
    write_parquet,
)


def reshape(root):
    (path,) = (root / "framed").glob("*/manifest.json")
    with file_lock(path.parent / ".lock"):
        manifest = json.loads(path.read_text())
        shards = manifest["shards"]
        if (
            not manifest["complete"]
            or len(shards) != 10
            or sum(s["rows"] for s in shards) != 10000
            or any((root / "runs-v2").glob("*"))
            or "lab_layout" in manifest
        ):
            raise ValueError("Expected ten freshly prepared shards in an unused lab project")

        # Keep the original files and manifest. Switch only after checking all five pairs.
        out = path.parent / "skew90"
        out.mkdir()
        atomic_json(out / "original.json", manifest)
        new = []
        for i in range(0, 10, 2):
            rows = []
            for shard in shards[i : i + 2]:
                source = verify_file(shard, FRAME_SCHEMA)
                rows.extend(pq.ParquetFile(source).read().to_pylist())
            split = round(len(rows) * 0.9)
            check = []
            for part in (rows[:split], rows[split:]):
                index = len(new)
                item = write_parquet(out / f"part-{index:06d}.parquet", [part], FRAME_SCHEMA)
                item.update(
                    shard_id=index,
                    first_record=part[0]["record_number"],
                    last_record=part[-1]["record_number"],
                )
                target = verify_file(item, FRAME_SCHEMA)
                check.extend(pq.ParquetFile(target).read().to_pylist())
                new.append(item)
            if check != rows:
                raise ValueError(f"Records changed in batch {i // 2}")

        manifest.update(shards=new, lab_layout="90/10 within each original shard pair")
        atomic_json(path, manifest)
        return [entry["rows"] for entry in new]


if __name__ == "__main__":
    print(reshape(Path("/data")))
