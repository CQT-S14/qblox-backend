"""One reserved Qblox session for fresh SSRO and the circuits that use it."""

from contextlib import contextmanager

from .acquisition import SessionCaptureReadout


@contextmanager
def stable_readout_session(backend):
    """Reset once, then keep a consistent IQ reference until the session ends.

    Call ``calibrate_readout(backend)`` inside this context, then execute the
    intended circuits before leaving it. The caller must own the Cluster
    exclusively for the entire context.
    """
    if backend.target != "cluster":
        raise ValueError("A sinq9 readout session requires target=cluster")
    if isinstance(backend._runner, SessionCaptureReadout):
        raise RuntimeError("A sinq9 readout session is already active")
    previous = backend._runner
    backend._verified_readout.clear()
    session = SessionCaptureReadout(backend.configuration)
    backend._runner = session
    try:
        yield backend
    finally:
        backend._verified_readout.clear()
        backend._runner = previous
        session.finish()
