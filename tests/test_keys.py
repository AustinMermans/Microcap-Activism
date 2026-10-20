import dataclasses

import pytest

from src_capstone.keys import Keys

A = "sk-ant-SECRETVALUE123"
X = "xai-SECRETVALUE456"


def test_repr_and_str_redact():
    k = Keys(anthropic=A, xai=X)
    for text in (repr(k), str(k), f"{k}", f"{k!r}", str([k]), str({"k": k})):
        assert A not in text and X not in text
        assert "SECRET" not in text
    assert repr(k) == "Keys(anthropic='***', xai='***')"


def test_missing_shown_as_none():
    assert repr(Keys(anthropic=A)) == "Keys(anthropic='***', xai=None)"


def test_blank_input_counts_as_missing():
    k = Keys(anthropic="  ", xai=X)
    assert k.missing() == ["anthropic"] and not k.complete()
    assert Keys(anthropic=A, xai=X).complete()


def test_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        Keys(anthropic=A).anthropic = "other"  # type: ignore[misc]


def test_not_picklable():
    import pickle

    with pytest.raises(TypeError):
        pickle.dumps(Keys(anthropic=A))


def test_clients_repr_does_not_leak():
    from src_capstone.clients import make_clients
    from src_capstone.config import RunConfig, ServerSettings

    clients = make_clients(Keys(anthropic=A, xai=X), RunConfig(), ServerSettings())
    assert A not in repr(clients) and X not in repr(clients)
