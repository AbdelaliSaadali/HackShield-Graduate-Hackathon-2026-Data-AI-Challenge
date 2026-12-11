"""Build a tiny RF-DETR-shaped ONNX model for tests, without the `onnx` package.

The ONNX ModelProto subset we need is declared here with its official field numbers (onnx/onnx.proto) and
serialised with protobuf, which onnxruntime already depends on. Graph:

  input [1,3,H,W] -> GlobalAveragePool -> Flatten [1,3] -> MatMul W1 -> Reshape [1,Q,4] -> Sigmoid -> dets
                                                        -> MatMul W2 -> Reshape [1,Q,K]            -> labels
so the outputs genuinely depend on the image (a parity test can fail).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

F = descriptor_pb2.FieldDescriptorProto
_MSGS = {
    "OperatorSetIdProto": [("domain", 1, F.TYPE_STRING, F.LABEL_OPTIONAL, None),
                           ("version", 2, F.TYPE_INT64, F.LABEL_OPTIONAL, None)],
    "Dimension": [("dim_value", 1, F.TYPE_INT64, F.LABEL_OPTIONAL, None)],
    "TensorShapeProto": [("dim", 1, F.TYPE_MESSAGE, F.LABEL_REPEATED, "Dimension")],
    "Tensor": [("elem_type", 1, F.TYPE_INT32, F.LABEL_OPTIONAL, None),
               ("shape", 2, F.TYPE_MESSAGE, F.LABEL_OPTIONAL, "TensorShapeProto")],
    "TypeProto": [("tensor_type", 1, F.TYPE_MESSAGE, F.LABEL_OPTIONAL, "Tensor")],
    "ValueInfoProto": [("name", 1, F.TYPE_STRING, F.LABEL_OPTIONAL, None),
                       ("type", 2, F.TYPE_MESSAGE, F.LABEL_OPTIONAL, "TypeProto")],
    "TensorProto": [("dims", 1, F.TYPE_INT64, F.LABEL_REPEATED, None),
                    ("data_type", 2, F.TYPE_INT32, F.LABEL_OPTIONAL, None),
                    ("name", 8, F.TYPE_STRING, F.LABEL_OPTIONAL, None),
                    ("raw_data", 9, F.TYPE_BYTES, F.LABEL_OPTIONAL, None)],
    "NodeProto": [("input", 1, F.TYPE_STRING, F.LABEL_REPEATED, None),
                  ("output", 2, F.TYPE_STRING, F.LABEL_REPEATED, None),
                  ("name", 3, F.TYPE_STRING, F.LABEL_OPTIONAL, None),
                  ("op_type", 4, F.TYPE_STRING, F.LABEL_OPTIONAL, None)],
    "GraphProto": [("node", 1, F.TYPE_MESSAGE, F.LABEL_REPEATED, "NodeProto"),
                   ("name", 2, F.TYPE_STRING, F.LABEL_OPTIONAL, None),
                   ("initializer", 5, F.TYPE_MESSAGE, F.LABEL_REPEATED, "TensorProto"),
                   ("input", 11, F.TYPE_MESSAGE, F.LABEL_REPEATED, "ValueInfoProto"),
                   ("output", 12, F.TYPE_MESSAGE, F.LABEL_REPEATED, "ValueInfoProto")],
    "StringStringEntryProto": [("key", 1, F.TYPE_STRING, F.LABEL_OPTIONAL, None),
                               ("value", 2, F.TYPE_STRING, F.LABEL_OPTIONAL, None)],
    "ModelProto": [("ir_version", 1, F.TYPE_INT64, F.LABEL_OPTIONAL, None),
                   ("producer_name", 2, F.TYPE_STRING, F.LABEL_OPTIONAL, None),
                   ("graph", 7, F.TYPE_MESSAGE, F.LABEL_OPTIONAL, "GraphProto"),
                   ("opset_import", 8, F.TYPE_MESSAGE, F.LABEL_REPEATED, "OperatorSetIdProto"),
                   ("metadata_props", 14, F.TYPE_MESSAGE, F.LABEL_REPEATED, "StringStringEntryProto")],
}


def _classes():
    fdp = descriptor_pb2.FileDescriptorProto(name="tiny_onnx_subset.proto", package="tinyonnx", syntax="proto2")
    for msg, fields in _MSGS.items():
        m = fdp.message_type.add(name=msg)
        for name, num, typ, label, ref in fields:
            f = m.field.add(name=name, number=num, type=typ, label=label)
            if ref:
                f.type_name = f".tinyonnx.{ref}"
    pool = descriptor_pool.DescriptorPool()
    pool.Add(fdp)
    return {n: message_factory.GetMessageClass(pool.FindMessageTypeByName(f"tinyonnx.{n}")) for n in _MSGS}


def _value_info(C, name, shape):
    return C["ValueInfoProto"](name=name, type=C["TypeProto"](tensor_type=C["Tensor"](
        elem_type=1, shape=C["TensorShapeProto"](dim=[C["Dimension"](dim_value=d) for d in shape]))))


def _tensor(C, name, arr: np.ndarray, dtype: int):
    return C["TensorProto"](name=name, dims=list(arr.shape), data_type=dtype, raw_data=arr.tobytes())


def build(path: Path, *, res: int = 32, queries: int = 6, classes: int = 3, seed: int = 0) -> Path:
    C = _classes()
    rng = np.random.default_rng(seed)
    w1 = (rng.normal(0, 2, (3, queries * 4))).astype(np.float32)
    w2 = (rng.normal(0, 4, (3, queries * (classes + 1)))).astype(np.float32)
    N = C["NodeProto"]
    nodes = [N(op_type="GlobalAveragePool", input=["input"], output=["gap"], name="gap"),
             N(op_type="Flatten", input=["gap"], output=["flat"], name="flat"),
             N(op_type="MatMul", input=["flat", "w1"], output=["b"], name="mm1"),
             N(op_type="Reshape", input=["b", "s1"], output=["braw"], name="r1"),
             N(op_type="Sigmoid", input=["braw"], output=["dets"], name="sig"),
             N(op_type="MatMul", input=["flat", "w2"], output=["l"], name="mm2"),
             N(op_type="Reshape", input=["l", "s2"], output=["labels"], name="r2")]
    graph = C["GraphProto"](
        name="tiny_rfdetr", node=nodes,
        initializer=[_tensor(C, "w1", w1, 1), _tensor(C, "w2", w2, 1),
                     _tensor(C, "s1", np.array([1, queries, 4], np.int64), 7),
                     _tensor(C, "s2", np.array([1, queries, classes + 1], np.int64), 7)],
        input=[_value_info(C, "input", [1, 3, res, res])],
        output=[_value_info(C, "dets", [1, queries, 4]), _value_info(C, "labels", [1, queries, classes + 1])])
    model = C["ModelProto"](ir_version=8, producer_name="vericlaim-tests", graph=graph,
                            opset_import=[C["OperatorSetIdProto"](domain="", version=17)])
    path.write_bytes(model.SerializeToString())
    return path
