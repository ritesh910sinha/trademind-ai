from io import StringIO

from celery import shared_task
from django.core.management import call_command

from marketdata.models import MarketDataSource

from . import services


@shared_task(name="paper.process_all")
def process_all() -> int:
    # Keep synthetic demo data current so paper orders have a next session to fill against.
    if MarketDataSource.objects.filter(code="fixture", state="active").exists():
        call_command("load_fixture_data", days=10, stdout=StringIO())
    return services.process_all()
