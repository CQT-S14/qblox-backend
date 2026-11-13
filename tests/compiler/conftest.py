import pytest
from compiler_cases import qasm_examples

@pytest.fixture(params=sorted(qasm_examples()))
def example(request):
    return request.param, qasm_examples()[request.param]
