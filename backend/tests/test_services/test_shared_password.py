"""Socle HMAC, scrypt et génération de secrets partagé par volunteer_access (#271)
et site_access (#509)."""
import hashlib
import time

import pytest

from app.services import shared_password


@pytest.fixture(autouse=True)
def _scrypt_a_cout_reduit():
    """Ici, scrypt tourne à son coût de production (cf. `tests/conftest.py`)."""


def test_hash_password_uses_the_production_scrypt_cost():
    password_hash, password_salt = shared_password.hash_password("secret-du-club")

    expected = hashlib.scrypt(
        b"secret-du-club", salt=bytes.fromhex(password_salt), n=2**14, r=8, p=1
    )
    assert password_hash == expected.hex()


def test_round_trip_avec_la_meme_cle():
    valeur = shared_password.sign_cookie("secret")
    assert shared_password.verify_cookie(valeur, "secret") is True


def test_echoue_si_la_cle_a_change():
    valeur = shared_password.sign_cookie("ancien-secret")
    assert shared_password.verify_cookie(valeur, "nouveau-secret") is False


def test_echoue_si_l_horodatage_est_corrompu():
    valeur = shared_password.sign_cookie("secret")
    horodatage, _, signature = valeur.partition(".")
    trafique = f"{horodatage}9.{signature}"
    assert shared_password.verify_cookie(trafique, "secret") is False


def test_echoue_sur_une_valeur_vide_ou_mal_formee():
    assert shared_password.verify_cookie(None, "secret") is False
    assert shared_password.verify_cookie("", "secret") is False
    assert shared_password.verify_cookie("sans-point", "secret") is False


def test_echoue_si_aucune_cle_n_est_configuree():
    valeur = shared_password.sign_cookie("secret")
    assert shared_password.verify_cookie(valeur, "") is False


def test_sans_max_age_une_valeur_ancienne_reste_valide():
    horodatage = str(int(time.time()) - 999_999)
    signature = shared_password._hmac("secret", horodatage)
    valeur = f"{horodatage}.{signature}"
    assert shared_password.verify_cookie(valeur, "secret") is True


def test_avec_max_age_une_valeur_trop_ancienne_est_refusee():
    horodatage = str(int(time.time()) - 100)
    signature = shared_password._hmac("secret", horodatage)
    valeur = f"{horodatage}.{signature}"
    assert shared_password.verify_cookie(valeur, "secret", max_age_seconds=50) is False


def test_avec_max_age_une_valeur_recente_reste_valide():
    valeur = shared_password.sign_cookie("secret")
    assert shared_password.verify_cookie(valeur, "secret", max_age_seconds=3600) is True


def test_avec_max_age_un_horodatage_non_numerique_est_refuse():
    valeur = f"pas-un-nombre.{shared_password._hmac('secret', 'pas-un-nombre')}"
    assert shared_password.verify_cookie(valeur, "secret", max_age_seconds=3600) is False


def test_hash_password_accepte_le_bon_mot_de_passe():
    password_hash, password_salt = shared_password.hash_password("secret-du-club")
    assert shared_password.verify_password(
        "secret-du-club", password_hash=password_hash, password_salt=password_salt
    )


def test_hash_password_rejette_un_mauvais_mot_de_passe():
    password_hash, password_salt = shared_password.hash_password("secret-du-club")
    assert not shared_password.verify_password(
        "autre-mot-de-passe", password_hash=password_hash, password_salt=password_salt
    )


def test_hash_password_produit_un_sel_different_a_chaque_appel():
    premier_hash, premier_sel = shared_password.hash_password("secret-du-club")
    second_hash, second_sel = shared_password.hash_password("secret-du-club")
    assert premier_sel != second_sel
    assert premier_hash != second_hash


_URLSAFE_ALPHABET = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def test_new_session_secret_is_a_fresh_32_byte_urlsafe_token():
    premier = shared_password.new_session_secret()

    assert premier != shared_password.new_session_secret()
    assert len(premier) == 43
    assert set(premier) <= _URLSAFE_ALPHABET


def test_generate_password_is_a_fresh_18_byte_urlsafe_token():
    premier = shared_password.generate_password()

    assert premier != shared_password.generate_password()
    assert len(premier) == 24
    assert set(premier) <= _URLSAFE_ALPHABET


def test_une_signature_non_ascii_est_refusee_sans_exception():
    assert shared_password.verify_cookie("1700000000.é", "secret") is False
