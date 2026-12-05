from decimal import Decimal

from teaching.models import Case

APPLICATION_REFERENCE = "B01-01"
RECEIPT_REFERENCE = "B01-02"
PAYABLE = Decimal("1200.00")
OPENING_BANK = Decimal("5000.00")
OPENING_CAPITAL = Decimal("3800.00")


def is_b01(case):
    return case.code == "B01" and case.version == 1 and case.mode == Case.Mode.TEAM
