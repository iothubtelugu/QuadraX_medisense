"""Launch a temporary three-patient rehearsal using the regular app and real scheduler."""
import argparse
import asyncio
from datetime import datetime
import os
import tempfile


async def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", action="store_true", help="Include the synthetic lunch example")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="medisense-rehearsal-") as folder:
        os.environ["MEDISENSE_DATA_DIR"] = folder
        os.environ["PORT"] = str(args.port)
        import uvicorn
        from app import app
        from backend.meal_scheduler import SavedSequence
        from config import get_local_ip

        for pid, unit in app.state.directory.units.items():
            sm = unit.state.sm
            sm.clock.pause()
            sm.clock.set_datetime(datetime.now().replace(hour=12, minute=0, second=0, microsecond=0))
            if pid == "MED-001":
                await sm.update_schedules([dict(row, enabled=False) for row in sm.base_schedules])
                if args.prepared:
                    demo = SavedSequence(patient_id=pid, sequence_id="lunchdemo001", name="Lunch demonstration",
                        steps=[
                            dict(medicine=sm.get_schedule(1)["medicine"], slot=1, quantity=2,
                                 anchor="lunch", relation="before", offset=30),
                            dict(medicine=sm.get_schedule(2)["medicine"], slot=2, quantity=1,
                                 anchor="lunch", offset=60, requires_ack=True),
                            dict(medicine=sm.get_schedule(3)["medicine"], slot=3, quantity=1,
                                 anchor="previous", offset=60, requires_ack=True),
                        ])
                    plan = sm.plan.model_copy(deep=True)
                    plan.sequences.append(demo)
                    sm.save_plan(plan)
        print(f"Temporary rehearsal on http://127.0.0.1:{args.port}/device", flush=True)
        print(f"Phone on http://{get_local_ip()}:{args.port}/dashboard", flush=True)
        await uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=args.port)).serve()


if __name__ == "__main__":
    asyncio.run(run())
