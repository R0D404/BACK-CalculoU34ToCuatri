import pytest
from pydantic import ValidationError

from app.api.v1.parcels import _estimate_cn_and_c
from app.core.security import (
    RoleEnum,
    create_access_token,
    decode_access_token,
    get_password_hash,
    verify_password,
)
from app.schemas.parcel import ParcelCreate


def test_password_hash_and_verify():
    raw = "SecretPass123!"
    hashed = get_password_hash(raw)
    assert hashed != raw
    assert verify_password(raw, hashed) is True
    assert verify_password("WrongPass", hashed) is False


def test_jwt_create_and_decode():
    token = create_access_token({"sub": "user@test.com", "user_id": 7, "role": RoleEnum.TECHNICIAN.value})
    payload = decode_access_token(token)
    assert payload["sub"] == "user@test.com"
    assert payload["user_id"] == 7
    assert payload["role"] == "technician"


def test_parcel_geojson_validation_valid():
    parcel = ParcelCreate(
        name="Parcela Norte",
        geojson_geometry={
            "type": "Polygon",
            "coordinates": [[[-100.3, 20.5], [-100.2, 20.5], [-100.2, 20.6], [-100.3, 20.6], [-100.3, 20.5]]],
        },
    )
    assert parcel.name == "Parcela Norte"


def test_parcel_geojson_validation_unclosed_ring():
    with pytest.raises(ValidationError):
        ParcelCreate(
            name="Parcela Inválida",
            geojson_geometry={
                "type": "Polygon",
                "coordinates": [[[-100.3, 20.5], [-100.2, 20.5], [-100.2, 20.6], [-100.3, 20.6]]],
            },
        )


def test_parcel_geojson_validation_out_of_range():
    with pytest.raises(ValidationError):
        ParcelCreate(
            name="Parcela Fuera de Rango",
            geojson_geometry={
                "type": "Polygon",
                "coordinates": [[[-200.0, 20.5], [-100.2, 20.5], [-100.2, 20.6], [-200.0, 20.5]]],
            },
        )


def test_estimate_cn_and_c():
    cn, coeff_c = _estimate_cn_and_c("Arcilloso", "Maiz", "Curvas de nivel", None, None)
    assert 30 <= cn <= 100
    assert cn == 85  # 89 - 4
    assert coeff_c == 0.35
