from importlib.util import find_spec


def test_worker_has_an_installed_process_entrypoint() -> None:
    assert find_spec("cybertrace.worker.__main__") is not None
