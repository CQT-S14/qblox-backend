"""All user-facing runners use the same real configuration in both modes."""
import types
from pathlib import Path
from unittest.mock import patch
import pytest
import qibo
from qibo.backends import _Global
from circuits import CASES
from fixtures import PLATFORM


@pytest.mark.skipif(not (Path(__file__).parents[1] / "tmp_config_sources/carlo_config_files/dut_config_garnet.yaml").is_file(), reason="Supply the runner's Carlo source files; no placeholder fallback")
@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("target", ["emulator", "cluster"])
def test_runner_configuration_and_missing_calibration(name, target):
    path = Path(__file__).parents[1] / "examples" / f"{name}.py"
    source = path.read_text()
    # Only the explicit target literal changes. The user's configuration and
    # placement remain exactly as written in the script.
    source = source.replace('target="cluster"', f'target="{target}"') if name == "fast_reset" else source.replace('target="emulator"', f'target="{target}"')
    module = types.ModuleType(f"example_{name}")
    module.__file__ = str(path)
    exec(compile(source, str(path), "exec"), module.__dict__)
    assert getattr(module, name)().to_qasm3() == CASES[name].builder().to_qasm3()
    previous = _Global._backend, _Global._transpiler
    try:
        if name == "fast_reset" and target == "cluster":
            # Full real-target path with vendor dummy is tested in test_garnet.
            return
        with patch("qibo.set_backend", wraps=qibo.set_backend) as select:
            try:
                module.main()
            except ValueError as error:
                if "No CZ calibrated" not in str(error):
                    raise
                assert name != "fast_reset"
        assert select.call_args.args == ("qblox-backend",)
        assert select.call_args.kwargs["target"] == target
        assert select.call_args.kwargs["physical_qubits"] == CASES[name].physical_qubits
        assert select.call_args.kwargs["configuration_path"].resolve() == PLATFORM
        assert qibo.get_backend().configuration.address == "192.168.0.80"
    finally:
        _Global._backend, _Global._transpiler = previous
