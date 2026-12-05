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
            timings = first["timings_ms"]
            for key in ("server_file_read_ms", "identity_ms", "parse_ms",
                        "map_prepare_ms", "database_phase_ms", "server_total_ms"):
                assert isinstance(timings[key], (int, float))
                assert timings[key] >= 0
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




def namespaced(xml: bytes, namespace="urn:clearinghouse:holdings") -> bytes:
    """A default XML namespace applies to all unprefixed descendants."""
    assert xml.startswith(b"<Root>")
    return xml.replace(b"<Root>", f'<Root xmlns="{namespace}">'.encode(), 1)


def test_496_namespaced_person_in_header_is_resolved_like_product_tags():
    raw = with_person(source(account="A", layers=layer("2", "1", "150.00")))
    namespaced_raw = namespaced(raw)
    identity = extract_client_identity([("holds-A.xml", namespaced_raw)])
    assert identity["id_number"] == "111222333"
    assert identity["full_name"] == "לקוח סינתטי"
    assert identity["birth_date"] == __import__("datetime").date(1960, 1, 2)
    # A prefixed namespace is semantically identical to the default namespace.
    from xml.etree import ElementTree as ET
    tree = ET.fromstring(namespaced_raw)
    ET.register_namespace("hold", "urn:clearinghouse:holdings")
    prefixed = ET.tostring(tree, encoding="utf-8")
    prefixed_identity = extract_client_identity([("holds-prefixed.xml", prefixed)])
    assert prefixed_identity["id_number"] == identity["id_number"]
    assert prefixed_identity["full_name"] == identity["full_name"]
    assert prefixed_identity["birth_date"] == identity["birth_date"]


def test_496_five_namespaced_files_create_one_client_and_five_products(engine):
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as api:
            batch = [
                ("files", (f"holding-{i}.xml",
                           namespaced(with_person(source(account=f"CASE-{i}", layers=layer("2", "1", "150.00")))),
                           "application/xml"))
                for i in range(5)
            ]
            first = api.post("/api/clients/intake-import", files=batch)
            assert first.status_code == 200, first.text
            data = first.json()
            assert data["created"] is True
            assert data["import"]["file_count"] == 5
            assert data["import"]["product_count"] == 5
            client_id = data["client"]["client_id"]
            again = api.post("/api/clients/intake-import", files=batch)
            assert again.status_code == 200, again.text
            assert again.json()["created"] is False
            assert again.json()["client"]["client_id"] == client_id
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Client).where(
                    Client.id_number == "111222333")) == 1
                assert db.scalar(select(func.count()).select_from(PensionProduct).where(
                    PensionProduct.client_id == client_id)) == 5
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_496_namespaced_mixed_clients_fail_before_creating_any_client(engine):
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as api:
            one = namespaced(with_person(source(account="ONE"), number="111222333"))
            other = namespaced(with_person(source(account="TWO"), number="444555666"))
            response = api.post("/api/clients/intake-import", files=[
                ("files", ("one.xml", one, "application/xml")),
                ("files", ("two.xml", other, "application/xml")),
            ])
            assert response.status_code == 409, response.text
            assert response.json()["detail"]["code"] == "CROSS_FILE_CLIENT_IDENTITY_CONFLICT"
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Client).where(
                    Client.id_number.in_(["111222333", "444555666"]))) == 0
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_496_namespaced_identity_inside_account_is_not_customer_authority():
    raw = source(account="ONLY").replace(
        b"<Account>", b"<Account><YeshutLakoach>"
        b"<MISPAR-ZIHUY-LAKOACH>111222333</MISPAR-ZIHUY-LAKOACH>"
        b"<SHEM-PRATI>Test</SHEM-PRATI><SHEM-MISHPACHA>Person</SHEM-MISHPACHA>"
        b"</YeshutLakoach>", 1)
    with __import__("pytest").raises(PensionProductError) as exc:
        extract_client_identity([("account.xml", namespaced(raw))])
    assert exc.value.code == "CLIENT_IDENTITY_NOT_UNIQUE"


def basic_entity(xml: bytes) -> bytes:
    """Known public clearinghouse customer block and explicit field aliases."""
    return (xml
        .replace(b"<YeshutLakoach>", b"<YeshutLakoachMeidaBsisi>")
        .replace(b"</YeshutLakoach>", b"</YeshutLakoachMeidaBsisi>")
        .replace(b"MISPAR-ZIHUY-LAKOACH", b"MISPAR-MEZAHE-LAKOACH")
        .replace(b"SHEM-PRATI", b"SHEM-PRATI-LAKOACH")
        .replace(b"SHEM-MISHPACHA", b"SHEM-MISHPACHA-LAKOACH")
    )


def test_496_public_clearinghouse_basic_customer_entity_aliases():
    xml = basic_entity(namespaced(with_person(source(account="REAL-SHAPE"))))
    identity = extract_client_identity([("basic-entity.xml", xml)])
    assert identity["id_number"] == "111222333"
    assert identity["full_name"] == "לקוח סינתטי"


def test_496_five_basic_customer_entity_files_intake_idempotency(engine):
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as api:
            batch = [
                ("files", (f"holding-basic-{i}.xml",
                           basic_entity(namespaced(with_person(
                               source(account=f"BASIC-{i}", layers=layer("2", "1", "150.00"))))),
                           "application/xml"))
                for i in range(5)
            ]
            result = api.post("/api/clients/intake-import", files=batch)
            assert result.status_code == 200, result.text
            assert result.json()["created"] is True
            assert result.json()["import"]["product_count"] == 5
            result2 = api.post("/api/clients/intake-import", files=batch)
            assert result2.status_code == 200, result2.text
            assert result2.json()["created"] is False
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Client).where(
                    Client.id_number == "111222333")) == 1
                assert db.scalar(select(func.count()).select_from(PensionProduct).where(
                    PensionProduct.client_id == result.json()["client"]["client_id"])) == 5
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_496_basic_customer_does_not_take_identity_from_employer_or_account():
    xml = basic_entity(namespaced(with_person(source(account="A"))))
    xml = xml.replace(b"</YeshutLakoachMeidaBsisi>",
        b"</YeshutLakoachMeidaBsisi><YeshutLakoachMeidaBsisi>"
        b"<MISPAR-MEZAHE-LAKOACH>444555666</MISPAR-MEZAHE-LAKOACH>"
        b"<SHEM-PRATI-LAKOACH>Second</SHEM-PRATI-LAKOACH>"
        b"<SHEM-MISHPACHA-LAKOACH>Person</SHEM-MISHPACHA-LAKOACH>"
        b"</YeshutLakoachMeidaBsisi>", 1)
    with __import__("pytest").raises(PensionProductError) as exc:
        extract_client_identity([("ambiguous.xml", xml)])
    assert exc.value.code == "CLIENT_IDENTITY_NOT_UNIQUE"


def actual_shape_xml(account: str, id_number: str = "001234567", *,
                     gender: str = "1", name: str = "אדם") -> bytes:
    """Synthetic data using verified REAL customer nesting; no customer XML."""
    original = source(account=account, layers=layer("2", "1", "150.00"),
                      fields="<TOTAL-CHISACHON-MTZBR>150.00</TOTAL-CHISACHON-MTZBR>")
    inner = original.decode("utf-8")[len("<Root>"):-len("</Root>")]
    customer = (
        "<YeshutLakoach>"
        f"<MISPAR-ZIHUY-LAKOACH>{id_number}</MISPAR-ZIHUY-LAKOACH>"
        f"<SHEM-PRATI>{name}</SHEM-PRATI>"
        "<SHEM-MISHPACHA>סינתטי</SHEM-MISHPACHA>"
        "<TAARICH-LEYDA>19600102</TAARICH-LEYDA>"
        f"<MIN>{gender}</MIN>"
        "<MATZAV-MISHPACHTI>2</MATZAV-MISHPACHTI>"
        "<SHEM-YISHUV>עיר מדומה</SHEM-YISHUV>"
        "<MISPAR-CELLULARI>0500000000</MISPAR-CELLULARI>"
        "</YeshutLakoach>"
    )
    return (f"<Mimshak><YeshutYatzran><Mutzarim><Mutzar>"
            f"<NetuneiMutzar>{customer}</NetuneiMutzar>"
            f"{inner}</Mutzar></Mutzarim></YeshutYatzran></Mimshak>").encode("utf-8")


def test_499_representative_real_structure_five_files_and_profile(engine):
    from app.models.client_profile import ClientProfile
    from sqlalchemy import select
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as api:
            files = [
                ("files", (f"real-shape-{i}.xml",
                           actual_shape_xml(f"ACCOUNT-{i}", id_number=(
                               "00000000001234567"[-16:] if i % 2 else "001234567"
                           )), "application/xml"))
                for i in range(5)
            ]
            # Verify no undocumented padding changes the canonical ID.
            assert extract_client_identity([(n[1][0], n[1][1]) for n in files])["id_number"] == "001234567"
            first = api.post("/api/clients/intake-import", files=files)
            assert first.status_code == 200, first.text
            body = first.json()
            assert body["created"] is True
            assert body["client"]["id_number"] == "001234567"
            assert body["import"]["file_count"] == 5
            assert body["import"]["product_count"] == 5
            client_id = body["client"]["client_id"]
            with factory() as db:
                profile = db.scalar(select(ClientProfile).where(ClientProfile.client_id == client_id))
                assert profile is not None
                assert profile.gender == "male"
                assert profile.birth_date.isoformat() == "1960-01-02"
                assert "0500000000" in profile.contact_details
                assert "מצב משפחתי" in profile.notes
                products = db.scalars(select(PensionProduct).where(PensionProduct.client_id == client_id)).all()
                assert len(products) == 5
                assert all(p.reported_product_total is not None for p in products)
                assert all(p.reported_product_total == __import__("decimal").Decimal("150.00") for p in products)
                assert all(db.scalar(select(func.count()).select_from(PensionProductComponent)
                                      .where(PensionProductComponent.product_id == p.product_id)) == 11
                           for p in products)
            again = api.post("/api/clients/intake-import", files=files)
            assert again.status_code == 200, again.text
            assert again.json()["created"] is False
            assert again.json()["client"]["client_id"] == client_id
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(PensionProduct).where(
                    PensionProduct.client_id == client_id)) == 5
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_499_real_product_metadata_conflicts_fail_closed(engine):
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as api:
            files = [
                ("files", ("same.xml", actual_shape_xml("ONE", "001234567"), "application/xml")),
                ("files", ("different.xml", actual_shape_xml("TWO", "009876543"), "application/xml")),
            ]
            result = api.post("/api/clients/intake-import", files=files)
            assert result.status_code == 409, result.text
            assert result.json()["detail"]["code"] == "CROSS_FILE_CLIENT_IDENTITY_CONFLICT"
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Client).where(
                    Client.id_number.in_(["001234567", "009876543"]))) == 0
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_499_repeated_customer_blocks_identical_accepted_and_conflicts_rejected():
    from xml.etree import ElementTree as ET
    raw = actual_shape_xml("ONE")
    root = ET.fromstring(raw)
    parent = next(node for node in root.iter() if node.tag == "NetuneiMutzar")
    parent.append(ET.fromstring(ET.tostring(parent.find("YeshutLakoach"))))
    same = ET.tostring(root)
    assert extract_client_identity([("repeated.xml", same)])["id_number"] == "001234567"
    parent[-1].find("MISPAR-ZIHUY-LAKOACH").text = "009876543"
    from pytest import raises
    with raises(PensionProductError) as error:
        extract_client_identity([("conflicting.xml", ET.tostring(root))])
    assert error.value.code == "CLIENT_IDENTITY_NOT_UNIQUE"


def test_499_identity_padding_keeps_israeli_leading_zeroes():
    cases = ("001234567", "00000000001234567"[-16:], "01234567")
    for value in cases:
        result = extract_client_identity([("case.xml", actual_shape_xml("ONE", value))])
        assert result["id_number"] == "001234567"


def test_505_six_distinct_birth_dates_import_all_holdings_and_persist_warning(engine):
    """1 + 3 + 2 DOB occurrences of the same person cannot block intake."""
    from app.models.missing_data_item import MissingDataItem
    from app.models.client_profile import ClientProfile
    from datetime import date as _date
    factory = sessionmaker(bind=engine)
    def override():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(client_router)
    app.dependency_overrides[get_db] = override
    dates = ["19600630", "19600205", "19600205", "19600205",
             "19600101", "19600101"]
    try:
        with TestClient(app) as api:
            batch = [
                ("files", (f"statement-{i}.xml",
                    actual_shape_xml(f"505-ACCOUNT-{i}").replace(
                        b"<TAARICH-LEYDA>19600102</TAARICH-LEYDA>",
                        f"<TAARICH-LEYDA>{dob}</TAARICH-LEYDA>".encode()),
                    "application/xml"))
                for i, dob in enumerate(dates)
            ]
            extracted = extract_client_identity([(item[1][0], item[1][1]) for item in batch])
            assert extracted["id_number"] == "001234567"
            assert extracted["birth_date"] is None
            assert extracted["gender"] == "male"
            assert {item["value"] for item in extracted["source_conflicts"]["birth_date"]} == {
                "1960-06-30", "1960-02-05", "1960-01-01"
            }
            imported = api.post("/api/clients/intake-import", files=batch)
            assert imported.status_code == 200, imported.text
            body = imported.json()
            assert body["created"] is True
            assert body["client"]["birth_date"] is None
            assert body["import"]["file_count"] == 6
            assert body["import"]["product_count"] == 6
            client_id = body["client"]["client_id"]
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Client).where(
                    Client.id_number == "001234567")) == 1
                assert db.scalar(select(func.count()).select_from(PensionProduct).where(
                    PensionProduct.client_id == client_id)) == 6
                profile = db.scalar(select(ClientProfile).where(ClientProfile.client_id == client_id))
                assert profile.gender == "male"
                assert profile.birth_date is None
                warning = db.scalar(select(MissingDataItem).where(
                    MissingDataItem.missing_data_item_id == f"CHC-{client_id}-birth_date"))
                assert warning.missing_status == "open"

            # New DB request simulates reopening the case after a page reload.
            warning_response = api.get(f"/api/clients/{client_id}/clearinghouse-conflicts")
            assert warning_response.status_code == 200
            warnings = warning_response.json()["conflicts"]
            birth = next(w for w in warnings if w["field_id"] == "birth_date")
            assert birth["status"] == "open"
            assert len(birth["reported"]) == 3
            assert sorted(len(item["files"]) for item in birth["reported"]) == [1, 2, 3]
            case = api.get(f"/api/clients/{client_id}")
            assert case.status_code == 200
            assert "birth_date" in case.json()["m01_case"]["completeness"]["conflicting_field_ids"]

            # A generic save cannot silently approve a disputed date.
            case_payload = {
                "display_name": "אדם סינתטי", "id_number": "001234567",
                "birth_date": "1960-02-05", "gender": "male",
                "employment_status": None, "planned_retirement_date": None,
                "planned_retirement_age": None,
            }
            blocked = api.put(f"/api/clients/{client_id}/case", json=case_payload)
            assert blocked.status_code == 409

            # Explicit planner confirmation sets the selected date.
            confirmed = api.post(
                f"/api/clients/{client_id}/clearinghouse-conflicts/birth_date/verify",
                json={"value": "1960-02-05"},
            )
            assert confirmed.status_code == 200, confirmed.text
            assert next(c for c in confirmed.json()["conflicts"]
                        if c["field_id"] == "birth_date")["status"] == "resolved"
            case = api.get(f"/api/clients/{client_id}").json()
            assert case["birth_date"] == "1960-02-05"
            assert "birth_date" not in case["m01_case"]["completeness"]["conflicting_field_ids"]

            again = api.post("/api/clients/intake-import", files=batch)
            assert again.status_code == 200, again.text
            assert again.json()["created"] is False
            with factory() as db:
                client = db.scalar(select(Client).where(Client.client_id == client_id))
                assert client.birth_date == _date(1960, 2, 5)
                assert db.scalar(select(func.count()).select_from(PensionProduct).where(
                    PensionProduct.client_id == client_id)) == 6
            assert next(c for c in api.get(
                f"/api/clients/{client_id}/clearinghouse-conflicts").json()["conflicts"]
                if c["field_id"] == "birth_date")["status"] == "resolved"
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_505_later_agreement_cannot_erase_earlier_disagreement():
    a = actual_shape_xml("ACCOUNT-1")
    different = a.replace(b"<TAARICH-LEYDA>19600102</TAARICH-LEYDA>",
                          b"<TAARICH-LEYDA>19600630</TAARICH-LEYDA>")
    identity = extract_client_identity([
        ("first.xml", a), ("second.xml", different), ("third.xml", a),
    ])
    assert identity["birth_date"] is None
    assert len(identity["source_conflicts"]["birth_date"]) == 2
    assert sorted(len(item["files"]) for item in identity["source_conflicts"]["birth_date"]) == [1, 2]


def test_505_disputed_gender_and_contacts_are_not_customer_identity():
    xml = actual_shape_xml("ACCOUNT-1")
    another = actual_shape_xml("ACCOUNT-2", gender="2").replace(
        b"<MISPAR-CELLULARI>0500000000</MISPAR-CELLULARI>",
        b"<MISPAR-CELLULARI>0599999999</MISPAR-CELLULARI>")
    result = extract_client_identity([("a.xml", xml), ("b.xml", another)])
    assert result["id_number"] == "001234567"
    assert result["gender"] is None
    assert result["mobile"] is None
    assert set(result["source_conflicts"]) == {"gender", "mobile"}


def test_514_format_only_phone_email_numeric_codes_do_not_trigger_identity_conflict():
    """Comparison normalization never destroys raw source representations."""
    xml = actual_shape_xml("514-A")
    variants = xml.replace(
        b"<MISPAR-CELLULARI>0500000000</MISPAR-CELLULARI>",
        b"<MISPAR-CELLULARI>050-000-0000</MISPAR-CELLULARI>")
    xml = xml.replace(b"</YeshutLakoach>", b"<E-MAIL>test@example.com</E-MAIL></YeshutLakoach>")
    variants = variants.replace(b"</YeshutLakoach>", b"<E-MAIL>TEST@EXAMPLE.COM</E-MAIL></YeshutLakoach>")
    variants = variants.replace(b"<MATZAV-MISHPACHTI>2</MATZAV-MISHPACHTI>",
                                b"<MATZAV-MISHPACHTI>02</MATZAV-MISHPACHTI>")
    identity = extract_client_identity([("original.xml", xml), ("variant.xml", variants)])
    assert "mobile" not in identity["source_conflicts"]
    assert "email" not in identity["source_conflicts"]
    assert "marital_status_code" not in identity["source_conflicts"]
    assert len(identity["source_evidence"]["mobile"]) == 2
    assert len(identity["source_evidence"]["email"]) == 2


def test_514_different_phone_values_still_flagged_for_planner_review():
    xml = actual_shape_xml("514-B")
    changed = xml.replace(
        b"<MISPAR-CELLULARI>0500000000</MISPAR-CELLULARI>",
        b"<MISPAR-CELLULARI>050-999-0000</MISPAR-CELLULARI>")
    identity = extract_client_identity([("original.xml", xml), ("changed.xml", changed)])
    assert identity["mobile"] is None
    assert len(identity["source_conflicts"]["mobile"]) == 2
