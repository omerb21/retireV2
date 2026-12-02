"""Focused workflow case intake: existing importer, single transaction, fail closed."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.clients_routes import router as client_router
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from app.db.session import get_db
from app.models.client import Client
from app.models.pension_product import PensionProduct, PensionProductComponent
from app.services.pension_product_import_service import extract_client_identity
from app.services.pension_product_service import PensionProductError
from test_recovery_pension_products import engine, source, layer

def with_person(xml: bytes, *, number="111222333", first="לקוח", last="סינתטי",
                birthday="19600102") -> bytes:
    person = (f"<YeshutLakoach><MISPAR-ZIHUY-LAKOACH>{number}</MISPAR-ZIHUY-LAKOACH>"
              f"<SHEM-PRATI>{first}</SHEM-PRATI><SHEM-MISHPACHA>{last}</SHEM-MISHPACHA>"
              f"<TAARICH-LEIDA>{birthday}</TAARICH-LEIDA></YeshutLakoach>").encode()
    assert xml.startswith(b"<Root>")
    return xml.replace(b"<Root>", b"<Root>" + person, 1)

def test_identity_extraction_requires_one_explicit_person_and_no_conflicts():
    clean = with_person(source(layers=layer("2", "1", "150.00")))
    expected = extract_client_identity([("one.xml", clean)])
    assert expected["id_number"] == "111222333"
    assert expected["full_name"] == "לקוח סינתטי"
    assert expected["birth_date"].isoformat() == "1960-01-02"
    try:
        extract_client_identity([("no-person.xml", source())])
        assert False, "missing person must be blocked"
    except PensionProductError as error:
        assert error.code == "CLIENT_IDENTITY_NOT_UNIQUE"
    try:
        extract_client_identity([("one.xml", clean),
                                 ("two.xml", with_person(source(), number="333222111"))])
        assert False, "two clients must be blocked"
    except PensionProductError as error:
        assert error.code == "CROSS_FILE_CLIENT_IDENTITY_CONFLICT"

def test_atomic_case_import_idempotent_preserves_imported_components(engine):
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as api:
            xml = with_person(source(layers=layer("2", "1", "150.00")))
            payload = {"files": ("case.xml", xml, "application/xml")}
            response = api.post("/api/clients/intake-import", files=payload)
            assert response.status_code == 200, response.text
            first = response.json()
            assert first["created"] is True
            assert first["client"]["id_number"] == "111222333"
            assert first["import"]["product_count"] == 1
            client_id = first["client"]["client_id"]
            with factory() as db:
                rows = db.scalars(select(PensionProduct).where(
                    PensionProduct.client_id == client_id)).all()
                assert len(rows) == 1
                assert len(db.scalars(select(PensionProductComponent).where(
                    PensionProductComponent.product_id == rows[0].product_id)).all()) == 11
            again = api.post("/api/clients/intake-import", files=payload)
            assert again.status_code == 200, again.text
            assert again.json()["created"] is False
            assert again.json()["client"]["client_id"] == client_id
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Client).where(
                    Client.id_number == "111222333")) == 1
                assert db.scalar(select(func.count()).select_from(PensionProduct).where(
                    PensionProduct.client_id == client_id)) == 1
    finally:
        app.dependency_overrides.pop(get_db, None)

def test_invalid_file_does_not_create_partial_client(engine):
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as api:
            raw = with_person(source(layers=layer("2", "1", "150.00")), number="222333444")
            bad = raw.replace(b"20260901", b"INVALID_DATE")
            result = api.post("/api/clients/intake-import",
                files={"files": ("invalid.xml", bad, "application/xml")})
            assert result.status_code in (409, 422), result.text
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Client).where(
                    Client.id_number == "222333444")) == 0
    finally:
        app.dependency_overrides.pop(get_db, None)

def test_existing_id_with_conflicting_identity_is_blocked_before_import(engine):
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as api:
            # 123456789 belongs to the existing fixture client named "בדיקה".
            # A contradictory name must never be silently assigned to that file.
            raw = with_person(source(layers=layer("2", "1", "42.00")), number="123456789")
            response = api.post("/api/clients/intake-import",
                files={"files": ("mismatched.xml", raw, "application/xml")})
            assert response.status_code == 409, response.text
            assert response.json()["detail"]["code"] == "EXISTING_CLIENT_IDENTITY_CONFLICT"
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(PensionProduct).where(
                    PensionProduct.client_id == 1)) == 0
    finally:
        app.dependency_overrides.pop(get_db, None)

def test_wrapped_header_identity_is_supported_but_account_identity_is_rejected():
    account = source(layers=layer("2", "1", "100.00"))
    person = (b"<YeshutLakoach><MISPAR-ZIHUY-LAKOACH>111222333</MISPAR-ZIHUY-LAKOACH>"
              b"<SHEM-PRATI>Test</SHEM-PRATI><SHEM-MISHPACHA>Person</SHEM-MISHPACHA>"
              b"</YeshutLakoach>")
    wrapped = account.replace(b"<Root>", b"<Root><Koteret>" + person + b"</Koteret>", 1)
    assert extract_client_identity([("wrapped.xml", wrapped)])["id_number"] == "111222333"
    inside_account = account.replace(b"<Account>", b"<Account>" + person, 1)
    try:
        extract_client_identity([("wrong-account.xml", inside_account)])
        assert False, "product-contained identity must never create a client"
    except PensionProductError as error:
        assert error.code == "CLIENT_IDENTITY_NOT_UNIQUE"


