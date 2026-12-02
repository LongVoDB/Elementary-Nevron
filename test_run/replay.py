"""Regrade the original submissions on the full log into a new results folder."""
import argparse
import csv
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from app import Experiment, get_dataset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_folder", type=Path, help="new or empty directory")
    destination = parser.parse_args().output_folder
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        parser.error("Choose an empty folder to preserve previous results.")
    with TemporaryDirectory(prefix="nevron-replay-") as temp:
        folder = Path(temp)
        exp = Experiment(folder, get_dataset(folder))
        participants = (("ai-1", "Duck.ai", "GPT-6 Luna"), ("ai-2", "Qwen", "Qwen3.7-Plus"),
                        ("ai-3", "Codex", "independent local session"))
        with (HERE/"trial_times.csv").open(encoding="utf-8", newline="") as timing:
            original_times = {row["participant_id"]: row["solving_time_seconds"] for row in csv.DictReader(timing)}
        exp.new(len(participants), "none")
        for pid, provider, model in participants:
            work = HERE / provider
            exp.submit(pid, f"{provider} · {model}", (work/"methodology.txt").read_text(encoding="utf-8-sig"),
                       (work/"solution.py").read_text(encoding="utf-8-sig"), original_times[pid])
        exp.run(exp.lock())
        state = exp.state()
        if state["phase"] != "graded":
            raise SystemExit(state["message"])
        bundle = exp.results()
        (destination/"results.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
        (destination/"trial_times.csv").write_bytes(exp.csv().encode("utf-8"))
        for participant in bundle["participants"]:
            print(participant["label"], participant["status"], participant["grade"]["score"],
                  "time spent solving:", participant["work_seconds"], flush=True)


if __name__ == "__main__":
    main()
