from zoneinfo import ZoneInfo

import trademind_quant


def test_version_is_set():
    assert trademind_quant.__version__ == "0.2.0"


def test_exchange_timezone_is_valid():
    assert ZoneInfo(trademind_quant.EXCHANGE_TIMEZONE).key == "Asia/Kolkata"
