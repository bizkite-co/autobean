import json
from pathlib import Path

from jsonschema import Draft202012Validator

from src.vendors.store import VendorAccount, list_vendors, load_vendor, schema_path, write_vendor


def test_vendor_file_round_trip(tmp_path: Path) -> None:
    path = write_vendor(
        VendorAccount(
            id="acme-hosting",
            name="Acme Hosting",
            category="Business Services",
            bank_aliases=["ACMEHOST"],
        ),
        tmp_path,
    )
    text = path.read_text(encoding="utf-8")
    assert text.startswith("#:schema ../vendor.schema.json\n")
    assert "[vendor.password]" in text
    assert "[vendor.auth]" in text
    assert 'auth-key = ""' in text
    loaded = load_vendor("acme-hosting", tmp_path)
    assert loaded.name == "Acme Hosting"
    assert loaded.bank_aliases == ["ACMEHOST"]
    assert list_vendors(tmp_path) == ["acme-hosting"]
    schema = json.loads(schema_path().read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(
        {"vendor": loaded.model_dump(by_alias=True)}
    )


def test_legacy_credential_becomes_the_password(tmp_path: Path) -> None:
    path = tmp_path / "acme-hosting" / "config.toml"
    path.parent.mkdir()
    path.write_text(
        "\n".join(
            [
                "#:schema ../vendor.schema.json",
                "",
                "[vendor]",
                'id = "acme-hosting"',
                'name = "Acme Hosting"',
                'category = "Business Services"',
                'bank_aliases = ["ACMEHOST"]',
                'credential = "op://Private/Acme/password"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    loaded = load_vendor("acme-hosting", tmp_path)
    assert loaded.password.password == "op://Private/Acme/password"
    assert loaded.password.name == ""
    assert loaded.auth.auth_key == ""


def test_plaintext_credential_is_rejected() -> None:
    from pydantic import ValidationError

    from src.vendors.store import PasswordCredential

    try:
        PasswordCredential(name="ada", password="secret")
    except ValidationError:
        return
    raise AssertionError("plaintext credential was accepted")


def test_rewrite_keeps_an_existing_credential(tmp_path: Path) -> None:
    from src.vendors.store import AuthCredential, PasswordCredential

    write_vendor(
        VendorAccount(
            id="acme-hosting",
            name="Acme Hosting",
            category="Business Services",
            bank_aliases=["ACMEHOST"],
            password=PasswordCredential(name="op://Private/Acme/username", password="op://Private/Acme/password"),
            auth=AuthCredential.model_validate(
                {"auth-key": "op://Private/Acme/key", "auth-secret": "op://Private/Acme/secret"}
            ),
        ),
        tmp_path,
    )
    write_vendor(
        VendorAccount(
            id="acme-hosting",
            name="Acme Hosting",
            category="Business Services",
            bank_aliases=["ACMEHOST"],
        ),
        tmp_path,
    )
    loaded = load_vendor("acme-hosting", tmp_path)
    assert loaded.password.name == "op://Private/Acme/username"
    assert loaded.password.password == "op://Private/Acme/password"
    assert loaded.auth.auth_key == "op://Private/Acme/key"
    assert loaded.auth.auth_secret == "op://Private/Acme/secret"
