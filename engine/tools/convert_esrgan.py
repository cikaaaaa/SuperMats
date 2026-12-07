"""Converts Real-ESRGAN SRVGGNetCompact weights (.pth) to ONNX, without PyTorch.

Usage: python tools/convert_esrgan.py realesr-general-x4v3.pth models/realesr-general-x4v3.onnx
Needs numpy and onnx (dev only; not part of the engine).

The .pth file is a zip holding a pickle of numpy-like tensors; a restricted
unpickler rebuilds them as numpy arrays (only tensor rebuilding is allowed).
"""

from __future__ import annotations

import collections
import pickle
import sys
import zipfile

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

DTYPES = {"FloatStorage": np.float32, "HalfStorage": np.float16}


def _rebuild_tensor(storage, offset, size, stride, *_rest):
    if not size:
        return storage[offset : offset + 1].reshape(())
    span = sum((s - 1) * st for s, st in zip(size, stride, strict=True)) + 1
    flat = storage[offset : offset + span]
    strides = [st * flat.itemsize for st in stride]
    return np.lib.stride_tricks.as_strided(flat, shape=size, strides=strides).copy()


def load_pth(path: str) -> dict:
    archive = zipfile.ZipFile(path)
    root = archive.namelist()[0].split("/")[0]

    class Unpickler(pickle.Unpickler):
        def find_class(self, module, name):
            if (module, name) == ("torch._utils", "_rebuild_tensor_v2"):
                return _rebuild_tensor
            if module == "torch" and name in DTYPES:
                return name
            if (module, name) == ("collections", "OrderedDict"):
                return collections.OrderedDict
            raise pickle.UnpicklingError(f"Refusing {module}.{name}")

        def persistent_load(self, pid):
            _, storage_type, key, _location, _count = pid
            data = archive.read(f"{root}/data/{key}")
            return np.frombuffer(data, dtype=DTYPES[storage_type])

    return Unpickler(archive.open(f"{root}/data.pkl")).load()


def build(state: dict, upscale: int = 4) -> onnx.ModelProto:
    nodes, inits = [], []

    def init(name, arr):
        inits.append(numpy_helper.from_array(arr.astype(np.float32), name))

    x = "input"
    for i in sorted({int(k.split(".")[1]) for k in state}):
        w = state[f"body.{i}.weight"]
        if w.ndim == 4:  # 3x3 convolution
            init(f"w{i}", w)
            init(f"b{i}", state[f"body.{i}.bias"])
            conv = helper.make_node(
                "Conv", [x, f"w{i}", f"b{i}"], [f"c{i}"], pads=[1, 1, 1, 1], kernel_shape=[3, 3]
            )
            nodes.append(conv)
            x = f"c{i}"
        else:  # PReLU: weight (C,) -> (C, 1, 1)
            init(f"p{i}", w.reshape(-1, 1, 1))
            nodes.append(helper.make_node("PRelu", [x, f"p{i}"], [f"a{i}"]))
            x = f"a{i}"
    nodes.append(helper.make_node("DepthToSpace", [x], ["ps"], blocksize=upscale, mode="CRD"))
    init("scales", np.array([1, 1, upscale, upscale], dtype=np.float32))
    nodes.append(helper.make_node("Resize", ["input", "", "scales"], ["base"], mode="nearest"))
    nodes.append(helper.make_node("Add", ["ps", "base"], ["output"]))
    graph = helper.make_graph(
        nodes,
        "realesr-general-x4v3",
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, 3, "h", "w"])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 3, "H", "W"])],
        inits,
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.producer_name = "supermats"
    model.ir_version = 8
    onnx.checker.check_model(model)
    return model


if __name__ == "__main__":
    obj = load_pth(sys.argv[1])
    state = obj.get("params_ema") or obj.get("params") or obj
    onnx.save(build(state), sys.argv[2])
