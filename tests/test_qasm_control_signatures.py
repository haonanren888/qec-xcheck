import pytest
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit import ForLoopOp, IfElseOp, WhileLoopOp

from xcheck import qasm3_rt


@pytest.mark.parametrize("control", ("if", "for", "while"))
def test_qasm_roundtrip_ignores_unused_block_classical_slot(control):
    q = QuantumRegister(2, "data")
    c = ClassicalRegister(2, "flags")
    circuit = QuantumCircuit(q, c)
    body = QuantumCircuit(QuantumRegister(2, "local"), ClassicalRegister(2, "scratch"))
    body.x(1)
    body.measure(0, 0)
    condition = (c[1], True)
    operation = {
        "if": lambda: IfElseOp(condition, body),
        "for": lambda: ForLoopOp(range(2), None, body),
        "while": lambda: WhileLoopOp(condition, body),
    }[control]()
    circuit.append(operation, [q[1], q[0]], [c[1], c[0]])

    outcome = qasm3_rt.check_circuit(circuit, control)
    assert outcome["status"] == "pass", outcome
    structure = qasm3_rt.structure(circuit)[0]
    assert structure[1:3] == ((1, 0), (1, 0))
    if control == "if":
        assert isinstance(structure[-1][0], list)
