from copier.portables import account_folder


def test_account_folder_is_unique_and_safe():
    a = account_folder(123456, "LotusFX-Demo")
    b = account_folder(999999, "LotusFX-Demo")
    c = account_folder(123456, "LordPrime-Global")
    assert a != b
    assert a != c
    assert " " not in a.name
    assert a.name.startswith("123456_")
