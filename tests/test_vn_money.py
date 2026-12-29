from decimal import Decimal

import pytest

from billing.utils_vn_money import vnd_to_vietnamese_words


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("0"), "Không đồng chẵn"),
        (Decimal("1"), "Một đồng chẵn"),
        (Decimal("5"), "Năm đồng chẵn"),
        (Decimal("10"), "Mười đồng chẵn"),
        (Decimal("11"), "Mười một đồng chẵn"),
        (Decimal("14"), "Mười bốn đồng chẵn"),
        (Decimal("15"), "Mười lăm đồng chẵn"),
        (Decimal("20"), "Hai mươi đồng chẵn"),
        (Decimal("21"), "Hai mươi mốt đồng chẵn"),
        (Decimal("24"), "Hai mươi tư đồng chẵn"),
        (Decimal("25"), "Hai mươi lăm đồng chẵn"),
        (Decimal("101"), "Một trăm linh một đồng chẵn"),
        (Decimal("104"), "Một trăm linh bốn đồng chẵn"),
        (Decimal("105"), "Một trăm linh năm đồng chẵn"),
        (Decimal("115"), "Một trăm mười lăm đồng chẵn"),
        (Decimal("1000000"), "Một triệu đồng chẵn"),
        (Decimal("1005000"), "Một triệu không trăm linh năm nghìn đồng chẵn"),
        (Decimal("1050000"), "Một triệu không trăm năm mươi nghìn đồng chẵn"),
        (
            Decimal("125450000"),
            "Một trăm hai mươi lăm triệu bốn trăm năm mươi nghìn đồng chẵn",
        ),
        (Decimal("1000000000"), "Một tỷ đồng chẵn"),
        (Decimal("1000000000000"), "Một nghìn tỷ đồng chẵn"),
        (Decimal("1000000000000000"), "Một triệu tỷ đồng chẵn"),
        (Decimal("1000000000000000000"), "Một tỷ tỷ đồng chẵn"),
        (Decimal("150000.5"), "Một trăm năm mươi nghìn không trăm linh một đồng chẵn"),
    ],
)
def test_vnd_to_vietnamese_words(amount: Decimal, expected: str):
    assert vnd_to_vietnamese_words(amount) == expected


def test_vnd_to_vietnamese_words_rejects_float():
    with pytest.raises(TypeError):
        vnd_to_vietnamese_words(100000.0)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_decimal", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_vnd_to_vietnamese_words_rejects_non_finite_decimal(bad_decimal: Decimal):
    with pytest.raises(ValueError):
        vnd_to_vietnamese_words(bad_decimal)
