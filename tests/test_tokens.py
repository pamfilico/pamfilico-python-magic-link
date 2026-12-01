import pytest

from pamfilico_python_magic_link import new_token, nextauth_hash

# Produced by next-auth 4.24.15's own hashToken (core/lib/utils.js), 2026-12-01:
#   hashToken("abc123", {provider: {secret: "provider-secret"}, secret: "nextauth-secret"})
#   hashToken("abc123", {provider: {}, secret: "nextauth-secret"})
GOLDEN = [
    ("abc123", "provider-secret", "05a1420e46442f926569d8045d9d50e7f34d77e68fadf396f116842b9ce649e7"),
    ("abc123", "nextauth-secret", "8fc39a35b1681f8d173c7c9764a90fd21c6939642e23be717cbfc99fdedfb776"),
]


@pytest.mark.parametrize("token,secret,expected", GOLDEN)
def test_hash_matches_nextauth(token, secret, expected):
    assert nextauth_hash(token, secret) == expected


def test_new_token_is_32_random_bytes_hex():
    a, b = new_token(), new_token()
    assert len(a) == 64 and int(a, 16) >= 0 and a != b


def test_empty_secret_is_refused():
    with pytest.raises(ValueError):
        nextauth_hash("t", "")
