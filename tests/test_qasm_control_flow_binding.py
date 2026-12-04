from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit import ForLoopOp

from xcheck import qasm3_rt


def test_qasm3_roundtrip_uses_outer_operands_for_locally_named_qubits():
    data = QuantumRegister(2, 'data')
    circuit = QuantumCircuit(data)
    local = QuantumCircuit(QuantumRegister(2, 'block'))
    local.x(0)
    local.cx(0, 1)
    circuit.append(ForLoopOp(range(1), None, local), [data[1], data[0]])

    result = qasm3_rt.check_circuit(circuit, 'local-bits-reversed')
    assert result['status'] == 'pass', result
    assert qasm3_rt.structure(circuit)[0][-1] == (
        ('x', (1,), (), ()),
        ('cx', (1, 0), (), ()),
    )


def test_qasm3_roundtrip_maps_nested_condition_to_its_outer_clbit():
    data, reads = QuantumRegister(2, 'data'), ClassicalRegister(2, 'reads')
    circuit = QuantumCircuit(data, reads)
    local = QuantumCircuit(QuantumRegister(2, 'block'), ClassicalRegister(2, 'local_read'))
    local.measure(0, 0)
    body = QuantumCircuit(QuantumRegister(1, 'branch'), ClassicalRegister(1, 'flag'))
    body.x(0)
    body.measure(0, 0)
    local.if_else((local.clbits[1], 1), body, None, [local.qubits[1]], [local.clbits[1]])
    circuit.append(ForLoopOp(range(2), None, local), [data[1], data[0]], [reads[1], reads[0]])

    result = qasm3_rt.check_circuit(circuit, 'nested-classical-binding')
    assert result['status'] == 'pass', result
    assert qasm3_rt.structure(circuit)[0][-1][1][3] == {'bits': (0,), 'value': 1}
