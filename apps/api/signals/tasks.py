from celery import shared_task

from . import backtests, services


@shared_task(name="signals.execute_scan_run")
def execute_scan_run(run_id: str) -> str:
    return services.execute_scan_run(run_id).status


@shared_task(name="signals.evaluate_outcomes")
def evaluate_outcomes() -> dict:
    updated = services.evaluate_outcomes()
    snapshots = services.refresh_all_evidence()
    return {"outcomes_updated": updated, "evidence_snapshots": snapshots}


@shared_task(name="signals.execute_backtest")
def execute_backtest(run_id: str) -> str:
    return backtests.execute_backtest(run_id).status
