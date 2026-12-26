from devlib.locks import uv_lock_drift


def test_the_demo_locks_every_shared_package_at_the_backends_version():
    drift = [f"{name}: backend {b}, demo {d}" for name, b, d in uv_lock_drift()]
    assert not drift, "run scripts/demo-lock:\n" + "\n".join(drift)
