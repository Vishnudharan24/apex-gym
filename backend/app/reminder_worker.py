import argparse
import time

from .database import SessionLocal
from .reminders import process_due_reminders


def main() -> None:
    parser = argparse.ArgumentParser(description="Deliver due opted-in email reminders.")
    parser.add_argument("--once", action="store_true", help="Process one batch and exit.")
    parser.add_argument("--interval", type=int, default=30, help="Polling interval in seconds.")
    args = parser.parse_args()
    while True:
        with SessionLocal() as db:
            result = process_due_reminders(db)
        if any(result.values()):
            print(f"Reminder batch: {result}", flush=True)
        if args.once:
            return
        time.sleep(max(1, args.interval))


if __name__ == "__main__":
    main()
