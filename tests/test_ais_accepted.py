"""AIS qabul qilgan haqiqiy deklaratsiyalar (kompyuterdagi Gold Soft bazasi) bilan regressiya.
Baza bo'lmasa — o'tkazib yuboriladi."""
import pytest

from app import aisdb

pytestmark = pytest.mark.skipif(not aisdb.available() or not aisdb._open("data.gs"), reason="AIS bazasi yo'q")

KNOWN_XATO = ("Ishonchnoma muddati",)          # eski deklaratsiyalarda haqiqatan muddati o'tgan ishonchnoma


@pytest.fixture(scope="module")
def res():
    from app import selftest
    return selftest.run(limit_pairs=200)


def test_all_build(res):
    assert res["n"] > 50
    assert len(res["fail"]) <= max(2, res["n"] // 50), res["fail"][:5]


def test_payments_match_ais(res):
    """47-grafa: kamida 95% deklaratsiyada to'lovlar AIS bilan tiyinigacha bir xil."""
    assert res["pay_ok"] / res["n"] >= 0.95, res["pay_bad"][:5]


def test_no_false_errors_on_accepted(res):
    bad = {k: v for k, v in res["val"].items() if not any(s in k for s in KNOWN_XATO)}
    assert not bad, bad
